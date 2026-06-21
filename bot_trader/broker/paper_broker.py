"""
Broker simulado (paper trading) con capital ficticio, comisiones y
slippage estimados. No depende de ninguna API externa: es la base tanto
para backtesting como para paper trading "en vivo" sobre precios reales.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from bot_trader.config.settings import settings
from bot_trader.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class PaperPosition:
    symbol: str
    quantity: float
    avg_price: float
    stop_loss: float | None = None
    take_profit: float | None = None

    @property
    def cost_basis(self) -> float:
        return self.quantity * self.avg_price


@dataclass
class PaperTrade:
    symbol: str
    side: str  # "buy" | "sell"
    quantity: float
    price: float
    commission: float
    slippage_cost: float
    pnl_realized: float | None
    timestamp: dt.datetime = field(default_factory=lambda: dt.datetime.now(dt.timezone.utc))


class InsufficientFundsError(RuntimeError):
    pass


class InsufficientPositionError(RuntimeError):
    pass


class PaperBroker:
    """
    Simula una cuenta de trading con dinero ficticio.

    - commission_percent y slippage_percent se aplican sobre el monto
      nocional de cada operación (configurables vía .env).
    - El slippage se modela como un peor precio de ejecución: al comprar
      se paga un poco más caro, al vender se cobra un poco más barato.
    """

    def __init__(
        self,
        initial_capital: float | None = None,
        commission_percent: float | None = None,
        slippage_percent: float | None = None,
    ) -> None:
        self.cash: float = initial_capital if initial_capital is not None else settings.risk.capital_inicial_demo
        self.commission_percent = (
            commission_percent if commission_percent is not None else settings.risk.commission_percent
        )
        self.slippage_percent = (
            slippage_percent if slippage_percent is not None else settings.risk.slippage_percent
        )
        self.positions: dict[str, PaperPosition] = {}
        self.trades: list[PaperTrade] = []
        self.realized_pnl: float = 0.0

    # ------------------------------------------------------------------
    def _apply_slippage(self, price: float, side: str) -> float:
        factor = self.slippage_percent / 100.0
        return price * (1 + factor) if side == "buy" else price * (1 - factor)

    def _commission_for(self, notional: float) -> float:
        return notional * (self.commission_percent / 100.0)

    # ------------------------------------------------------------------
    def buy(
        self,
        symbol: str,
        quantity: float,
        price: float,
        stop_loss: float | None = None,
        take_profit: float | None = None,
    ) -> PaperTrade:
        if quantity <= 0:
            raise ValueError("La cantidad debe ser mayor a cero.")
        if price <= 0:
            raise ValueError("El precio debe ser mayor a cero.")

        exec_price = self._apply_slippage(price, "buy")
        notional = exec_price * quantity
        commission = self._commission_for(notional)
        total_cost = notional + commission

        if total_cost > self.cash:
            raise InsufficientFundsError(
                f"Fondos insuficientes: se requieren {total_cost:.2f} y hay {self.cash:.2f} disponibles."
            )

        self.cash -= total_cost

        existing = self.positions.get(symbol)
        if existing:
            new_quantity = existing.quantity + quantity
            new_avg_price = (
                existing.cost_basis + notional
            ) / new_quantity
            existing.quantity = new_quantity
            existing.avg_price = new_avg_price
            if stop_loss is not None:
                existing.stop_loss = stop_loss
            if take_profit is not None:
                existing.take_profit = take_profit
        else:
            self.positions[symbol] = PaperPosition(
                symbol=symbol,
                quantity=quantity,
                avg_price=exec_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
            )

        trade = PaperTrade(
            symbol=symbol,
            side="buy",
            quantity=quantity,
            price=exec_price,
            commission=commission,
            slippage_cost=(exec_price - price) * quantity,
            pnl_realized=None,
        )
        self.trades.append(trade)
        logger.info(
            "[PAPER] BUY %s x%.4f @ %.2f (comisión %.2f) | saldo restante %.2f",
            symbol,
            quantity,
            exec_price,
            commission,
            self.cash,
        )
        return trade

    def sell(self, symbol: str, quantity: float, price: float) -> PaperTrade:
        if quantity <= 0:
            raise ValueError("La cantidad debe ser mayor a cero.")
        if price <= 0:
            raise ValueError("El precio debe ser mayor a cero.")

        position = self.positions.get(symbol)
        if not position or position.quantity < quantity:
            disponible = position.quantity if position else 0
            raise InsufficientPositionError(
                f"No hay suficiente posición en {symbol}: se pidieron {quantity}, hay {disponible}."
            )

        exec_price = self._apply_slippage(price, "sell")
        notional = exec_price * quantity
        commission = self._commission_for(notional)
        proceeds = notional - commission

        pnl = (exec_price - position.avg_price) * quantity - commission
        self.realized_pnl += pnl
        self.cash += proceeds

        position.quantity -= quantity
        if position.quantity <= 1e-9:
            del self.positions[symbol]

        trade = PaperTrade(
            symbol=symbol,
            side="sell",
            quantity=quantity,
            price=exec_price,
            commission=commission,
            slippage_cost=(price - exec_price) * quantity,
            pnl_realized=pnl,
        )
        self.trades.append(trade)
        logger.info(
            "[PAPER] SELL %s x%.4f @ %.2f (comisión %.2f, PnL %.2f) | saldo %.2f",
            symbol,
            quantity,
            exec_price,
            commission,
            pnl,
            self.cash,
        )
        return trade

    # ------------------------------------------------------------------
    def get_balance(self) -> float:
        return self.cash

    def get_positions(self) -> dict[str, PaperPosition]:
        return dict(self.positions)

    def get_trades(self) -> list[PaperTrade]:
        return list(self.trades)

    def mark_to_market(self, current_prices: dict[str, float]) -> dict[str, float]:
        """
        Devuelve el PnL no realizado por símbolo y el equity total
        (cash + valor de mercado de las posiciones abiertas).
        """
        unrealized: dict[str, float] = {}
        positions_value = 0.0
        for symbol, position in self.positions.items():
            current_price = current_prices.get(symbol)
            if current_price is None:
                logger.warning("No hay precio actual para marcar a mercado %s", symbol)
                continue
            market_value = position.quantity * current_price
            unrealized[symbol] = market_value - position.cost_basis
            positions_value += market_value

        unrealized["_equity_total"] = self.cash + positions_value
        return unrealized
