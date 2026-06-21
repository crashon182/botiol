#!/usr/bin/env python3
"""
Punto de entrada CLI del bot.

Modos:
  backtest  -> corre la estrategia sobre datos históricos (CSV o IOL)
  paper     -> simula trading en "tiempo real" con dinero ficticio
  analyze   -> corre la estrategia una sola vez sobre el último estado
               del mercado y muestra la señal (si hay alguna)
  live      -> modo real. Bloqueado a menos que REAL_TRADING_ENABLED=true
               Y el usuario confirme explícitamente en consola.

Ejemplos:
  python main.py backtest --symbol AAPL --csv data/AAPL.csv
  python main.py paper --symbol AAPL --csv data/AAPL.csv
  python main.py analyze --symbol AAPL --csv data/AAPL.csv
  python main.py live --symbol AAPL

⚠️ El ticker debe coincidir EXACTAMENTE con el instrumento tal como
figura en IOL (puede no ser idéntico al ticker original de EEUU para
CEDEARs). AAPL, MSFT, KO y MELI se usan acá solo como ejemplos genéricos.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

import pandas as pd

from bot_trader.backtest.engine import BacktestEngine
from bot_trader.cli.dashboard import show_dashboard_once, watch_dashboard
from bot_trader.broker.iol_client import IOLClient, RealTradingDisabledError
from bot_trader.broker.market_data import fetch_historical_dataframe
from bot_trader.broker.persistent_paper_broker import PersistentPaperBroker
from bot_trader.config.settings import settings
from bot_trader.database import repository
from bot_trader.database.models import init_db
from bot_trader.risk.risk_manager import RiskManager
from bot_trader.runner import PaperLiveRunner
from bot_trader.strategies.ema_rsi_trend import EMARSITrendStrategy
from bot_trader.utils.logger import get_logger

logger = get_logger("main")


def load_dataframe(args: argparse.Namespace) -> pd.DataFrame:
    """Carga datos OHLCV desde un CSV local o desde la API de IOL."""
    if args.csv:
        df = pd.read_csv(args.csv, parse_dates=["timestamp"]).set_index("timestamp")
        required = {"open", "high", "low", "close", "volume"}
        missing = required - set(df.columns)
        if missing:
            raise ValueError(f"El CSV no tiene las columnas requeridas: {missing}")
        return df.sort_index()

    logger.info("No se especificó --csv: intentando obtener histórico desde IOL.")
    client = IOLClient(demo_mode=True)
    client.authenticate()
    return fetch_historical_dataframe(
        client,
        symbol=args.symbol,
        timeframe=getattr(args, "timeframe", "1d"),
        from_date=dt.date.fromisoformat(args.from_date),
        to_date=dt.date.fromisoformat(args.to_date),
    )


def cmd_backtest(args: argparse.Namespace) -> None:
    data = load_dataframe(args)
    strategy = EMARSITrendStrategy(
        stop_loss_percent=settings.risk.default_stop_loss_percent,
        take_profit_percent=settings.risk.default_take_profit_percent,
    )
    engine = BacktestEngine(strategy=strategy, initial_capital=settings.risk.capital_inicial_demo)
    result = engine.run(symbol=args.symbol, data=data)
    print("\n=== RESULTADO DE BACKTEST ===")
    print(result.summary())
    print("\nRecordatorio: resultados de backtest NO garantizan resultados futuros.")


def cmd_analyze(args: argparse.Namespace) -> None:
    data = load_dataframe(args)
    strategy = EMARSITrendStrategy()
    signal = strategy.generate_signal(symbol=args.symbol, data=data, has_open_position=False)
    if signal is None:
        print(f"Sin señal para {args.symbol} en este momento.")
    else:
        print("Señal generada:")
        print(signal.to_dict())


def cmd_paper(args: argparse.Namespace) -> None:
    if args.live:
        runner = PaperLiveRunner(
            symbol=args.symbol,
            market=args.market,
            poll_interval_seconds=args.interval,
        )
        try:
            runner.run(max_iterations=args.max_iterations)
        except RuntimeError as exc:
            print(f"No se pudo iniciar paper trading en vivo: {exc}")
            sys.exit(1)
        except KeyboardInterrupt:
            runner.stop()
            print("\nPaper trading en vivo detenido por el usuario.")
        return

    # Modo de una sola evaluación sobre un CSV histórico. El estado de la
    # cuenta (efectivo, posiciones) se persiste en la base de datos, así
    # que correr este comando varias veces va acumulando resultado real
    # entre ejecuciones (a diferencia de un PaperBroker en memoria).
    data = load_dataframe(args)
    strategy = EMARSITrendStrategy(
        stop_loss_percent=settings.risk.default_stop_loss_percent,
        take_profit_percent=settings.risk.default_take_profit_percent,
    )
    broker = PersistentPaperBroker.from_db()
    risk_manager = RiskManager()

    logger.info(
        "Evaluando paper trading para %s. Efectivo actual: %.2f",
        args.symbol,
        broker.get_balance(),
    )

    positions = broker.get_positions()
    has_position = args.symbol in positions
    position = positions.get(args.symbol)
    current_price = float(data["close"].iloc[-1])

    signal = strategy.generate_signal(
        symbol=args.symbol,
        data=data,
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
            strategy_name=strategy.name,
        )

    if signal is None:
        print(f"Sin señal de trading para {args.symbol}.")
        return

    print(f"Señal: {signal.to_dict()}")

    if signal.side == "buy" and not has_position:
        allowed, reason = risk_manager.can_open_trade(broker.get_balance())
        if not allowed:
            print(f"Operación bloqueada por gestión de riesgo: {reason}")
            return
        stop_loss = signal.suggested_stop_loss or current_price * 0.98
        quantity = risk_manager.calculate_position_size(
            current_balance=broker.get_balance(),
            entry_price=current_price,
            stop_loss_price=stop_loss,
        )
        if quantity <= 0:
            print("Tamaño de posición calculado es cero; no se ejecuta orden.")
            return
        trade = broker.buy(
            symbol=args.symbol,
            quantity=quantity,
            price=current_price,
            stop_loss=stop_loss,
            take_profit=signal.suggested_take_profit,
        )
        print(f"Compra simulada ejecutada y guardada: {trade}")
    elif signal.side == "sell" and has_position:
        trade = broker.sell(symbol=args.symbol, quantity=position.quantity, price=current_price)
        risk_manager.update_daily_pnl(trade.pnl_realized or 0.0, broker.get_balance())
        print(f"Venta simulada ejecutada y guardada: {trade}")
    else:
        print("Señal generada pero no aplicable al estado actual de la posición.")


def cmd_status(args: argparse.Namespace) -> None:
    if args.watch:
        watch_dashboard(refresh_seconds=args.refresh)
    else:
        show_dashboard_once()


def cmd_live(args: argparse.Namespace) -> None:
    print("=" * 70)
    print("MODO LIVE — TRADING CON DINERO REAL")
    print("=" * 70)

    if not settings.real_trading_enabled:
        print(
            "REAL_TRADING_ENABLED=false en el entorno. El sistema NO puede "
            "operar con dinero real bajo ninguna circunstancia mientras esta "
            "bandera esté en false. Abortando."
        )
        logger.warning("Intento de modo live bloqueado: REAL_TRADING_ENABLED=false")
        sys.exit(1)

    print(
        "Estás a punto de operar con DINERO REAL en tu cuenta de IOL.\n"
        "Esta acción puede generar pérdidas de capital.\n"
    )
    confirmation = input(
        f"Escribí exactamente 'CONFIRMO OPERAR REAL {args.symbol}' para continuar: "
    )
    expected = f"CONFIRMO OPERAR REAL {args.symbol}"
    if confirmation.strip() != expected:
        print("Confirmación inválida. Abortando modo live.")
        logger.warning("Confirmación de modo live inválida para %s", args.symbol)
        sys.exit(1)

    logger.warning("CONFIRMACIÓN ACEPTADA: iniciando modo LIVE para %s", args.symbol)

    client = IOLClient(demo_mode=False)
    try:
        client.authenticate()
    except Exception as exc:
        logger.error("No se pudo autenticar contra IOL: %s", exc)
        print(f"Error de autenticación: {exc}")
        sys.exit(1)

    strategy = EMARSITrendStrategy(
        stop_loss_percent=settings.risk.default_stop_loss_percent,
        take_profit_percent=settings.risk.default_take_profit_percent,
    )
    risk_manager = RiskManager()

    data = load_dataframe(args)
    signal = strategy.generate_signal(symbol=args.symbol, data=data, has_open_position=False)
    if signal is None or signal.side != "buy":
        print("No hay señal de compra en este momento. No se envía ninguna orden.")
        return

    try:
        current_balance = client.get_available_balance()
        current_price = float(data["close"].iloc[-1])
        risk_manager.validate_order(
            symbol=args.symbol,
            quantity=1,
            price=current_price,
            stop_loss=signal.suggested_stop_loss,
            current_balance=current_balance,
        )
        quantity = risk_manager.calculate_position_size(
            current_balance=current_balance,
            entry_price=current_price,
            stop_loss_price=signal.suggested_stop_loss,
        )
        result = client.place_order(
            symbol=args.symbol,
            side="buy",
            quantity=quantity,
            price=current_price,
            order_type="market",
        )
        print(f"Orden enviada: {result}")
    except RealTradingDisabledError as exc:
        print(f"Bloqueado por seguridad: {exc}")
    except Exception as exc:
        logger.error("Error en modo live: %s", exc)
        print(f"Error: {exc}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Bot de trading IOL (paper/backtest/live)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    backtest_parser = subparsers.add_parser("backtest", help="Corre un backtest histórico")
    backtest_parser.add_argument("--symbol", required=True)
    backtest_parser.add_argument("--csv", default=None)
    backtest_parser.add_argument("--from", dest="from_date", default=None)
    backtest_parser.add_argument("--to", dest="to_date", default=None)
    backtest_parser.set_defaults(func=cmd_backtest)

    paper_parser = subparsers.add_parser("paper", help="Corre paper trading")
    paper_parser.add_argument("--symbol", required=True)
    paper_parser.add_argument("--csv", default=None, help="Evalúa una sola vez sobre este CSV")
    paper_parser.add_argument("--timeframe", default="1d")
    paper_parser.add_argument(
        "--live",
        action="store_true",
        help="Corre en loop continuo, consultando cotizaciones reales de IOL (sin enviar órdenes reales)",
    )
    paper_parser.add_argument("--market", default="bCBA", help="Mercado IOL (ej. bCBA para CEDEARs)")
    paper_parser.add_argument(
        "--interval", type=int, default=60, help="Segundos entre consultas de cotización en modo --live"
    )
    paper_parser.add_argument(
        "--max-iterations",
        type=int,
        default=None,
        help="Detiene el loop --live después de N iteraciones (útil para pruebas)",
    )
    paper_parser.set_defaults(func=cmd_paper)

    analyze_parser = subparsers.add_parser("analyze", help="Analiza un símbolo y muestra señales")
    analyze_parser.add_argument("--symbol", required=True)
    analyze_parser.add_argument("--csv", default=None)
    analyze_parser.set_defaults(func=cmd_analyze)

    live_parser = subparsers.add_parser("live", help="Modo real (requiere REAL_TRADING_ENABLED=true)")
    live_parser.add_argument("--symbol", required=True)
    live_parser.add_argument("--csv", default=None)
    live_parser.set_defaults(func=cmd_live)

    status_parser = subparsers.add_parser("status", help="Muestra el estado actual de la cuenta de paper trading")
    status_parser.add_argument(
        "--watch",
        action="store_true",
        help="Deja el dashboard abierto, refrescándolo automáticamente (Ctrl+C para salir)",
    )
    status_parser.add_argument(
        "--refresh", type=float, default=5.0, help="Segundos entre refrescos en modo --watch"
    )
    status_parser.set_defaults(func=cmd_status)

    return parser


def main() -> None:
    init_db()
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
