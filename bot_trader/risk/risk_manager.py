"""
RiskManager: única autoridad para decidir si una operación puede
ejecutarse. Ninguna estrategia ni broker debe saltarse estas validaciones.

No previene pérdidas — solo limita su tamaño y frecuencia según reglas
explícitas y configurables vía .env. Esto NO es una garantía de
rentabilidad ni de protección total de capital.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from bot_trader.config.settings import RiskConfig, settings
from bot_trader.utils.logger import get_logger

logger = get_logger(__name__)


class OrderValidationError(ValueError):
    """La orden propuesta no cumple las reglas de validación básicas."""


@dataclass
class DailyState:
    date: dt.date
    starting_balance: float
    trades_count: int = 0
    realized_pnl: float = 0.0
    blocked: bool = False
    block_reason: str | None = None


class RiskManager:
    def __init__(self, config: RiskConfig | None = None) -> None:
        self.config = config or settings.risk
        self._daily_state: DailyState | None = None

    # ------------------------------------------------------------------
    def _ensure_daily_state(self, current_balance: float) -> DailyState:
        today = dt.datetime.now(dt.timezone.utc).date()
        if self._daily_state is None or self._daily_state.date != today:
            self._daily_state = DailyState(date=today, starting_balance=current_balance)
            logger.info(
                "Nuevo día de trading (%s). Balance inicial: %.2f", today, current_balance
            )
        return self._daily_state

    # ------------------------------------------------------------------
    def can_open_trade(self, current_balance: float) -> tuple[bool, str | None]:
        """Evalúa si, según el estado del día, se permite abrir una NUEVA
        operación. Devuelve (permitido, motivo_si_no)."""
        state = self._ensure_daily_state(current_balance)

        if state.blocked:
            return False, state.block_reason

        if state.trades_count >= self.config.max_trades_per_day:
            reason = (
                f"Máximo de operaciones diarias alcanzado "
                f"({state.trades_count}/{self.config.max_trades_per_day})"
            )
            return False, reason

        if self.should_stop_trading_today(current_balance):
            return False, state.block_reason

        return True, None

    def calculate_position_size(
        self,
        current_balance: float,
        entry_price: float,
        stop_loss_price: float,
    ) -> float:
        """
        Calcula la cantidad de unidades a comprar de forma que, si se
        toca el stop loss, la pérdida no supere
        MAX_RISK_PER_TRADE_PERCENT del capital actual.

        riesgo_maximo_$ = balance * (max_risk_per_trade_percent / 100)
        riesgo_por_unidad_$ = entry_price - stop_loss_price
        cantidad = riesgo_maximo_$ / riesgo_por_unidad_$
        """
        if entry_price <= 0 or stop_loss_price <= 0:
            raise OrderValidationError("entry_price y stop_loss_price deben ser positivos.")
        if stop_loss_price >= entry_price:
            raise OrderValidationError(
                "stop_loss_price debe ser menor que entry_price para una posición long."
            )

        max_risk_amount = current_balance * (self.config.max_risk_per_trade_percent / 100.0)
        risk_per_unit = entry_price - stop_loss_price
        quantity = max_risk_amount / risk_per_unit

        # No se puede comprar más de lo que el balance permite al precio de entrada.
        max_affordable = current_balance / entry_price
        quantity = min(quantity, max_affordable)

        return max(quantity, 0.0)

    def validate_order(
        self,
        symbol: str,
        quantity: float,
        price: float,
        stop_loss: float | None,
        current_balance: float,
    ) -> None:
        """Lanza OrderValidationError si la orden no cumple los mínimos
        de seguridad. Debe llamarse SIEMPRE antes de ejecutar una orden,
        tanto en paper como en real."""
        if not symbol or not isinstance(symbol, str):
            raise OrderValidationError("Symbol inválido.")
        if quantity is None or quantity <= 0:
            raise OrderValidationError("La cantidad debe ser mayor a cero.")
        if price is None or price <= 0:
            raise OrderValidationError("El precio debe ser mayor a cero.")
        if stop_loss is None:
            raise OrderValidationError(
                "Toda orden de compra debe tener un stop loss definido (obligatorio)."
            )
        if stop_loss >= price:
            raise OrderValidationError("El stop loss debe ser menor al precio de entrada.")

        notional = quantity * price
        if notional > current_balance:
            raise OrderValidationError(
                f"La orden ({notional:.2f}) excede el balance disponible ({current_balance:.2f})."
            )

    def update_daily_pnl(self, trade_pnl: float, current_balance: float) -> None:
        """Debe llamarse después de CADA operación cerrada (venta) para
        mantener el estado diario actualizado."""
        state = self._ensure_daily_state(current_balance)
        state.trades_count += 1
        state.realized_pnl += trade_pnl
        logger.info(
            "PnL diario actualizado: %.2f (trades hoy: %d)",
            state.realized_pnl,
            state.trades_count,
        )
        self.should_stop_trading_today(current_balance)

    def should_stop_trading_today(self, current_balance: float) -> bool:
        """Bloquea nuevas operaciones si la pérdida diaria supera
        MAX_DAILY_LOSS_PERCENT del balance inicial del día."""
        state = self._ensure_daily_state(current_balance)
        if state.blocked:
            return True

        max_loss_amount = state.starting_balance * (self.config.max_daily_loss_percent / 100.0)
        if state.realized_pnl <= -max_loss_amount:
            state.blocked = True
            state.block_reason = (
                f"Pérdida diaria máxima alcanzada: {state.realized_pnl:.2f} "
                f"(límite: -{max_loss_amount:.2f})"
            )
            logger.warning(state.block_reason)
            return True

        return False

    @property
    def daily_state(self) -> DailyState | None:
        return self._daily_state
