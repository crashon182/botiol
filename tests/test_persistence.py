"""
Tests del flujo de persistencia: el efectivo, las posiciones y los
trades deben sobrevivir a la creación de un PersistentPaperBroker nuevo
(simulando una nueva invocación del CLI), y `status` debe reflejarlos.
"""
import pytest

from bot_trader.broker.persistent_paper_broker import PersistentPaperBroker
from bot_trader.database import repository
from bot_trader.database.models import (
    AccountState,
    DailyMetric,
    Position,
    SessionLocal,
    Signal,
    Trade,
    init_db,
)


@pytest.fixture(autouse=True)
def clean_db():
    """Limpia las tablas relevantes antes de cada test para que no se
    pisen entre sí (todas comparten la misma base de datos sqlite)."""
    init_db()
    with SessionLocal() as session:
        session.query(Trade).delete()
        session.query(Position).delete()
        session.query(Signal).delete()
        session.query(AccountState).delete()
        session.query(DailyMetric).delete()
        session.commit()
    yield


def test_buy_persists_cash_and_position():
    broker = PersistentPaperBroker.from_db(
        initial_capital=100_000, commission_percent=0, slippage_percent=0
    )
    broker.buy("GGAL", quantity=100, price=10)

    # Simula una nueva ejecución del CLI: nueva instancia, mismo estado en DB.
    broker_reloaded = PersistentPaperBroker.from_db(initial_capital=100_000)
    assert broker_reloaded.get_balance() == pytest.approx(99_000)
    positions = broker_reloaded.get_positions()
    assert positions["GGAL"].quantity == 100
    assert positions["GGAL"].avg_price == pytest.approx(10)


def test_sell_closes_position_and_persists_pnl():
    broker = PersistentPaperBroker.from_db(
        initial_capital=100_000, commission_percent=0, slippage_percent=0
    )
    broker.buy("GGAL", quantity=100, price=10)
    broker.sell("GGAL", quantity=100, price=12)

    broker_reloaded = PersistentPaperBroker.from_db(initial_capital=100_000)
    assert "GGAL" not in broker_reloaded.get_positions()
    assert broker_reloaded.realized_pnl == pytest.approx(200)  # (12-10)*100

    trades = repository.get_recent_trades(limit=10)
    assert len(trades) == 2
    assert trades[0]["side"] == "sell"


def test_status_snapshot_reflects_trades():
    broker = PersistentPaperBroker.from_db(
        initial_capital=50_000, commission_percent=0, slippage_percent=0
    )
    broker.buy("MELI", quantity=10, price=100)

    snapshot = repository.get_status_snapshot(initial_capital=50_000)
    assert snapshot["cash"] == pytest.approx(49_000)
    assert "MELI" in snapshot["positions"]
    assert len(snapshot["recent_trades"]) == 1
    # update_daily_metric solo se llama al cerrar una venta; con una compra
    # sola todavía no hay métrica del día.
    assert snapshot["today"] is None
