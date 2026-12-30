"""Logging with secret scrubbing. Every handler output passes through ``scrub``."""

from __future__ import annotations

import logging
import re
from pathlib import Path

MASK = "***"
_SECRETS: set[str] = set()
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"(?i)(authorization\s*[:=]\s*)(basic|bearer)\s+[A-Za-z0-9._~+/=-]+"),
        r"\1\2 " + MASK,
    ),
    (
        re.compile(
            r'(?i)("?(?:password|passwd|secret|client_secret|access_token|refresh_token)"?'
            r'\s*[:=]\s*)"?[^",\s&}]+"?'
        ),
        r"\1" + MASK,
    ),
]


def register_secret(value: str) -> None:
    """Remember a secret so it is masked wherever it appears in text."""
    if value and len(value) >= 4:
        _SECRETS.add(value)


def clear_secrets() -> None:
    _SECRETS.clear()


def scrub(text: str) -> str:
    for secret in sorted(_SECRETS, key=len, reverse=True):
        text = text.replace(secret, MASK)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class ScrubbingFormatter(logging.Formatter):
    """Scrubs the fully formatted record, including exception text."""

    def format(self, record: logging.LogRecord) -> str:
        return scrub(super().format(record))


def configure_logging(level: int = logging.INFO, log_file: Path | None = None) -> None:
    formatter = ScrubbingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    root = logging.getLogger()
    root.setLevel(level)
    for handler in handlers:
        handler.setFormatter(formatter)
        root.addHandler(handler)
