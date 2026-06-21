"""
Dashboard de consola (rich) para ver de forma clara el estado de la
cuenta de paper trading: efectivo, posiciones abiertas, últimas
operaciones y PnL del día — con colores (verde = ganancia, rojo = pérdida).

Pensado para usuarios que no necesitan leer JSON ni logs crudos.
"""
from __future__ import annotations

import time

from rich.align import Align
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from bot_trader.config.settings import settings
from bot_trader.database import repository


def _pnl_text(value: float | None, *, with_sign: bool = True) -> Text:
    if value is None:
        return Text("-", style="dim")
    style = "bold green" if value > 0 else ("bold red" if value < 0 else "white")
    sign = "+" if value > 0 and with_sign else ""
    return Text(f"{sign}{value:,.2f}", style=style)


def _build_summary_panel(snapshot: dict) -> Panel:
    cash = snapshot["cash"]
    realized_pnl = snapshot["realized_pnl"]
    initial_capital = settings.risk.capital_inicial_demo
    pnl_percent = (realized_pnl / initial_capital * 100) if initial_capital else 0.0

    body = Table.grid(padding=(0, 2))
    body.add_column(justify="left", style="bold")
    body.add_column(justify="right")

    body.add_row("Capital inicial:", f"{initial_capital:,.2f}")
    body.add_row("Efectivo disponible:", Text(f"{cash:,.2f}", style="bold cyan"))
    body.add_row("PnL realizado acumulado:", _pnl_text(realized_pnl))
    body.add_row("Rendimiento sobre capital inicial:", _pnl_text(pnl_percent, with_sign=True))

    border_style = "green" if realized_pnl >= 0 else "red"
    return Panel(body, title="💰 Cuenta de Paper Trading", border_style=border_style, expand=False)


def _build_positions_table(snapshot: dict) -> Table:
    table = Table(title="📈 Posiciones abiertas", expand=False, show_lines=False)
    table.add_column("Símbolo", style="bold")
    table.add_column("Cantidad", justify="right")
    table.add_column("Precio prom.", justify="right")
    table.add_column("Stop loss", justify="right", style="red")
    table.add_column("Take profit", justify="right", style="green")

    if not snapshot["positions"]:
        table.add_row(Text("Sin posiciones abiertas", style="dim italic"), "", "", "", "")
        return table

    for symbol, pos in snapshot["positions"].items():
        table.add_row(
            symbol,
            f"{pos['quantity']:.4f}",
            f"{pos['avg_price']:.2f}",
            f"{pos['stop_loss']:.2f}" if pos["stop_loss"] else "-",
            f"{pos['take_profit']:.2f}" if pos["take_profit"] else "-",
        )
    return table


def _build_trades_table(snapshot: dict) -> Table:
    table = Table(title="🧾 Últimas operaciones", expand=False)
    table.add_column("Fecha/Hora")
    table.add_column("Modo")
    table.add_column("Lado")
    table.add_column("Símbolo", style="bold")
    table.add_column("Cantidad", justify="right")
    table.add_column("Precio", justify="right")
    table.add_column("PnL", justify="right")

    if not snapshot["recent_trades"]:
        table.add_row(Text("Todavía no hay operaciones", style="dim italic"), "", "", "", "", "", "")
        return table

    for trade in snapshot["recent_trades"]:
        side_style = "green" if trade["side"] == "buy" else "yellow"
        side_label = Text(trade["side"].upper(), style=f"bold {side_style}")
        timestamp = trade["executed_at"].replace("T", " ").split(".")[0]
        table.add_row(
            timestamp,
            trade["mode"],
            side_label,
            trade["symbol"],
            f"{trade['quantity']:.4f}",
            f"{trade['price']:.2f}",
            _pnl_text(trade["pnl_realized"]),
        )
    return table


def _build_today_panel(snapshot: dict) -> Panel:
    today = snapshot["today"]
    if today is None:
        body: object = Text("Sin operaciones cerradas hoy todavía.", style="dim italic")
        border_style = "grey50"
    else:
        body = Table.grid(padding=(0, 2))
        body.add_column(justify="left", style="bold")
        body.add_column(justify="right")
        body.add_row("PnL del día:", _pnl_text(today["realized_pnl"]))
        body.add_row("Operaciones cerradas hoy:", str(today["trades_count"]))
        blocked_text = Text("SÍ — límite de riesgo alcanzado", style="bold red") if today["trading_blocked"] else Text("No", style="green")
        body.add_row("¿Trading bloqueado?", blocked_text)
        border_style = "red" if today["trading_blocked"] else "blue"

    return Panel(body, title="📅 Hoy", border_style=border_style, expand=False)


def build_dashboard() -> Group:
    snapshot = repository.get_status_snapshot(settings.risk.capital_inicial_demo)
    return Group(
        _build_summary_panel(snapshot),
        _build_today_panel(snapshot),
        _build_positions_table(snapshot),
        _build_trades_table(snapshot),
    )


def show_dashboard_once() -> None:
    console = Console()
    console.print(build_dashboard())
    console.print(
        Align.left(
            Text(
                "Recordatorio: esto es dinero ficticio (paper trading). "
                "Resultados pasados no garantizan resultados futuros.",
                style="dim italic",
            )
        )
    )


def watch_dashboard(refresh_seconds: float = 5.0) -> None:
    """Refresca el dashboard cada `refresh_seconds` hasta Ctrl+C. Útil
    para dejarlo abierto en una terminal mientras corre `paper --live`."""
    console = Console()
    try:
        with Live(build_dashboard(), console=console, refresh_per_second=1, screen=False) as live:
            while True:
                time.sleep(refresh_seconds)
                live.update(build_dashboard())
    except KeyboardInterrupt:
        console.print("\n[dim]Dashboard detenido.[/dim]")
