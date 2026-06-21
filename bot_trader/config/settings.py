"""
Carga y validación centralizada de configuración a partir de variables
de entorno (.env). Ningún módulo del bot debe leer os.environ directamente:
todos deben importar la instancia `settings` de este archivo.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Carga el archivo .env si existe. En producción/CI las variables pueden
# venir ya inyectadas en el entorno, en cuyo caso load_dotenv no las pisa
# (override=False por defecto).
load_dotenv()


def _get_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "t", "yes", "y"}


def _get_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError:
        raise ValueError(f"La variable de entorno {name}={raw!r} no es un float válido")


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"La variable de entorno {name}={raw!r} no es un int válido")


@dataclass(frozen=True)
class IOLCredentials:
    """Credenciales de la API de IOL. Pueden estar vacías si solo se va a
    usar el bot en modo backtest/paper trading sin conexión real.

    IOL usa OAuth2 "password grant" con username+password únicamente
    (confirmado contra https://api.invertironline.com/Help/Autenticacion):
    no requiere client_id/client_secret."""

    username: str = field(default_factory=lambda: os.getenv("IOL_USERNAME", ""))
    password: str = field(default_factory=lambda: os.getenv("IOL_PASSWORD", ""))
    base_url: str = field(
        default_factory=lambda: os.getenv("IOL_BASE_URL", "https://api.invertironline.com")
    )

    def is_complete(self) -> bool:
        """True si hay suficientes credenciales para intentar autenticar."""
        return bool(self.username and self.password)

    def __repr__(self) -> str:
        # Nunca exponer password/secret, ni siquiera en logs de debug.
        return (
            f"IOLCredentials(username={'***' if self.username else ''}, "
            f"base_url={self.base_url!r})"
        )


@dataclass(frozen=True)
class RiskConfig:
    capital_inicial_demo: float = field(
        default_factory=lambda: _get_float("CAPITAL_INICIAL_DEMO", 1_000_000.0)
    )
    max_risk_per_trade_percent: float = field(
        default_factory=lambda: _get_float("MAX_RISK_PER_TRADE_PERCENT", 1.0)
    )
    max_daily_loss_percent: float = field(
        default_factory=lambda: _get_float("MAX_DAILY_LOSS_PERCENT", 3.0)
    )
    max_trades_per_day: int = field(default_factory=lambda: _get_int("MAX_TRADES_PER_DAY", 5))
    default_stop_loss_percent: float = field(
        default_factory=lambda: _get_float("DEFAULT_STOP_LOSS_PERCENT", 2.0)
    )
    default_take_profit_percent: float = field(
        default_factory=lambda: _get_float("DEFAULT_TAKE_PROFIT_PERCENT", 4.0)
    )
    commission_percent: float = field(
        default_factory=lambda: _get_float("COMMISSION_PERCENT", 0.5)
    )
    slippage_percent: float = field(default_factory=lambda: _get_float("SLIPPAGE_PERCENT", 0.1))


@dataclass(frozen=True)
class Settings:
    real_trading_enabled: bool = field(
        default_factory=lambda: _get_bool("REAL_TRADING_ENABLED", False)
    )
    database_url: str = field(
        default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./data/bot_trader.db")
    )
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    log_file: str = field(default_factory=lambda: os.getenv("LOG_FILE", "./logs/bot_trader.log"))

    iol: IOLCredentials = field(default_factory=IOLCredentials)
    risk: RiskConfig = field(default_factory=RiskConfig)

    def __post_init__(self) -> None:
        Path(self.log_file).parent.mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite"):
            # sqlite:///./data/bot_trader.db -> ./data/bot_trader.db
            db_path = self.database_url.split("///", 1)[-1]
            if db_path:
                Path(db_path).parent.mkdir(parents=True, exist_ok=True)


# Instancia única que debe importarse desde el resto del proyecto:
#   from bot_trader.config.settings import settings
settings = Settings()
