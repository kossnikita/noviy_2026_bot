from __future__ import annotations

import logging
import os

_LOGGING_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def configure_logging(*, default_level: str = "INFO") -> None:
    """Configure root logging once (safe to call from every entrypoint)."""
    root = logging.getLogger()
    if root.handlers:
        return
    level_name = (os.getenv("LOG_LEVEL") or default_level).strip().upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(level=level, format=_LOGGING_FORMAT)
