"""Crash-safe per-request journal. All migration payloads use current-user Windows DPAPI."""

import ctypes as c
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from snmigrate.engine.transfer import Issue, Record


class Blob(c.Structure):
    _fields_ = [("size", c.c_uint32), ("data", c.c_void_p)]


def protect(data: bytes, decrypt: bool = False) -> bytes:
    buffer = c.create_string_buffer(data)
    source = Blob(len(data), c.addressof(buffer))
    target = Blob()
    api = c.windll.crypt32
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not fn(c.byref(source), None, None, None, None, 1, c.byref(target)):
        raise Issue("Windows data protection failed. Use the original Windows profile.")
    try:
        return c.string_at(target.data, target.size)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(target.data))


def pack(obj: Any) -> bytes:
    return protect(json.dumps(obj, separators=(",", ":")).encode())


def unpack(data: bytes) -> Any:
    return json.loads(protect(data, True))


class Ledger:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(self.connect()) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, stamp TEXT, state TEXT, info BLOB);
            CREATE TABLE IF NOT EXISTS items (
                job TEXT, pos INTEGER, uid TEXT, payload BLOB, result BLOB,
                PRIMARY KEY(job,uid));
            CREATE TABLE IF NOT EXISTS preferences (name TEXT PRIMARY KEY, data BLOB);
            """)

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def save(self, name: str, data: Any) -> None:
        with closing(self.connect()) as db, db:
            db.execute("REPLACE INTO preferences VALUES (?,?)", (name, pack(data)))

    def get(self, name: str, default: Any = None) -> Any:
        with closing(self.connect()) as db:
            row = db.execute("SELECT data FROM preferences WHERE name=?", (name,)).fetchone()
            return unpack(row[0]) if row else default

    def begin(self, info: dict[str, Any], rows: list[Record], plan: list[Record]) -> str:
        key = uuid4().hex
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        order = {r.uid: i for i, r in enumerate(plan)}
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO runs VALUES (?,?,?,?)", (key, stamp, "Interrupted", pack(info)))
            for i, r in enumerate(rows):
                data = dict(
                    table=r.table,
                    data=r.data,
                    mapped_caller=r.caller.target_id if r.caller else "",
                    checksum=r.checksum,
                    before=dict(r.update.before) if r.update else None,
                    changes=dict(r.update.changes) if r.update else {},
                    planned=r.uid in order,
                )
                result = [r.actual, "Not attempted" if r.uid in order else r.status]
                db.execute(
                    "INSERT INTO items VALUES (?,?,?,?,?)",
                    (key, order.get(r.uid, len(plan) + i), r.uid, pack(data), pack(result)),
                )
        return key

    def mark(self, key: str, r: Record) -> None:
        with closing(self.connect()) as db, db:
            cur = db.execute(
                "UPDATE items SET result=? WHERE job=? AND uid=?",
                (pack([r.actual, r.status]), key, r.uid),
            )
            if cur.rowcount != 1:
                raise Issue("Missing checkpoint. Stop and inspect history.")

    def finish(self, key: str, state: str, rows: list[Record] | None = None) -> None:
        with closing(self.connect()) as db, db:
            for r in rows or []:
                db.execute(
                    "UPDATE items SET result=? WHERE job=? AND uid=?",
                    (pack([r.actual, r.status]), key, r.uid),
                )
            db.execute("UPDATE runs SET state=? WHERE id=?", (state, key))

    def entries(self, key: str) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            return [
                dict(unpack(p), actual=a, status=s)
                for p, q in db.execute(
                    "SELECT payload,result FROM items WHERE job=? ORDER BY pos", (key,)
                )
                for a, s in [unpack(q)]
            ]

    def history(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            results = []
            for key, stamp, state, info in db.execute(
                "SELECT id,stamp,state,info FROM runs ORDER BY rowid DESC"
            ):
                data = unpack(info)
                if data.get("demo"):
                    continue  # Exclude historical synthetic runs.
                items = self.entries(key)
                rows = [[x["table"], x["data"]["sys_id"], x["actual"], x["status"]] for x in items]
                results.append(dict(id=key, time=stamp, state=state, rows=rows, **data))
            return results

    def purge(self, key: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM items WHERE job=?", (key,))
            db.execute("DELETE FROM runs WHERE id=?", (key,))
