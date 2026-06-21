"""
Configuración centralizada de logging.

Regla de seguridad: ningún logger de este proyecto debe recibir tokens,
passwords ni headers de autorización como argumento. Usar siempre
`mask_secret()` si hace falta loguear que una credencial "existe".
"""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from bot_trader.config.settings import settings

_CONFIGURED = False


def mask_secret(value: str | None, visible_chars: int = 2) -> str:
    """Enmascara un secreto para poder loguear su presencia sin exponerlo."""
    if not value:
        return "<vacío>"
    if len(value) <= visible_chars:
        return "*" * len(value)
    return value[:visible_chars] + "*" * (len(value) - visible_chars)


def setup_logging() -> None:
    """Configura el logger raíz una sola vez por proceso."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root = logging.getLogger()
    root.setLevel(level)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    root.addHandler(console_handler)

    file_handler = RotatingFileHandler(
        settings.log_file, maxBytes=5_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    setup_logging()
    return logging.getLogger(name)
