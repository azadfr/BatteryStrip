from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from .constants import LOG_NAME
from .paths import app_path


def configure_logging() -> logging.Logger:
    logger = logging.getLogger("battery_strip")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(
        app_path(LOG_NAME), maxBytes=1_500_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(threadName)s: %(message)s"))
    logger.addHandler(handler)
    return logger
