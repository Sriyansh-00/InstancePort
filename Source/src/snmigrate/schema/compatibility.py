"""Compare effective, account-visible ServiceNow field definitions."""

from typing import Any

import httpx

Columns = dict[str, dict[str, Any]]


class Issue(Exception):
    pass


def metadata(client: httpx.Client, table: str, side: str) -> Columns:
    url = client.base_url.copy_with(path="/api/now/ui/meta/" + table)
    r = client.get(url)
    if r.status_code != 200:
        raise Issue(f"{side} {table} schema unavailable (HTTP {r.status_code}).")
    try:
        cols = r.json()["result"]["columns"]
        if (
            not isinstance(cols, dict)
            or not cols
            or not all(
                isinstance(d, dict) and isinstance(d.get("mandatory"), bool) for d in cols.values()
            )
        ):
            raise ValueError
        return dict(cols)
    except (KeyError, ValueError, TypeError) as exc:
        raise Issue(f"{side} {table} schema incomplete.") from exc


def compare(
    table: str,
    src: Columns,
    dst: Columns,
    keys: list[str],
    refs: dict[str, str],
    data: dict[str, str],
) -> list[str]:
    problems = []
    optional = {"rfc", "problem_id"} if table == "incident" else set()
    for key in keys:
        if key in optional and key not in src and key not in dst and key not in data:
            continue
        if key not in src or key not in data:
            problems.append("source unavailable " + key)
        if key not in dst:
            problems.append("target unavailable " + key)
        if key not in src or key not in dst or key not in data:
            continue
        a, b = src[key], dst[key]
        if (
            not a.get("type")
            or a["type"] != b.get("type")
            or a.get("internal_type") != b.get("internal_type")
        ):
            problems.append("type mismatch " + key)
        if a.get("reference") != b.get("reference") or (
            key in refs and b.get("reference") != refs[key]
        ):
            problems.append("reference mismatch " + key)
        if b.get("read_only") is not False:
            problems.append("target read-only or unknown " + key)
        limit = b.get("max_length")
        if (
            b.get("type") == "string"
            and isinstance(limit, int)
            and limit > 0
            and len(data[key]) > limit
        ):
            problems.append("target too short " + key)
    for key, definition in dst.items():
        if definition["mandatory"] and not data.get(key, "").strip():
            problems.append("target requires " + key)
    for key in data.keys() - set(keys):
        problems.append("unmapped " + key)
    return problems
