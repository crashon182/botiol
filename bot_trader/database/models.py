"""
Modelos ORM (SQLAlchemy 2.0) para persistencia de operaciones, señales,
precios históricos, posiciones, métricas diarias y logs de auditoría.

Empieza en SQLite (DATABASE_URL en .env) pero al usar SQLAlchemy estándar
(sin sintaxis específica de SQLite) la migración a PostgreSQL/MySQL solo
requiere cambiar DATABASE_URL y correr las migraciones correspondientes.
"""
from __future__ import annotations

import datetime as dt
from enum import Enum as PyEnum

from sqlalchemy import (
    DateTime,
    Enum,
    Float,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from bot_trader.config.settings import settings


class Base(DeclarativeBase):
    pass


class TradeMode(PyEnum):
    BACKTEST = "backtest"
    PAPER = "paper"
    LIVE = "live"


class OrderSide(PyEnum):
    BUY = "buy"
    SELL = "sell"


class Trade(Base):
    """Una operación ejecutada (real o simulada)."""

    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    side: Mapped[OrderSide] = mapped_column(Enum(OrderSide))
    quantity: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)
    commission: Mapped[float] = mapped_column(Float, default=0.0)
    slippage: Mapped[float] = mapped_column(Float, default=0.0)
    mode: Mapped[TradeMode] = mapped_column(Enum(TradeMode))
    pnl_realized: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    executed_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=lambda: dt.datetime.now(dt.timezone.utc)
    )


class Signal(Base):
    """Señal generada por una estrategia, haya derivado en trade o no."""

    __tablename__ = "signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    side: Mapped[OrderSide] = mapped_column(Enum(OrderSide))
    reason: Mapped[str] = mapped_column(String(255))
    confidence: Mapped[float] = mapped_column(Float)
    suggested_stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    suggested_take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    strategy_name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=lambda: dt.datetime.now(dt.timezone.utc)
    )


class PriceBar(Base):
    """Vela histórica (OHLCV) usada para análisis y backtesting."""

    __tablename__ = "price_bars"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    timeframe: Mapped[str] = mapped_column(String(10))
    timestamp: Mapped[dt.datetime] = mapped_column(DateTime, index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float)


class Position(Base):
    """Posición abierta (o cerrada históricamente) en el broker simulado/real."""

    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    quantity: Mapped[float] = mapped_column(Float)
    avg_price: Mapped[float] = mapped_column(Float)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    opened_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=lambda: dt.datetime.now(dt.timezone.utc)
    )
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class DailyMetric(Base):
    """Métricas agregadas por día (PnL diario, cantidad de trades, etc.)."""

    __tablename__ = "daily_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[dt.date] = mapped_column(DateTime, index=True, unique=True)
    starting_balance: Mapped[float] = mapped_column(Float)
    ending_balance: Mapped[float] = mapped_column(Float)
    realized_pnl: Mapped[float] = mapped_column(Float)
    trades_count: Mapped[int] = mapped_column(Integer)
    trading_blocked: Mapped[bool] = mapped_column(default=False)


class AccountState(Base):
    """Fila única (id=1) con el estado actual de la cuenta de paper trading:
    cuánto efectivo hay y cuánto PnL realizado acumulado. Se actualiza en
    cada compra/venta para que el saldo sobreviva entre ejecuciones del CLI
    o reinicios del proceso de la API."""

    __tablename__ = "account_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cash: Mapped[float] = mapped_column(Float)
    realized_pnl: Mapped[float] = mapped_column(Float, default=0.0)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=lambda: dt.datetime.now(dt.timezone.utc)
    )


class AuditLog(Base):
    """Auditoría de eventos sensibles: intentos de orden real, bloqueos
    de riesgo, errores de autenticación, etc. Nunca incluir secretos."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(50), index=True)
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=lambda: dt.datetime.now(dt.timezone.utc)
    )


# Engine y sesión compartidos, construidos a partir de settings.database_url.
# `future=True` no es necesario en SQLAlchemy 2.x pero se deja connect_args
# específico de SQLite para permitir uso multihilo simple (FastAPI/CLI).
_connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    """Crea todas las tablas si no existen. Llamar al iniciar el bot."""
    Base.metadata.create_all(bind=engine)
