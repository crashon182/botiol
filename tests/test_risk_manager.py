import pytest

from bot_trader.config.settings import RiskConfig
from bot_trader.risk.risk_manager import OrderValidationError, RiskManager


def make_risk_manager(**overrides) -> RiskManager:
    config = RiskConfig(
        capital_inicial_demo=overrides.get("capital_inicial_demo", 100_000),
        max_risk_per_trade_percent=overrides.get("max_risk_per_trade_percent", 1.0),
        max_daily_loss_percent=overrides.get("max_daily_loss_percent", 3.0),
        max_trades_per_day=overrides.get("max_trades_per_day", 3),
        default_stop_loss_percent=overrides.get("default_stop_loss_percent", 2.0),
        default_take_profit_percent=overrides.get("default_take_profit_percent", 4.0),
        commission_percent=overrides.get("commission_percent", 0.5),
        slippage_percent=overrides.get("slippage_percent", 0.1),
    )
    return RiskManager(config=config)


def test_calculate_position_size_respects_max_risk():
    rm = make_risk_manager(max_risk_per_trade_percent=1.0)
    quantity = rm.calculate_position_size(
        current_balance=100_000, entry_price=100, stop_loss_price=98
    )
    # riesgo max = 1% de 100k = 1000; riesgo por unidad = 2 -> qty = 500
    assert quantity == pytest.approx(500)


def test_calculate_position_size_raises_if_stop_above_entry():
    rm = make_risk_manager()
    with pytest.raises(Exception):
        rm.calculate_position_size(current_balance=100_000, entry_price=100, stop_loss_price=105)


def test_validate_order_requires_stop_loss():
    rm = make_risk_manager()
    with pytest.raises(OrderValidationError):
        rm.validate_order(
            symbol="AAPL", quantity=10, price=100, stop_loss=None, current_balance=100_000
        )


def test_can_open_trade_blocks_after_max_trades_per_day():
    rm = make_risk_manager(max_trades_per_day=2)
    rm._ensure_daily_state(100_000)
    rm._daily_state.trades_count = 2
    allowed, reason = rm.can_open_trade(current_balance=100_000)
    assert allowed is False
    assert "Máximo de operaciones diarias" in reason


def test_should_stop_trading_after_max_daily_loss():
    rm = make_risk_manager(max_daily_loss_percent=2.0)
    rm._ensure_daily_state(100_000)
    rm.update_daily_pnl(trade_pnl=-2500, current_balance=97_500)
    assert rm.should_stop_trading_today(current_balance=97_500) is True
