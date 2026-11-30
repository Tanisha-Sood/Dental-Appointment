"""Logging setup: one log file per day inside the logs/ folder (logs/2026-11-30.log).

Usage:
    from dental_agent.logger import get_logger
    log = get_logger(__name__)
"""
import logging
import sys
from datetime import date
from pathlib import Path

from dental_agent.config import settings

ROOT_NAME = "dental"
_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


class DailyFileHandler(logging.Handler):
    """Writes each record to <log_dir>/YYYY-MM-DD.log, rolling over at midnight."""

    def __init__(self, log_dir: Path):
        super().__init__()
        self.log_dir = Path(log_dir)

    def current_path(self) -> Path:
        return self.log_dir / f"{date.today():%Y-%m-%d}.log"

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            with open(self.current_path(), "a", encoding="utf-8") as fh:
                fh.write(self.format(record) + "\n")
        except Exception:  # never let logging crash the app
            self.handleError(record)


def setup_logging(log_dir: Path | None = None, level: str | None = None) -> logging.Logger:
    """Configure the root 'dental' logger (idempotent)."""
    root = logging.getLogger(ROOT_NAME)
    root.setLevel(getattr(logging, (level or settings.LOG_LEVEL), logging.INFO))
    root.propagate = False

    for h in list(root.handlers):  # reconfigure cleanly (useful in tests)
        root.removeHandler(h)

    formatter = logging.Formatter(_FORMAT)
    file_handler = DailyFileHandler(log_dir or settings.LOG_DIR)
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(getattr(logging, settings.CONSOLE_LOG_LEVEL, logging.INFO))
    console.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%H:%M:%S"))
    root.addHandler(console)
    return root


def get_logger(name: str) -> logging.Logger:
    root = logging.getLogger(ROOT_NAME)
    if not root.handlers:
        setup_logging()
    short = name.replace("dental_agent.", "")
    return logging.getLogger(f"{ROOT_NAME}.{short}")
