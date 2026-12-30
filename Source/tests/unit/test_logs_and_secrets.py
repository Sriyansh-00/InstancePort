from __future__ import annotations

import logging

import pytest

from snmigrate.core.errors import MissingSecretError
from snmigrate.core.logs import ScrubbingFormatter, register_secret, scrub
from snmigrate.core.secrets import SecretStore


def test_registered_secret_is_masked() -> None:
    register_secret("hunter2-secret")
    assert "hunter2" not in scrub("login with hunter2-secret now")


def test_authorization_and_json_password_patterns_masked() -> None:
    text = 'Authorization: Basic YWRtaW46cHc= {"password": "abc123", "user": "x"}'
    cleaned = scrub(text)
    assert "YWRtaW46cHc=" not in cleaned
    assert "abc123" not in cleaned
    assert '"user": "x"' in cleaned


def test_formatter_scrubs_exception_text() -> None:
    register_secret("topsecret-value")
    try:
        raise RuntimeError("failed with topsecret-value")
    except RuntimeError:
        import sys

        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    assert "topsecret-value" not in ScrubbingFormatter("%(message)s").format(record)


def test_secret_store_roundtrip_and_missing() -> None:
    store = SecretStore()
    store.set("source-pdi", "pw-12345")
    assert store.get("source-pdi") == "pw-12345"
    assert "pw-12345" not in scrub("value pw-12345")  # get() registers the secret for scrubbing
    with pytest.raises(MissingSecretError):
        store.get("nope")
