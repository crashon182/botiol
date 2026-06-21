import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def trending_up_dataframe() -> pd.DataFrame:
    """
    Genera un DataFrame OHLCV sintético con tendencia alcista clara y
    suficientes velas para que EMA200 esté definida, útil para probar
    indicadores y la estrategia EMARSITrendStrategy sin depender de
    datos reales de mercado.
    """
    n = 300
    rng = np.random.default_rng(42)
    base_trend = np.linspace(100, 160, n)
    noise = rng.normal(0, 0.5, n)
    close = base_trend + noise

    high = close + np.abs(rng.normal(0.3, 0.2, n))
    low = close - np.abs(rng.normal(0.3, 0.2, n))
    open_ = close - rng.normal(0, 0.2, n)
    volume = rng.integers(1000, 5000, n).astype(float)
    # Empujar volumen al alza en las últimas velas para facilitar el
    # cumplimiento de la condición "volumen > promedio".
    volume[-5:] *= 3

    index = pd.date_range("2024-01-01", periods=n, freq="D")
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=index,
    )


@pytest.fixture
def flat_dataframe() -> pd.DataFrame:
    """DataFrame OHLCV sin tendencia, útil para verificar que la estrategia
    NO genera señales de compra cuando no hay condiciones favorables."""
    n = 300
    rng = np.random.default_rng(7)
    close = 100 + rng.normal(0, 0.2, n)
    high = close + 0.1
    low = close - 0.1
    open_ = close
    volume = rng.integers(1000, 2000, n).astype(float)

    index = pd.date_range("2024-01-01", periods=n, freq="D")
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=index,
    )
