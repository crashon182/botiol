"""
Loop de paper trading "en vivo": consulta la cotización actual en IOL
periódicamente, evalúa la estrategia y ejecuta/persiste operaciones
simuladas contra dinero ficticio. NUNCA envía órdenes reales: usa
IOLClient en demo_mode=True solo para leer datos de mercado.

Los endpoints de `get_market_data` / `get_historical_prices` están
verificados contra el spec oficial de IOL (ver comentarios en
bot_trader/broker/iol_client.py). Si de todos modos fallan al autenticar
o cotizar, puede ser por estado de la cuenta (API no activada, fuera de
horario de mercado, símbolo/mercado incorrecto) — revisar el mensaje de
error de IOL, que viaja en la excepción.
"""
from __future__ import annotations

import datetime as dt
import threading

import pandas as pd

from bot_trader.broker.iol_client import IOLAPIError, IOLAuthenticationError, IOLClient
from bot_trader.broker.market_data import fetch_historical_dataframe
from bot_trader.broker.persistent_paper_broker import PersistentPaperBroker
from bot_trader.config.settings import settings
from bot_trader.database import repository
from bot_trader.database.models import init_db
from bot_trader.risk.risk_manager import RiskManager
from bot_trader.strategies.ema_rsi_trend import EMARSITrendStrategy
from bot_trader.utils.logger import get_logger

logger = get_logger(__name__)


