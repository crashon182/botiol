"""
Utilidades para obtener datos de mercado en forma de DataFrame, ya sea
desde la API de IOL (cuando haya credenciales) o desde la base de datos
local (precios históricos previamente guardados).
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from bot_trader.broker.iol_client import IOLClient
from bot_trader.utils.logger import get_logger

logger = get_logger(__name__)


def historical_to_dataframe(raw: list[dict]) -> pd.DataFrame:
    """
    Convierte la respuesta cruda de IOL (lista de dicts) a un DataFrame
    estándar con columnas open/high/low/close/volume indexado por fecha.

    Nombres de campo confirmados contra el spec oficial de IOL
    (CotizacionModel en /v2/swagger): apertura, maximo, minimo,
    ultimoPrecio, volumenNominal, fechaHora.
    """
    if not raw:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    df = pd.DataFrame(raw)
    rename_map = {
        "apertura": "open",
        "maximo": "high",
        "minimo": "low",
        "ultimoPrecio": "close",
        "volumenNominal": "volume",
        "fechaHora": "timestamp",
    }
    df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})

    missing = {"open", "high", "low", "close", "volume", "timestamp"} - set(df.columns)
    if missing:
        raise ValueError(
            f"Faltan columnas {missing} en la respuesta de IOL; "
            "revisar el mapeo de campos en historical_to_dataframe()."
        )

    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.set_index("timestamp").sort_index()
    return df[["open", "high", "low", "close", "volume"]].astype(float)


def fetch_historical_dataframe(
    client: IOLClient,
    symbol: str,
    timeframe: str,
    from_date: dt.date,
    to_date: dt.date,
) -> pd.DataFrame:
    raw = client.get_historical_prices(symbol, timeframe, from_date, to_date)
    return historical_to_dataframe(raw)
