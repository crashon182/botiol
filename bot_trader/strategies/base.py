"""
Interfaz base para estrategias. Cualquier estrategia nueva debe heredar
de `Strategy` e implementar `generate_signal`, devolviendo siempre un
`Signal` estructurado (o None si no hay señal en la vela actual).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd

SideType = Literal["buy", "sell"]


@dataclass
class Signal:
    symbol: str
    side: SideType
    reason: str
    confidence: float  # 0.0 a 1.0
    suggested_stop_loss: float | None = None
    suggested_take_profit: float | None = None

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "side": self.side,
            "reason": self.reason,
            "confidence": self.confidence,
            "suggested_stop_loss": self.suggested_stop_loss,
            "suggested_take_profit": self.suggested_take_profit,
        }


class Strategy:
    """Clase base. `data` debe ser un DataFrame con columnas:
    open, high, low, close, volume, indexado por fecha/hora ascendente."""

    name: str = "BaseStrategy"

    def generate_signal(
        self,
        symbol: str,
        data: pd.DataFrame,
        has_open_position: bool,
        position_avg_price: float | None = None,
        position_stop_loss: float | None = None,
        position_take_profit: float | None = None,
    ) -> Signal | None:
        raise NotImplementedError