class PaperLiveRunner:
    """Orquesta IOLClient (solo lectura de cotizaciones) + estrategia +
    RiskManager + PersistentPaperBroker en un loop de polling."""

    def __init__(
        self,
        symbol: str,
        market: str = "bCBA",
        poll_interval_seconds: int = 60,
        lookback_days: int = 400,
    ) -> None:
        self.symbol = symbol
        self.market = market
        self.poll_interval_seconds = poll_interval_seconds
        self.lookback_days = lookback_days
        self.strategy = EMARSITrendStrategy(
            stop_loss_percent=settings.risk.default_stop_loss_percent,
            take_profit_percent=settings.risk.default_take_profit_percent,
        )
        self.risk_manager = RiskManager()
        self.broker = PersistentPaperBroker.from_db()
        self.client = IOLClient(demo_mode=True)
        self._stop_event = threading.Event()
        self._history: pd.DataFrame | None = None

    def stop(self) -> None:
        self._stop_event.set()

    def _bootstrap_history(self) -> None:
        logger.info("Autenticando contra IOL para traer histórico de %s...", self.symbol)
        self.client.authenticate()
        to_date = dt.date.today()
        from_date = to_date - dt.timedelta(days=self.lookback_days)
        self._history = fetch_historical_dataframe(
            self.client, self.symbol, "1d", from_date, to_date
        )
        if len(self._history) < 200:
            logger.warning(
                "Solo se obtuvieron %d velas históricas para %s; la estrategia "
                "necesita al menos ~200 para calcular EMA200.",
                len(self._history),
                self.symbol,
            )

    def _current_bar_with_live_price(self, live_price: float) -> pd.DataFrame:
        """Devuelve el histórico con la última vela actualizada para
        reflejar el precio actual ("vela de hoy en progreso")."""
        df = self._history.copy()
        today = pd.Timestamp(dt.date.today())
        last_ts = df.index[-1]

        if last_ts.normalize() == today:
            df.loc[last_ts, "close"] = live_price
            df.loc[last_ts, "high"] = max(df.loc[last_ts, "high"], live_price)
            df.loc[last_ts, "low"] = min(df.loc[last_ts, "low"], live_price)
        else:
            new_row = pd.DataFrame(
                {
                    "open": [live_price],
                    "high": [live_price],
                    "low": [live_price],
                    "close": [live_price],
                    "volume": [df["volume"].iloc[-1]],
                },
                index=[today],
            )
            df = pd.concat([df, new_row])
        return df

    def _run_iteration(self) -> None:
        try:
            quote = self.client.get_market_data(self.symbol, market=self.market)
        except (IOLAPIError, IOLAuthenticationError) as exc:
            logger.error("No se pudo obtener cotización de %s: %s", self.symbol, exc)
            return

        # "ultimoPrecio" es el campo confirmado contra CotizacionModel en
        # el spec oficial de IOL (/v2/swagger).
        live_price = quote.get("ultimoPrecio", quote.get("close"))
        if live_price is None:
            logger.error("La respuesta de cotización no tiene un precio reconocible: %s", quote)
            return
        live_price = float(live_price)

        working_df = self._current_bar_with_live_price(live_price)
        positions = self.broker.get_positions()
        has_position = self.symbol in positions
        position = positions.get(self.symbol)

        signal = self.strategy.generate_signal(
            symbol=self.symbol,
            data=working_df,
            has_open_position=has_position,
            position_avg_price=position.avg_price if position else None,
            position_stop_loss=position.stop_loss if position else None,
            position_take_profit=position.take_profit if position else None,
        )

        if signal is not None:
            repository.record_signal(
                symbol=signal.symbol,
                side=signal.side,
                reason=signal.reason,
                confidence=signal.confidence,
                suggested_stop_loss=signal.suggested_stop_loss,
                suggested_take_profit=signal.suggested_take_profit,
                strategy_name=self.strategy.name,
            )

        if signal is None:
            logger.info("[%s] Sin señal. Precio actual: %.2f", self.symbol, live_price)
            return

        if signal.side == "buy" and not has_position:
            self._try_buy(signal, live_price)
        elif signal.side == "sell" and has_position and position is not None:
            self._sell(position.quantity, live_price)
        else:
            logger.info(
                "[%s] Señal '%s' generada pero no aplicable al estado actual de la posición.",
                self.symbol,
                signal.side,
            )

    def _try_buy(self, signal, live_price: float) -> None:
        allowed, reason = self.risk_manager.can_open_trade(self.broker.get_balance())
        if not allowed:
            logger.warning("Compra de %s bloqueada por riesgo: %s", self.symbol, reason)
            repository.record_audit_log("risk_blocked", f"{self.symbol}: {reason}")
            return

        stop_loss = signal.suggested_stop_loss or live_price * 0.98
        quantity = self.risk_manager.calculate_position_size(
            current_balance=self.broker.get_balance(),
            entry_price=live_price,
            stop_loss_price=stop_loss,
        )
        if quantity <= 0:
            logger.info("Tamaño de posición calculado es cero; no se ejecuta compra.")
            return

        trade = self.broker.buy(
            symbol=self.symbol,
            quantity=quantity,
            price=live_price,
            stop_loss=stop_loss,
            take_profit=signal.suggested_take_profit,
        )
        logger.info(
            "[PAPER-LIVE] Compra ejecutada: %s x%.4f @ %.2f", self.symbol, trade.quantity, trade.price
        )

    def _sell(self, quantity: float, live_price: float) -> None:
        trade = self.broker.sell(symbol=self.symbol, quantity=quantity, price=live_price)
        self.risk_manager.update_daily_pnl(trade.pnl_realized or 0.0, self.broker.get_balance())
        logger.info(
            "[PAPER-LIVE] Venta ejecutada: %s x%.4f @ %.2f (PnL %.2f)",
            self.symbol,
            trade.quantity,
            trade.price,
            trade.pnl_realized or 0.0,
        )

    def run(self, max_iterations: int | None = None) -> None:
        init_db()
        if not settings.iol.is_complete():
            raise RuntimeError(
                "Faltan credenciales IOL_USERNAME/IOL_PASSWORD en .env: el modo "
                "paper en vivo necesita autenticarse contra IOL para leer "
                "cotizaciones (nunca envía órdenes reales). Para probar sin "
                "credenciales, usá: python main.py paper --symbol <symbol> --csv <archivo>"
            )

        self._bootstrap_history()
        logger.info(
            "Paper trading en vivo iniciado para %s (poll cada %ss). Ctrl+C para detener.",
            self.symbol,
            self.poll_interval_seconds,
        )

        iterations = 0
        while not self._stop_event.is_set():
            try:
                self._run_iteration()
            except Exception as exc:  # nunca tirar abajo el loop por un error puntual
                logger.error("Error inesperado en la iteración de paper trading: %s", exc)

            iterations += 1
            if max_iterations is not None and iterations >= max_iterations:
                break
            self._stop_event.wait(self.poll_interval_seconds)

        logger.info("Paper trading en vivo detenido para %s.", self.symbol)
