"""
scraper/logger.py
-----------------
Sets up per-domain loggers that write to both the console and a domain-specific
logs.txt file inside the output directory.
"""

import logging
import sys
from pathlib import Path
from typing import Optional


def get_logger(name: str, log_file: "Optional[Path]" = None, level: str = "INFO") -> logging.Logger:
    """
    Return a named logger.  If *log_file* is provided the logger also writes
    every message to that file (appending).

    Parameters
    ----------
    name:
        Logger name — usually the domain being scraped.
    log_file:
        Optional path to a .txt file for persistent log output.
    level:
        Logging level string, e.g. "DEBUG", "INFO", "WARNING", "ERROR".
    """
    logger = logging.getLogger(name)

    # Avoid adding duplicate handlers if the logger is requested more than once
    if logger.handlers:
        return logger

    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # File handler (optional)
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(numeric_level)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    # Don't propagate to the root logger so messages aren't doubled
    logger.propagate = False

    return logger


def get_root_logger(level: str = "INFO") -> logging.Logger:
    """Return the application-level root logger (no file handler)."""
    return get_logger("scraper", level=level)
