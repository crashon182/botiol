"""
Estrategia EMARSITrendStrategy: seguimiento de tendencia con confirmación
de momentum (RSI) y volumen. No es una "estrategia mágica": es un punto
de partida razonable y completamente transparente para seguir iterando
con backtesting.

Reglas de ENTRADA (compra) — todas deben cumplirse:
  1. close > EMA200                         (tendencia de fondo alcista)
  2. EMA20 cruza por ENCIMA de EMA50 en la vela actual
  3. 45 <= RSI(14) <= 65                     (momentum sano, ni sobrecomprado
                                               ni débil)
  4. volumen actual > promedio de volumen de las últimas 20 velas

Reglas de SALIDA (venta) de una posición abierta — cualquiera dispara la venta:
  1. precio <= stop_loss
  2. precio >= take_profit
  3. EMA20 cruza por DEBAJO de EMA50
  4. RSI(14) > 75

Los límites de riesgo (máx. operaciones diarias, máx. pérdida diaria) NO
se evalúan acá: eso es responsabilidad de `RiskManager`. Esta estrategia
solo informa si las condiciones de mercado son favorables.
"""
from __future__ import annotations

import pandas as pd

from bot_trader.strategies import indicators as ind
from bot_trader.strategies.base import Signal, Strategy


class EMARSITrendStrategy(Strategy):
    name = "EMARSITrendStrategy"

    def __init__(
        self,
        ema_fast: int = 20,
        ema_slow: int = 50,
        ema_trend: int = 200,
        rsi_period: int = 14,
        rsi_entry_min: float = 45.0,
        rsi_entry_max: float = 65.0,
        rsi_exit_overbought: float = 75.0,
        volume_period: int = 20,
        stop_loss_percent: float = 2.0,
        take_profit_percent: float = 4.0,
    ) -> None:
        self.ema_fast = ema_fast
        self.ema_slow = ema_slow
        self.ema_trend = ema_trend
        self.rsi_period = rsi_period
        self.rsi_entry_min = rsi_entry_min
        self.rsi_entry_max = rsi_entry_max
        self.rsi_exit_overbought = rsi_exit_overbought
        self.volume_period = volume_period
        self.stop_loss_percent = stop_loss_percent
        self.take_profit_percent = take_profit_percent

    def _min_bars_required(self) -> int:
        return max(self.ema_trend, self.ema_slow, self.rsi_period, self.volume_period) + 2

    def generate_signal(
        self,
        symbol: str,
        data: pd.DataFrame,
        has_open_position: bool,
        position_avg_price: float | None = None,
        position_stop_loss: float | None = None,
        position_take_profit: float | None = None,
    ) -> Signal | None:
        if len(data) < self._min_bars_required():
            return None  # No hay suficiente historia para calcular EMA200, etc.

        close = data["close"]
        volume = data["volume"]

        ema_fast_series = ind.ema(close, self.ema_fast)
        ema_slow_series = ind.ema(close, self.ema_slow)
        ema_trend_series = ind.ema(close, self.ema_trend)
        rsi_series = ind.rsi(close, self.rsi_period)
        avg_volume_series = ind.average_volume(volume, self.volume_period)
        crossed_up = ind.crossed_above(ema_fast_series, ema_slow_series)
        crossed_down = ind.crossed_below(ema_fast_series, ema_slow_series)

        last_close = close.iloc[-1]
        last_rsi = rsi_series.iloc[-1]
        last_volume = volume.iloc[-1]
        last_avg_volume = avg_volume_series.iloc[-1]
        last_ema_trend = ema_trend_series.iloc[-1]

        if has_open_position:
            return self._check_exit(
                symbol=symbol,
                last_close=last_close,
                last_rsi=last_rsi,
                crossed_down=bool(crossed_down.iloc[-1]),
                position_stop_loss=position_stop_loss,
                position_take_profit=position_take_profit,
            )

        return self._check_entry(
            symbol=symbol,
            last_close=last_close,
            last_rsi=last_rsi,
            last_volume=last_volume,
            last_avg_volume=last_avg_volume,
            last_ema_trend=last_ema_trend,
            crossed_up=bool(crossed_up.iloc[-1]),
        )

    def _check_entry(
        self,
        symbol: str,
        last_close: float,
        last_rsi: float,
        last_volume: float,
        last_avg_volume: float,
        last_ema_trend: float,
        crossed_up: bool,
    ) -> Signal | None:
        conditions = {
            "precio_sobre_ema200": last_close > last_ema_trend,
            "cruce_ema20_sobre_ema50": crossed_up,
            "rsi_en_rango": self.rsi_entry_min <= last_rsi <= self.rsi_entry_max,
            "volumen_sobre_promedio": last_volume > last_avg_volume,
        }

        if not all(conditions.values()):
            return None

        stop_loss = last_close * (1 - self.stop_loss_percent / 100.0)
        take_profit = last_close * (1 + self.take_profit_percent / 100.0)

        # Confianza simple basada en qué tan "centrado" está el RSI en el
        # rango ideal (50-55) — no es una garantía de éxito, solo un score
        # informativo para priorizar señales si hay varias simultáneas.
        rsi_mid = (self.rsi_entry_min + self.rsi_entry_max) / 2
        rsi_distance = abs(last_rsi - rsi_mid) / ((self.rsi_entry_max - self.rsi_entry_min) / 2)
        confidence = max(0.5, 1.0 - rsi_distance * 0.5)

        return Signal(
            symbol=symbol,
            side="buy",
            reason=(
                "Tendencia alcista (close>EMA200), cruce EMA20>EMA50, "
                f"RSI={last_rsi:.1f} en rango, volumen por encima del promedio"
            ),
            confidence=round(confidence, 2),
            suggested_stop_loss=round(stop_loss, 4),
            suggested_take_profit=round(take_profit, 4),
        )

    def _check_exit(
        self,
        symbol: str,
        last_close: float,
        last_rsi: float,
        crossed_down: bool,
        position_stop_loss: float | None,
        position_take_profit: float | None,
    ) -> Signal | None:
        if position_stop_loss is not None and last_close <= position_stop_loss:
            return Signal(
                symbol=symbol,
                side="sell",
                reason=f"Stop loss alcanzado (close={last_close:.4f} <= {position_stop_loss:.4f})",
                confidence=1.0,
            )

        if position_take_profit is not None and last_close >= position_take_profit:
            return Signal(
                symbol=symbol,
                side="sell",
                reason=f"Take profit alcanzado (close={last_close:.4f} >= {position_take_profit:.4f})",
                confidence=1.0,
            )

        if crossed_down:
            return Signal(
                symbol=symbol,
                side="sell",
                reason="EMA20 cruzó por debajo de EMA50",
                confidence=0.8,
            )

        if last_rsi > self.rsi_exit_overbought:
            return Signal(
                symbol=symbol,
                side="sell",
                reason=f"RSI sobrecomprado (RSI={last_rsi:.1f} > {self.rsi_exit_overbought})",
                confidence=0.7,
            )

        return None
