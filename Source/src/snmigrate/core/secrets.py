"""Secret storage backed by Windows Credential Manager (via ``keyring``).

Profiles store only a secret *reference*; the secret itself never touches disk
or settings files.

CLI:  python -m snmigrate.core.secrets set source-pdi
"""

from __future__ import annotations

import getpass
import sys

import keyring

from snmigrate.core.errors import MissingSecretError
from snmigrate.core.logs import register_secret

SERVICE = "snmigrate"


class SecretStore:
    def __init__(self, service: str = SERVICE) -> None:
        self._service = service

    def set(self, ref: str, secret: str) -> None:
        keyring.set_password(self._service, ref, secret)

    def get(self, ref: str) -> str:
        value = keyring.get_password(self._service, ref)
        if value is None:
            raise MissingSecretError(f"No secret stored under reference '{ref}'")
        register_secret(value)
        return value

    def delete(self, ref: str) -> None:
        keyring.delete_password(self._service, ref)


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in {"set", "delete"}:
        print("usage: python -m snmigrate.core.secrets (set|delete) <ref>")
        return 2
    store = SecretStore()
    if argv[1] == "set":
        store.set(argv[2], getpass.getpass(f"Secret for '{argv[2]}': "))
        print(f"Stored secret '{argv[2]}' in the credential store.")
    else:
        store.delete(argv[2])
        print(f"Deleted secret '{argv[2]}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
