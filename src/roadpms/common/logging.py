"""统一日志。级别可用环境变量 ``ROADPMS_LOG`` 覆盖。"""

from __future__ import annotations

import logging
import os

_FORMAT = "%(asctime)s %(levelname)-7s %(name)-22s | %(message)s"
_DATEFMT = "%H:%M:%S"


def get_logger(name: str = "roadpms", level: str | int | None = None) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_FORMAT, datefmt=_DATEFMT))
        logger.addHandler(handler)
    resolved = level or os.environ.get("ROADPMS_LOG", "INFO")
    logger.setLevel(resolved.upper() if isinstance(resolved, str) else resolved)
    logger.propagate = False
    return logger
