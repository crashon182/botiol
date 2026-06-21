"""
API FastAPI opcional para exponer el bot vía HTTP. Esta capa NUNCA debe
saltarse las validaciones de RiskManager ni la bandera
REAL_TRADING_ENABLED: simplemente expone las mismas operaciones del CLI.

Correr con:
    uvicorn bot_trader.api.app:app --reload
"""
from __future__ import annotations

import threading

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from bot_trader.config.settings import settings
from bot_trader.database import repository
from bot_trader.database.models import init_db
from bot_trader.runner import PaperLiveRunner
from bot_trader.utils.logger import get_logger

logger = get_logger(__name__)

app = FastAPI(
    title="Bot Trader IOL API",
    description=(
        "API de control para el bot de trading. Modo real bloqueado por "
        "defecto vía REAL_TRADING_ENABLED."
    ),
    version="0.1.0",
)

# Estado del loop de paper trading en vivo, compartido entre requests.
# Solo soporta correr un símbolo a la vez por proceso, que es suficiente
# para el alcance de este proyecto (un bot, una cuenta de paper trading).
_runner: PaperLiveRunner | None = None
_runner_thread: threading.Thread | None = None


class PaperStartRequest(BaseModel):
    symbol: str
    market: str = "bCBA"
    interval_seconds: int = 60


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    logger.info("API iniciada. REAL_TRADING_ENABLED=%s", settings.real_trading_enabled)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "real_trading_enabled": settings.real_trading_enabled}


@app.get("/portfolio")
def get_portfolio() -> dict:
    cash, realized_pnl = repository.get_or_create_account_state(settings.risk.capital_inicial_demo)
    return {"cash": cash, "realized_pnl": realized_pnl}


@app.get("/positions")
def get_positions() -> dict:
    return repository.get_open_positions()


@app.get("/trades")
def get_trades(limit: int = 20) -> list[dict]:
    return repository.get_recent_trades(limit=limit)


@app.get("/signals")
def get_signals() -> dict:
    # Placeholder: en una implementación completa esto debería leer de la
    # tabla `signals` en la base de datos, registrada por cada corrida.
    return {"message": "Consultar la tabla `signals` en la base de datos para histórico completo."}


@app.post("/analyze/{symbol}")
def analyze(symbol: str) -> dict:
    raise HTTPException(
        status_code=501,
        detail=(
            "Este endpoint requiere datos de mercado (CSV o IOLClient) que no "
            "se inyectan en esta API de referencia. Usar `python main.py analyze "
            f"--symbol {symbol} --csv <archivo>` o extender este endpoint para "
            "leer de la base de datos de precios históricos."
        ),
    )


@app.post("/paper/start")
def paper_start(request: PaperStartRequest) -> dict:
    global _runner, _runner_thread

    if _runner_thread is not None and _runner_thread.is_alive():
        raise HTTPException(
            status_code=409,
            detail="Ya hay un loop de paper trading corriendo. Llamar a /paper/stop primero.",
        )

    _runner = PaperLiveRunner(
        symbol=request.symbol,
        market=request.market,
        poll_interval_seconds=request.interval_seconds,
    )

    def _run() -> None:
        try:
            _runner.run()
        except RuntimeError as exc:
            logger.error("No se pudo iniciar paper trading en vivo: %s", exc)

    _runner_thread = threading.Thread(target=_run, daemon=True)
    _runner_thread.start()
    logger.info("Paper trading en vivo iniciado vía API para %s.", request.symbol)
    return {"status": "started", "symbol": request.symbol}


@app.post("/paper/stop")
def paper_stop() -> dict:
    global _runner, _runner_thread

    if _runner is None or _runner_thread is None or not _runner_thread.is_alive():
        return {"status": "not_running"}

    _runner.stop()
    _runner_thread.join(timeout=5)
    logger.info("Paper trading en vivo detenido vía API.")
    return {"status": "stopped"}


@app.post("/live/start")
def live_start() -> dict:
    if not settings.real_trading_enabled:
        logger.warning("Intento de iniciar modo live bloqueado vía API (REAL_TRADING_ENABLED=false)")
        raise HTTPException(
            status_code=403,
            detail=(
                "REAL_TRADING_ENABLED=false. El modo real está deshabilitado "
                "por defecto. Activarlo explícitamente solo después de probar "
                "a fondo el sistema en backtest y paper trading."
            ),
        )
    # Aun con la bandera en true, exigimos una confirmación adicional fuera
    # de banda (no vía HTTP) para evitar activaciones accidentales por API:
    # esta ruta deliberadamente NO ejecuta órdenes reales por sí sola.
    logger.warning("Solicitud de inicio de modo live recibida vía API.")
    return {
        "status": "acknowledged",
        "message": (
            "REAL_TRADING_ENABLED=true detectado, pero la API no ejecuta "
            "órdenes reales automáticamente. Usar `python main.py live "
            "--symbol <symbol>` para la confirmación interactiva obligatoria."
        ),
    }
