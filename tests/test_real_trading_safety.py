"""
Tests de seguridad: verifican que NUNCA se pueda enviar una orden real
si REAL_TRADING_ENABLED=false, sin importar el modo del cliente. Estos
tests son los más importantes del proyecto: si fallan, no continuar.
"""
import pytest

from bot_trader.broker.iol_client import IOLClient, RealTradingDisabledError
from bot_trader.config import settings as settings_module


@pytest.fixture(autouse=True)
def force_real_trading_disabled():
    """Fuerza REAL_TRADING_ENABLED=false para todos los tests de este archivo,
    independientemente de lo que tenga el .env local del desarrollador.
    Settings es un dataclass frozen, así que se restaura manualmente."""
    original = settings_module.settings.real_trading_enabled
    object.__setattr__(settings_module.settings, "real_trading_enabled", False)
    yield
    object.__setattr__(settings_module.settings, "real_trading_enabled", original)


def test_place_order_in_demo_mode_never_hits_network(monkeypatch):
    client = IOLClient(demo_mode=True)

    def fail_if_called(*args, **kwargs):
        raise AssertionError("¡Se intentó pegarle a la red en modo demo!")

    monkeypatch.setattr(client._client, "post", fail_if_called)

    result = client.place_order(symbol="AAPL", side="buy", quantity=1, price=100)
    assert result["status"] == "demo_simulated"


def test_place_order_in_real_mode_blocked_when_flag_disabled(monkeypatch):
    client = IOLClient(demo_mode=False)

    def fail_if_called(*args, **kwargs):
        raise AssertionError("¡Se intentó enviar una orden real con la bandera en false!")

    monkeypatch.setattr(client._client, "post", fail_if_called)

    with pytest.raises(RealTradingDisabledError):
        client.place_order(symbol="AAPL", side="buy", quantity=1, price=100)


def test_cancel_order_blocked_when_flag_disabled(monkeypatch):
    client = IOLClient(demo_mode=False)

    def fail_if_called(*args, **kwargs):
        raise AssertionError("¡Se intentó cancelar una orden real con la bandera en false!")

    monkeypatch.setattr(client._client, "post", fail_if_called)

    with pytest.raises(RealTradingDisabledError):
        client.cancel_order(order_id="123")


def test_place_order_rejects_invalid_quantity():
    client = IOLClient(demo_mode=True)
    with pytest.raises(ValueError):
        client.place_order(symbol="AAPL", side="buy", quantity=0, price=100)


def test_place_order_rejects_invalid_symbol():
    client = IOLClient(demo_mode=True)
    with pytest.raises(ValueError):
        client.place_order(symbol="", side="buy", quantity=1, price=100)
