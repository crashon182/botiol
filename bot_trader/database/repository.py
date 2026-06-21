"""
Capa de acceso a datos: funciones simples para leer/escribir el estado de
la cuenta de paper trading (efectivo, posiciones, trades, señales,
métricas diarias, auditoría). Mantiene SQLAlchemy fuera del broker y de
los comandos del CLI/API, que solo deberían llamar a estas funciones.
"""
from __future__ import annotations

import datetime as dt

from bot_trader.database.models import (
    AccountState,
    AuditLog,
    DailyMetric,
    OrderSide,
    Position,
    SessionLocal,
    Signal,
    Trade,
    TradeMode,
)
from bot_trader.utils.logger import get_logger

logger = get_logger(__name__)

ACCOUNT_STATE_ID = 1  # fila única: este proyecto modela una sola cuenta de paper trading


def get_or_create_account_state(initial_capital: float) -> tuple[float, float]:
    """Devuelve (cash, realized_pnl) actuales. Si es la primera vez que se
    corre el bot, crea la fila con el capital inicial configurado."""
    with SessionLocal() as session:
        state = session.get(AccountState, ACCOUNT_STATE_ID)
        if state is None:
            state = AccountState(id=ACCOUNT_STATE_ID, cash=initial_capital, realized_pnl=0.0)
            session.add(state)
            session.commit()
            logger.info("Cuenta de paper trading inicializada con capital %.2f", initial_capital)
        return state.cash, state.realized_pnl


def update_account_state(cash: float, realized_pnl: float) -> None:
    with SessionLocal() as session:
        state = session.get(AccountState, ACCOUNT_STATE_ID)
        if state is None:
            state = AccountState(id=ACCOUNT_STATE_ID, cash=cash, realized_pnl=realized_pnl)
            session.add(state)
        else:
            state.cash = cash
            state.realized_pnl = realized_pnl
            state.updated_at = dt.datetime.now(dt.timezone.utc)
        session.commit()


def reset_account_state(initial_capital: float) -> None:
    """Reinicia la cuenta de paper trading a cero (borra posiciones abiertas
    también). Pensado para empezar una nueva ronda de pruebas desde cero."""
    with SessionLocal() as session:
        state = session.get(AccountState, ACCOUNT_STATE_ID)
        if state is None:
            session.add(AccountState(id=ACCOUNT_STATE_ID, cash=initial_capital, realized_pnl=0.0))
        else:
            state.cash = initial_capital
            state.realized_pnl = 0.0
            state.updated_at = dt.datetime.now(dt.timezone.utc)
        session.query(Position).filter(Position.closed_at.is_(None)).delete()
        session.commit()
    logger.warning("Cuenta de paper trading reiniciada a capital %.2f", initial_capital)


def get_open_positions() -> dict[str, dict]:
    with SessionLocal() as session:
        rows = session.query(Position).filter(Position.closed_at.is_(None)).all()
        return {
            row.symbol: {
                "quantity": row.quantity,
                "avg_price": row.avg_price,
                "stop_loss": row.stop_loss,
                "take_profit": row.take_profit,
            }
            for row in rows
        }


def upsert_open_position(
    symbol: str,
    quantity: float,
    avg_price: float,
    stop_loss: float | None,
    take_profit: float | None,
) -> None:
    with SessionLocal() as session:
        row = (
            session.query(Position)
            .filter(Position.symbol == symbol, Position.closed_at.is_(None))
            .one_or_none()
        )
        if row is None:
            row = Position(
                symbol=symbol,
                quantity=quantity,
                avg_price=avg_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
            )
            session.add(row)
        else:
            row.quantity = quantity
            row.avg_price = avg_price
            if stop_loss is not None:
                row.stop_loss = stop_loss
            if take_profit is not None:
                row.take_profit = take_profit
        session.commit()


def close_position(symbol: str) -> None:
    with SessionLocal() as session:
        row = (
            session.query(Position)
            .filter(Position.symbol == symbol, Position.closed_at.is_(None))
            .one_or_none()
        )
        if row is not None:
            row.closed_at = dt.datetime.now(dt.timezone.utc)
            session.commit()


def record_trade(
    symbol: str,
    side: str,
    quantity: float,
    price: float,
    commission: float,
    slippage: float,
    mode: str,
    pnl_realized: float | None,
    reason: str | None = None,
) -> None:
    with SessionLocal() as session:
        session.add(
            Trade(
                symbol=symbol,
                side=OrderSide(side),
                quantity=quantity,
                price=price,
                commission=commission,
                slippage=slippage,
                mode=TradeMode(mode),
                pnl_realized=pnl_realized,
                reason=reason,
            )
        )
        session.commit()


def get_recent_trades(limit: int = 20) -> list[dict]:
    with SessionLocal() as session:
        rows = (
            session.query(Trade)
            .order_by(Trade.executed_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "symbol": t.symbol,
                "side": t.side.value,
                "quantity": t.quantity,
                "price": t.price,
                "commission": t.commission,
                "pnl_realized": t.pnl_realized,
                "mode": t.mode.value,
                "executed_at": t.executed_at.isoformat(),
            }
            for t in rows
        ]


def record_signal(
    symbol: str,
    side: str,
    reason: str,
    confidence: float,
    suggested_stop_loss: float | None,
    suggested_take_profit: float | None,
    strategy_name: str,
) -> None:
    with SessionLocal() as session:
        session.add(
            Signal(
                symbol=symbol,
                side=OrderSide(side),
                reason=reason,
                confidence=confidence,
                suggested_stop_loss=suggested_stop_loss,
                suggested_take_profit=suggested_take_profit,
                strategy_name=strategy_name,
            )
        )
        session.commit()


def record_audit_log(event_type: str, message: str) -> None:
    with SessionLocal() as session:
        session.add(AuditLog(event_type=event_type, message=message))
        session.commit()
    logger.info("[AUDIT] %s: %s", event_type, message)


def update_daily_metric(trade_pnl: float, ending_balance: float) -> None:
    today = dt.datetime.now(dt.timezone.utc).date()
    today_dt = dt.datetime.combine(today, dt.time.min)
    with SessionLocal() as session:
        row = session.query(DailyMetric).filter(DailyMetric.date == today_dt).one_or_none()
        if row is None:
            row = DailyMetric(
                date=today_dt,
                starting_balance=ending_balance - trade_pnl,
                ending_balance=ending_balance,
                realized_pnl=trade_pnl,
                trades_count=1,
            )
            session.add(row)
        else:
            row.ending_balance = ending_balance
            row.realized_pnl += trade_pnl
            row.trades_count += 1
        session.commit()


def get_today_metric() -> dict | None:
    today = dt.datetime.now(dt.timezone.utc).date()
    today_dt = dt.datetime.combine(today, dt.time.min)
    with SessionLocal() as session:
        row = session.query(DailyMetric).filter(DailyMetric.date == today_dt).one_or_none()
        if row is None:
            return None
        return {
            "date": row.date.date().isoformat(),
            "starting_balance": row.starting_balance,
            "ending_balance": row.ending_balance,
            "realized_pnl": row.realized_pnl,
            "trades_count": row.trades_count,
            "trading_blocked": row.trading_blocked,
        }


def get_status_snapshot(initial_capital: float) -> dict:
    cash, realized_pnl = get_or_create_account_state(initial_capital)
    return {
        "cash": cash,
        "realized_pnl": realized_pnl,
        "positions": get_open_positions(),
        "recent_trades": get_recent_trades(limit=10),
        "today": get_today_metric(),
    }
