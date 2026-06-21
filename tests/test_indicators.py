import numpy as np
import pandas as pd

from bot_trader.strategies import indicators as ind


def test_sma_basic():
    series = pd.Series([1, 2, 3, 4, 5])
    result = ind.sma(series, period=3)
    assert np.isnan(result.iloc[0])
    assert np.isnan(result.iloc[1])
    assert result.iloc[2] == 2.0
    assert result.iloc[4] == 4.0


def test_ema_converges_with_constant_series():
    series = pd.Series([10.0] * 50)
    result = ind.ema(series, period=10)
    assert abs(result.iloc[-1] - 10.0) < 1e-6


def test_rsi_is_100_when_only_gains():
    series = pd.Series(list(range(1, 30)))  # estrictamente creciente
    result = ind.rsi(series, period=14)
    assert result.iloc[-1] == 100.0


def test_rsi_range_is_bounded():
    rng = np.random.default_rng(0)
    series = pd.Series(100 + rng.normal(0, 1, 200).cumsum())
    result = ind.rsi(series, period=14).dropna()
    assert (result >= 0).all() and (result <= 100).all()


def test_macd_returns_three_series_same_length():
    series = pd.Series(np.linspace(100, 200, 100))
    macd_line, signal_line, histogram = ind.macd(series)
    assert len(macd_line) == len(signal_line) == len(histogram) == len(series)


def test_atr_non_negative():
    high = pd.Series([10, 11, 12, 11, 13])
    low = pd.Series([9, 9.5, 10, 10, 11])
    close = pd.Series([9.5, 10.5, 11, 10.5, 12])
    result = ind.atr(high, low, close, period=3).dropna()
    assert (result >= 0).all()


def test_crossed_above_and_below():
    fast = pd.Series([1, 2, 5, 4, 1])
    slow = pd.Series([3, 3, 3, 3, 3])
    crossed_up = ind.crossed_above(fast, slow)
    crossed_down = ind.crossed_below(fast, slow)
    assert crossed_up.iloc[2] == True  # noqa: E712 - claridad de test
    assert crossed_down.iloc[4] == True  # noqa: E712
