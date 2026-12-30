"""Exception hierarchy shared by every layer."""

from __future__ import annotations


class SnMigrateError(Exception):
    """Base class for all application errors."""


class ConfigError(SnMigrateError):
    """Invalid or unsafe configuration (for example a non-HTTPS instance URL)."""


class MissingSecretError(SnMigrateError):
    """A referenced secret is not present in Windows Credential Manager."""


class SnHttpError(SnMigrateError):
    """A ServiceNow call returned an unexpected status or failed in transit."""

    def __init__(self, method: str, url: str, status: int | None, detail: str) -> None:
        self.method = method
        self.url = url
        self.status = status
        self.detail = detail
        super().__init__(f"{method} {url} -> {status}: {detail}")
