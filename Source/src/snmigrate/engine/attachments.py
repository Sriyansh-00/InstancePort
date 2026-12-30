"""Attachment API operations. Never follow a download URL supplied by a record."""

import hashlib
import re
from collections.abc import Callable

import httpx

from snmigrate.schema.compatibility import Issue

ATT = "sys_attachment"
MAX_BYTES = 32 * 1024 * 1024
KEYS = "sys_id table_name table_sys_id file_name size_bytes content_type sys_updated_on".split()
GUID = re.compile("[0-9a-f]{32}")


def endpoint(c: httpx.Client, suffix: str = "") -> httpx.URL:
    return c.base_url.copy_with(path="/api/now/attachment" + suffix)


def files(
    c: httpx.Client, table: str, check: Callable[[], None], parent: str = ""
) -> list[dict[str, str]]:
    query = "table_name=" + table
    if parent:
        if not GUID.fullmatch(parent):
            raise Issue("Invalid attachment parent.")
        query += "^table_sys_id=" + parent
    rows = []
    seen = set()
    offset = 0
    while True:
        check()
        r = c.get(
            endpoint(c),
            params={
                "sysparm_query": query + "^ORDERBYsys_id",
                "sysparm_limit": "100",
                "sysparm_offset": str(offset),
            },
        )
        if r.status_code != 200:
            raise Issue(f"Attachment list HTTP {r.status_code}")
        page = r.json()["result"]
        if not isinstance(page, list):
            raise Issue("Invalid attachment list.")
        for item in page:
            d = {k: str(item.get(k) or "") for k in KEYS}
            if (
                not GUID.fullmatch(d["sys_id"])
                or d["sys_id"] in seen
                or not GUID.fullmatch(d["table_sys_id"])
                or d["table_name"] != table
                or (parent and d["table_sys_id"] != parent)
                or not d["file_name"]
                or not d["size_bytes"].isdigit()
            ):
                raise Issue("Incomplete or inconsistent attachment metadata.")
            seen.add(d["sys_id"])
            rows.append(d)
        total = r.headers.get("X-Total-Count")
        offset += 100
        if total and offset >= int(total):
            if len(rows) != int(total):
                raise Issue("Incomplete attachment list. Check permissions.")
            return rows
        if not total and len(page) < 100 and "next" not in r.links:
            return rows


def download(c: httpx.Client, d: dict[str, str], check: Callable[[], None]) -> bytes:
    size = int(d["size_bytes"])
    if size > MAX_BYTES or not GUID.fullmatch(d["sys_id"]):
        raise Issue("Invalid attachment ID or file over 32 MiB.")
    data = bytearray()
    with c.stream("GET", endpoint(c, "/" + d["sys_id"] + "/file"), headers={"Accept": "*/*"}) as r:
        if r.status_code != 200:
            raise Issue(f"Attachment download HTTP {r.status_code}")
        for chunk in r.iter_bytes(65536):
            check()
            data.extend(chunk)
            if len(data) > size:
                raise Issue("Attachment larger than expected.")
    if len(data) != size:
        raise Issue("Incomplete attachment download.")
    return bytes(data)


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def check_file(
    src: httpx.Client,
    dst: httpx.Client,
    d: dict[str, str],
    check: Callable[[], None],
    parent_exists: bool = True,
    used: set[str] | None = None,
) -> tuple[str, bytes]:
    if int(d["size_bytes"]) > MAX_BYTES:
        return "Blocked: file over 32 MiB", b""
    if any(ord(ch) < 32 or ch in "/\\" for ch in d["file_name"]):
        return "Blocked: unsafe file name", b""
    matches = []
    if parent_exists:
        matches = [
            x
            for x in files(dst, d["table_name"], check, d["table_sys_id"])
            if x["file_name"].casefold() == d["file_name"].casefold()
        ]
    content = download(src, d, check)
    if matches:
        content_only = False
        for candidate in matches:
            if used is not None and candidate["sys_id"] in used:
                continue
            if candidate["size_bytes"] == d["size_bytes"] and digest(
                download(dst, candidate, check)
            ) == digest(content):
                if candidate["file_name"] != d["file_name"]:
                    continue
                if candidate["sys_id"] != d["sys_id"]:
                    content_only = True
                    continue
                if used is not None:
                    used.add(candidate["sys_id"])
                return "Already present", content
        if content_only:
            return "Blocked: content matches but attachment ID differs", content
        return "Blocked: no unused matching file under same name", content
    return "Blocked: upload cannot preserve attachment ID", content
