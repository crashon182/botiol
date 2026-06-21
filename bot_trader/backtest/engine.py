"""
Motor de backtesting: recorre datos históricos vela por vela, aplica una
estrategia, ejecuta operaciones contra un PaperBroker y calcula métricas
de performance al final.

Limitación honesta: este motor opera "a cierre de vela" (no intrabar) y
no modela huecos de gap ni partial fills. Es suficiente para validar la
lógica de una estrategia, pero los resultados de un backtest NUNCA deben
interpretarse como una promesa de resultados futuros.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from bot_trader.broker.paper_broker import PaperBroker
from bot_trader.risk.risk_manager import RiskManager
from bot_trader.strategies.base import Strategy
from bot_trader.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class BacktestResult:
    symbol: str
    equity_curve: pd.Series
    trades: list
    total_return_percent: float
    max_drawdown_percent: float
    total_trades: int
    win_rate_percent: float
    avg_win: float
    avg_loss: float
    profit_factor: float
    risk_reward_ratio: float

    def summary(self) -> str:
        return (
            f"Símbolo: {self.symbol}\n"
            f"Retorno total: {self.total_return_percent:.2f}%\n"
            f"Drawdown máximo: {self.max_drawdown_percent:.2f}%\n"
            f"Operaciones: {self.total_trades}\n"
            f"Win rate: {self.win_rate_percent:.2f}%\n"
            f"Ganancia promedio: {self.avg_win:.2f}\n"
            f"Pérdida promedio: {self.avg_loss:.2f}\n"
            f"Profit factor: {self.profit_factor:.2f}\n"
            f"Riesgo/beneficio: {self.risk_reward_ratio:.2f}"
        )


class BacktestEngine:
    def __init__(
        self,
        strategy: Strategy,
        initial_capital: float,
        min_bars_lookback: int = 250,
    ) -> None:
        self.strategy = strategy
        self.initial_capital = initial_capital
        self.min_bars_lookback = min_bars_lookback

    def run(self, symbol: str, data: pd.DataFrame) -> BacktestResult:
        """
        `data` debe tener columnas open/high/low/close/volume, indexado
        por fecha ascendente. Se recorre vela por vela; en cada paso la
        estrategia solo "ve" las velas hasta ese punto (sin look-ahead).
        """
        required_cols = {"open", "high", "low", "close", "volume"}
        if not required_cols.issubset(data.columns):
            raise ValueError(f"El DataFrame debe contener columnas: {required_cols}")

        broker = PaperBroker(initial_capital=self.initial_capital)
        risk_manager = RiskManager()

        equity_points: list[tuple] = []

        for i in range(self.min_bars_lookback, len(data)):
            window = data.iloc[: i + 1]
            current_bar = data.iloc[i]
            current_price = float(current_bar["close"])
            current_balance = broker.get_balance()

            positions = broker.get_positions()
            has_position = symbol in positions
            position = positions.get(symbol)

            signal = self.strategy.generate_signal(
                symbol=symbol,
                data=window,
                has_open_position=has_position,
                position_avg_price=position.avg_price if position else None,
                position_stop_loss=position.stop_loss if position else None,
                position_take_profit=position.take_profit if position else None,
            )

            if signal is None:
                equity = broker.mark_to_market({symbol: current_price})["_equity_total"]
                equity_points.append((window.index[-1], equity))
                continue

            if signal.side == "buy" and not has_position:
                allowed, reason = risk_manager.can_open_trade(current_balance)
                if not allowed:
                    logger.debug("Señal de compra bloqueada por riesgo: %s", reason)
                else:
                    self._execute_buy(broker, risk_manager, symbol, current_price, signal, current_balance)

            elif signal.side == "sell" and has_position:
                self._execute_sell(broker, risk_manager, symbol, current_price)

            equity = broker.mark_to_market({symbol: current_price})["_equity_total"]
            equity_points.append((window.index[-1], equity))

        equity_curve = pd.Series(
            data=[v for _, v in equity_points],
            index=[t for t, _ in equity_points],
            name="equity",
        )
        return self._build_result(symbol, broker, equity_curve)

    # ------------------------------------------------------------------
    def _execute_buy(
        self, broker, risk_manager, symbol, current_price, signal, current_balance
    ) -> None:
        stop_loss = signal.suggested_stop_loss or current_price * 0.98
        take_profit = signal.suggested_take_profit
        try:
            risk_manager.validate_order(
                symbol=symbol,
                quantity=1,  # validado simbólicamente; la cantidad real se calcula abajo
                price=current_price,
                stop_loss=stop_loss,
                current_balance=current_balance,
            )
            quantity = risk_manager.calculate_position_size(
                current_balance=current_balance,
                entry_price=current_price,
                stop_loss_price=stop_loss,
            )
            if quantity <= 0:
                return
            broker.buy(
                symbol=symbol,
                quantity=quantity,
                price=current_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
            )
        except Exception as exc:
            logger.debug("No se pudo ejecutar compra de %s: %s", symbol, exc)

    def _execute_sell(self, broker, risk_manager, symbol, current_price) -> None:
        position = broker.get_positions().get(symbol)
        if not position:
            return
        try:
            trade = broker.sell(symbol=symbol, quantity=position.quantity, price=current_price)
            risk_manager.update_daily_pnl(trade.pnl_realized or 0.0, broker.get_balance())
        except Exception as exc:
            logger.debug("No se pudo ejecutar venta de %s: %s", symbol, exc)

    # ------------------------------------------------------------------
    def _build_result(self, symbol: str, broker: PaperBroker, equity_curve: pd.Series) -> BacktestResult:
        trades = broker.get_trades()
        closed_trades = [t for t in trades if t.pnl_realized is not None]

        final_equity = equity_curve.iloc[-1] if len(equity_curve) else self.initial_capital
        total_return_percent = (
            (final_equity - self.initial_capital) / self.initial_capital
        ) * 100.0

        max_drawdown_percent = self._max_drawdown(equity_curve)

        wins = [t.pnl_realized for t in closed_trades if t.pnl_realized > 0]
        losses = [t.pnl_realized for t in closed_trades if t.pnl_realized <= 0]

        win_rate = (len(wins) / len(closed_trades) * 100.0) if closed_trades else 0.0
        avg_win = float(np.mean(wins)) if wins else 0.0
        avg_loss = float(np.mean(losses)) if losses else 0.0

        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))
        profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else float("inf")
        risk_reward_ratio = (avg_win / abs(avg_loss)) if avg_loss != 0 else float("inf")

        return BacktestResult(
            symbol=symbol,
            equity_curve=equity_curve,
            trades=trades,
            total_return_percent=total_return_percent,
            max_drawdown_percent=max_drawdown_percent,
            total_trades=len(closed_trades),
            win_rate_percent=win_rate,
            avg_win=avg_win,
            avg_loss=avg_loss,
            profit_factor=profit_factor,
            risk_reward_ratio=risk_reward_ratio,
        )

    @staticmethod
    def _max_drawdown(equity_curve: pd.Series) -> float:
        if equity_curve.empty:
            return 0.0
        running_max = equity_curve.cummax()
        drawdown = (equity_curve - running_max) / running_max
        return float(drawdown.min() * 100.0)
