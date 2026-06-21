"""
Indicadores técnicos calculados con pandas/numpy puro (sin depender de
pandas-ta en el cálculo en sí, para mantener control total y testeabilidad).
Todas las funciones reciben y devuelven pandas Series, indexadas igual
que el DataFrame de entrada.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(series: pd.Series, period: int) -> pd.Series:
    """Media móvil simple."""
    return series.rolling(window=period, min_periods=period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    """Media móvil exponencial."""
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """RSI clásico (Wilder), rango 0-100."""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi_values = 100 - (100 / (1 + rs))
    # Cuando avg_loss es 0 y avg_gain > 0, el RSI debería ser 100.
    rsi_values = rsi_values.where(avg_loss != 0, 100.0)
    return rsi_values


def macd(
    series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Devuelve (línea MACD, línea de señal, histograma)."""
    ema_fast = ema(series, fast)
    ema_slow = ema(series, slow)
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Average True Range (Wilder)."""
    prev_close = close.shift(1)
    true_range = pd.concat(
        [
            (high - low),
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return true_range.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def average_volume(volume: pd.Series, period: int = 20) -> pd.Series:
    """Volumen promedio de las últimas `period` velas."""
    return volume.rolling(window=period, min_periods=period).mean()


def crossed_above(fast: pd.Series, slow: pd.Series) -> pd.Series:
    """True en la vela donde `fast` cruzó por ENCIMA de `slow`."""
    prev_fast, prev_slow = fast.shift(1), slow.shift(1)
    return (prev_fast <= prev_slow) & (fast > slow)


def crossed_below(fast: pd.Series, slow: pd.Series) -> pd.Series:
    """True en la vela donde `fast` cruzó por DEBAJO de `slow`."""
    prev_fast, prev_slow = fast.shift(1), slow.shift(1)
    return (prev_fast >= prev_slow) & (fast < slow)
