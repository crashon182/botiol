import pytest

from bot_trader.broker.paper_broker import (
    InsufficientFundsError,
    InsufficientPositionError,
    PaperBroker,
)


def test_buy_reduces_cash_and_opens_position():
    broker = PaperBroker(initial_capital=10_000, commission_percent=0, slippage_percent=0)
    broker.buy("AAPL", quantity=10, price=100)
    assert broker.get_balance() == pytest.approx(9_000)
    positions = broker.get_positions()
    assert positions["AAPL"].quantity == 10
    assert positions["AAPL"].avg_price == pytest.approx(100)


def test_buy_applies_commission_and_slippage():
    broker = PaperBroker(initial_capital=10_000, commission_percent=1.0, slippage_percent=1.0)
    trade = broker.buy("AAPL", quantity=10, price=100)
    # precio de ejecución debería ser mayor a 100 por el slippage en compra
    assert trade.price > 100
    assert trade.commission > 0


def test_buy_raises_on_insufficient_funds():
    broker = PaperBroker(initial_capital=100, commission_percent=0, slippage_percent=0)
    with pytest.raises(InsufficientFundsError):
        broker.buy("AAPL", quantity=10, price=100)


def test_sell_without_position_raises():
    broker = PaperBroker(initial_capital=10_000)
    with pytest.raises(InsufficientPositionError):
        broker.sell("AAPL", quantity=1, price=100)


def test_sell_computes_realized_pnl():
    broker = PaperBroker(initial_capital=10_000, commission_percent=0, slippage_percent=0)
    broker.buy("AAPL", quantity=10, price=100)
    trade = broker.sell("AAPL", quantity=10, price=110)
    assert trade.pnl_realized == pytest.approx(100)  # (110-100)*10
    assert broker.realized_pnl == pytest.approx(100)
    assert "AAPL" not in broker.get_positions()


def test_mark_to_market_computes_unrealized_pnl():
    broker = PaperBroker(initial_capital=10_000, commission_percent=0, slippage_percent=0)
    broker.buy("AAPL", quantity=10, price=100)
    result = broker.mark_to_market({"AAPL": 120})
    assert result["AAPL"] == pytest.approx(200)  # (120-100)*10
    assert result["_equity_total"] == pytest.approx(broker.get_balance() + 10 * 120)
