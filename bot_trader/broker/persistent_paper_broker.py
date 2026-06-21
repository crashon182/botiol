"""
PaperBroker que persiste su estado (efectivo, posiciones, trades) en la
base de datos después de cada operación, para que sobreviva entre
ejecuciones del CLI y reinicios del proceso de la API.
"""
from __future__ import annotations

from bot_trader.broker.paper_broker import PaperBroker, PaperPosition, PaperTrade
from bot_trader.database import repository
from bot_trader.database.models import TradeMode
from bot_trader.utils.logger import get_logger

logger = get_logger(__name__)


class PersistentPaperBroker(PaperBroker):
    @classmethod
    def from_db(
        cls,
        initial_capital: float | None = None,
        commission_percent: float | None = None,
        slippage_percent: float | None = None,
    ) -> "PersistentPaperBroker":
        """Crea el broker y carga el estado guardado en la base de datos
        (o lo inicializa si es la primera corrida)."""
        from bot_trader.config.settings import settings

        capital = initial_capital if initial_capital is not None else settings.risk.capital_inicial_demo
        broker = cls(
            initial_capital=capital,
            commission_percent=commission_percent,
            slippage_percent=slippage_percent,
        )
        cash, realized_pnl = repository.get_or_create_account_state(capital)
        broker.cash = cash
        broker.realized_pnl = realized_pnl
        for symbol, pos in repository.get_open_positions().items():
            broker.positions[symbol] = PaperPosition(
                symbol=symbol,
                quantity=pos["quantity"],
                avg_price=pos["avg_price"],
                stop_loss=pos["stop_loss"],
                take_profit=pos["take_profit"],
            )
        return broker

    def buy(
        self,
        symbol: str,
        quantity: float,
        price: float,
        stop_loss: float | None = None,
        take_profit: float | None = None,
    ) -> PaperTrade:
        trade = super().buy(symbol, quantity, price, stop_loss, take_profit)
        position = self.positions[symbol]
        repository.update_account_state(self.cash, self.realized_pnl)
        repository.upsert_open_position(
            symbol=symbol,
            quantity=position.quantity,
            avg_price=position.avg_price,
            stop_loss=position.stop_loss,
            take_profit=position.take_profit,
        )
        repository.record_trade(
            symbol=symbol,
            side="buy",
            quantity=trade.quantity,
            price=trade.price,
            commission=trade.commission,
            slippage=trade.slippage_cost,
            mode=TradeMode.PAPER.value,
            pnl_realized=None,
        )
        return trade

    def sell(self, symbol: str, quantity: float, price: float) -> PaperTrade:
        trade = super().sell(symbol, quantity, price)
        repository.update_account_state(self.cash, self.realized_pnl)

        remaining = self.positions.get(symbol)
        if remaining is not None:
            repository.upsert_open_position(
                symbol=symbol,
                quantity=remaining.quantity,
                avg_price=remaining.avg_price,
                stop_loss=remaining.stop_loss,
                take_profit=remaining.take_profit,
            )
        else:
            repository.close_position(symbol)

        repository.record_trade(
            symbol=symbol,
            side="sell",
            quantity=trade.quantity,
            price=trade.price,
            commission=trade.commission,
            slippage=trade.slippage_cost,
            mode=TradeMode.PAPER.value,
            pnl_realized=trade.pnl_realized,
        )
        repository.update_daily_metric(trade.pnl_realized or 0.0, self.cash)
        return trade
