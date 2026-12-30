"""ITSM transfer with explicit conflict decisions. Never retry uncertain writes."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from graphlib import CycleError, TopologicalSorter

import httpx

from snmigrate.engine import attachments as att
from snmigrate.schema.compatibility import Issue as Issue
from snmigrate.schema.compatibility import compare, metadata
from snmigrate.ui.checks import hostname

TABLES = {
    "incident": "Incidents",
    "incident_task": "Incident tasks",
    "problem": "Problems",
    "problem_task": "Problem tasks",
    "change_request": "Change requests",
    "change_task": "Change tasks",
    "sc_request": "Requests",
    "sc_req_item": "Requested items",
    "sc_task": "Catalog tasks",
}
COMMON = (
    "sys_id number short_description description active state impact urgency priority "
    "sys_created_by sys_created_on sys_updated_by sys_updated_on sys_mod_count"
).split()
REFS = {
    "assigned_to": "sys_user",
    "assignment_group": "sys_user_group",
    "opened_by": "sys_user",
    "parent": "task",
    "cmdb_ci": "cmdb_ci",
    "business_service": "cmdb_ci_service",
    "location": "cmn_location",
}
SPECIAL = {
    "incident": {
        "caller_id": "sys_user",
        "problem_id": "problem",
        "rfc": "change_request",
        "parent_incident": "incident",
    },
    "incident_task": {"incident": "incident"},
    "problem_task": {"problem": "problem"},
    "change_request": {"requested_by": "sys_user"},
    "change_task": {"change_request": "change_request"},
    "sc_request": {"requested_for": "sys_user"},
    "sc_req_item": {"request": "sc_request", "cat_item": "sc_cat_item"},
    "sc_task": {"request_item": "sc_req_item"},
}


def refs(table: str) -> dict[str, str]:
    return REFS | SPECIAL.get(table, {})


def fields(table: str) -> list[str]:
    return [*COMMON, *refs(table)]


Account = tuple[str, str, str]
Progress = Callable[[str], None]
ID = re.compile("[a-f0-9]{32}")


def compare_existing(source: dict[str, str], target: dict[str, str]) -> str:
    unavailable = source.keys() ^ target.keys()
    if unavailable:
        return "Blocked: unequal field visibility: " + ", ".join(sorted(unavailable))
    changed = {k for k in source if source[k] != target[k]}
    if changed:
        return "Blocked: target differs: " + ", ".join(sorted(changed))
    return "Already present"


class Policy(StrEnum):
    REVIEW = "review"
    TARGET = "target"
    SOURCE = "source"
    LATEST = "latest"


@dataclass(frozen=True)
class Update:
    host: str
    policy: Policy
    before: tuple[tuple[str, str], ...]
    changes: tuple[tuple[str, str], ...]


def resolve(
    source: dict[str, str], target: dict[str, str], policy: Policy, host: str
) -> tuple[str, Update | None]:
    status = compare_existing(source, target)
    if not status.startswith("Blocked: target differs:") or policy == Policy.REVIEW:
        return status, None
    if policy == Policy.LATEST:
        try:
            times = [
                datetime.strptime(r["sys_updated_on"], "%Y-%m-%d %H:%M:%S")
                for r in (source, target)
            ]
        except (KeyError, ValueError):
            return "Blocked: invalid update timestamp", None
        if times[0] == times[1]:
            return "Blocked: equal timestamps; choose source or target", None
        if times[0] < times[1]:
            return "Kept target: newer", None
    elif policy == Policy.TARGET:
        return "Kept target: user decision", None
    elif policy != Policy.SOURCE:
        raise Issue("Unknown conflict policy.")
    differences = sorted(k for k in source if source[k] != target[k])
    if any(k.startswith("sys_") or k == "number" for k in differences):
        return "Blocked: identity or system field differs", None
    proposal = Update(
        host, policy, tuple(sorted(target.items())), tuple((k, source[k]) for k in differences)
    )
    return "Update proposed: " + ", ".join(differences), proposal


@dataclass(frozen=True)
class CallerLink:
    source_host: str
    source_id: str
    source_login: str
    target_host: str
    target_id: str
    target_login: str


@dataclass
class Record:
    table: str
    data: dict[str, str]
    status: str = ""
    actual: str = ""
    checksum: str = ""
    update: Update | None = field(default=None, repr=False)

    differences: dict[str, list[str]] = field(default_factory=dict, repr=False)

    caller: CallerLink | None = field(default=None, repr=False)
    caller_hint: str = ""

    def payload(self) -> dict[str, str]:
        if self.caller is None:
            return self.data
        return self.data | {"caller_id": self.caller.target_id}

    @property
    def uid(self) -> str:
        return self.data["sys_id"]


def run_state(rows: list[Record], success: bool) -> str:
    if not success:
        return "Stopped"
    if any(
        r.status.startswith(("Blocked", "Kept target", "Not attempted"))
        or " - excludes " in r.status
        for r in rows
    ):
        return "Partial"
    return "Completed"


@dataclass
class Job:
    source: Account = field(repr=False)
    target: Account = field(repr=False)
    progress: Progress
    stopped: Callable[[], bool]
    policy: Policy = Policy.REVIEW
    decisions: dict[str, Policy] = field(default_factory=dict)

    checkpoint: Callable[[Record], None] | None = None
    transport: httpx.BaseTransport | None = None
    since: str = ""
    extra: dict[str, list[str]] = field(default_factory=dict)

    caller_choices: dict[str, str] = field(default_factory=dict)
    show_callers: bool = False

    def caller_login(self, src: httpx.Client, uid: str) -> str:
        users = self.read(src, "sys_user", ["sys_id", "user_name"], "sys_id=" + uid)
        if len(users) != 1 or users[0]["sys_id"] != uid:
            return ""
        return users[0].get("user_name", "")

    def match_caller(
        self, src: httpx.Client, dst: httpx.Client, row: Record, login: str
    ) -> CallerLink:
        uid = row.data.get("caller_id", "")
        if row.table != "incident" or not ID.fullmatch(uid):
            raise Issue("No valid source caller.")
        if not re.fullmatch(r"[A-Za-z0-9_.@+-]{1,128}", login):
            raise Issue("Enter an exact target User ID.")
        if self.read(dst, "sys_user", ["sys_id"], "sys_id=" + uid):
            raise Issue("Original caller ID exists on target. Clear the mapping and preview again.")
        row.caller_hint = self.caller_login(src, uid)
        if not row.caller_hint:
            raise Issue("Source caller or User ID is not visible. Check source user access.")
        users = self.read(dst, "sys_user", ["sys_id", "user_name"], "user_name=" + login)
        if not users:
            raise Issue("No visible target user with this User ID. Check the target user record.")
        if len(users) != 1 or users[0].get("user_name") != login or users[0]["sys_id"] == uid:
            raise Issue("Target User ID must match one visible user exactly, including case.")
        return CallerLink(
            src.base_url.host, uid, row.caller_hint, dst.base_url.host, users[0]["sys_id"], login
        )

    links: dict[str, dict[str, str]] = field(default_factory=dict)

    def custom_schema(self, table, schema):
        if not re.fullmatch(r"(u_|x_)[a-z0-9_]+", table):
            raise Issue("Unsupported record table.")
        links = {}
        if "sys_id" not in schema or "sys_class_name" in schema or "sys_update_name" in schema:
            raise Issue(table + " requires a dedicated migration method.")
        for key, info in schema.items():
            kind = info.get("internal_type") or info.get("type")
            if key == "sys_id":
                continue
            if (
                not re.fullmatch("[a-z][a-z0-9_]*", key)
                or re.search(
                    "password|secret|credential|token|(?:^|_)script(?:_|$)|private_key", key
                )
                or kind
                not in (
                    "string",
                    "integer",
                    "decimal",
                    "float",
                    "boolean",
                    "glide_date",
                    "glide_date_time",
                    "date",
                    "email",
                    "phone_number",
                    "url",
                    "choice",
                    "reference",
                    "longint",
                    "sys_class_name",
                )
            ):
                raise Issue(f"{table}.{key} requires a dedicated field mapping ({kind}).")
            if info.get("reference") or kind == "reference":
                ref = info.get("reference")
                if not isinstance(ref, str) or not re.fullmatch("[a-z][a-z0-9_]*", ref):
                    raise Issue("Invalid reference definition for " + key)
                links[key] = ref
        self.links[table] = links
        return sorted(schema)

    def columns(self, table: str) -> list[str]:
        if table not in TABLES and table != att.ATT:
            if table not in self.extra or not re.fullmatch("(u_|x_)[a-z0-9_]+", table):
                raise Issue("Load the custom schema first.")
            return self.extra[table]
        return fields(table) + self.extra.get(table, [])

    def mark(self, row: Record) -> None:
        if self.checkpoint:
            self.checkpoint(row)

    def __post_init__(self) -> None:
        if hostname(self.source[0]) == hostname(self.target[0]):
            raise Issue("Choose distinct instances.")

    def check(self) -> None:
        if self.stopped():
            raise Issue("Stopped. Review any completed inserts.")

    def client(self, a: Account) -> httpx.Client:
        return httpx.Client(
            base_url="https://" + hostname(a[0]) + "/api/now/table/",
            auth=httpx.BasicAuth(a[1], a[2]),
            headers={"Accept": "application/json"},
            timeout=25,
            transport=self.transport,
        )

    def read(
        self, c: httpx.Client, table: str, columns: list[str], query: str = ""
    ) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        offset = 0
        size = 200
        seen = set()
        total = None
        while True:
            self.check()
            r = c.get(
                table,
                params={
                    "sysparm_limit": str(size),
                    "sysparm_offset": str(offset),
                    "sysparm_query": (query + "^" if query else "") + "ORDERBYsys_id",
                    "sysparm_fields": ",".join(columns),
                    "sysparm_display_value": "false",
                    "sysparm_exclude_reference_link": "true",
                },
            )
            if r.status_code != 200:
                raise Issue(f"{c.base_url.host} / {table} GET returned HTTP {r.status_code}")
            page = r.json()["result"]
            if not isinstance(page, list):
                raise Issue(f"{table}: invalid page")
            count = r.headers.get("X-Total-Count")
            if count is not None:
                if total is not None and total != int(count):
                    raise Issue(f"{table}: count changed. Reload.")
                total = int(count)
            for item in page:
                if not isinstance(item, dict) or not ID.fullmatch(str(item.get("sys_id", ""))):
                    raise Issue(f"{table}: missing or invalid sys_id")
                if item["sys_id"] in seen:
                    raise Issue(f"{table}: duplicate page. Reload.")
                seen.add(item["sys_id"])
                if not all(isinstance(v, str) for v in item.values()):
                    raise Issue(f"{table}: expected raw field values")
                rows.append({k: item[k] for k in columns if k in item})
            offset += size
            if total is not None and offset >= total:
                if len(rows) != total:
                    raise Issue(f"{table}: incomplete result. Check read access and reload.")
                break
            if total is None and "next" not in r.links and len(page) < size:
                break
            self.progress(f"Reading {table}  /  {len(rows)} rows")
        return rows

    def load(self, tables: list[str]) -> list[Record]:
        result: list[Record] = []
        with self.client(self.source) as src:
            for t in tables:
                if t == att.ATT:
                    continue
                if t not in TABLES:
                    if not re.fullmatch("(u_|x_)[a-z0-9_]+", t):
                        raise Issue("Unsupported table.")
                    if att.ATT in tables:
                        raise Issue("Compare attachments separately for task tables.")
                    self.extra[t] = self.custom_schema(t, metadata(src, t, "Source"))
                self.progress("Reading " + TABLES.get(t, t))
                query = ""
                if self.since:
                    try:
                        stamp = datetime.strptime(self.since, "%Y-%m-%d %H:%M:%S")
                    except ValueError as exc:
                        raise Issue("Invalid change date.") from exc
                    query = "sys_updated_on>=" + stamp.strftime("%Y-%m-%d %H:%M:%S")
                result.extend(Record(t, r) for r in self.read(src, t, self.columns(t), query))
            if att.ATT in tables:
                for table in [t for t in tables if t != att.ATT] or list(TABLES):
                    self.progress("Listing files for " + table)
                    parents = {
                        r.data["sys_id"]: r.data.get("number", "")
                        for r in result
                        if r.table == table
                    }
                    for d in att.files(src, table, self.check):
                        uid = d["table_sys_id"]
                        if uid not in parents:
                            visible = self.read(src, table, ["sys_id", "number"], "sys_id=" + uid)
                            parents[uid] = visible[0].get("number", "") if len(visible) == 1 else ""
                        d["number"] = parents[uid]
                        d["short_description"] = d["file_name"] + " (" + d["size_bytes"] + " bytes)"
                        result.append(Record(att.ATT, d))
        return result

    def file_status(
        self,
        src: httpx.Client,
        dst: httpx.Client,
        row: Record,
        pending: dict[str, Record],
        used: set[str] | None = None,
    ) -> tuple[str, set[str], bytes]:
        d = row.data
        t = d["table_name"]
        parent = d["table_sys_id"]
        if t not in TABLES or not ID.fullmatch(parent) or not d["number"]:
            return "Blocked: unreadable file parent", set(), b""
        expected = [{"sys_id": parent, "number": d["number"]}]
        found = self.read(dst, t, ["sys_id", "number"], "sys_id=" + parent)
        deps = set()
        if found != expected:
            if found or parent not in pending or pending[parent].table != t:
                return "Blocked: select matching parent record first", set(), b""
            deps.add(parent)
        status, content = att.check_file(src, dst, d, self.check, bool(found), used)
        return status, deps, content

    def transfer_file(self, src: httpx.Client, dst: httpx.Client, row: Record) -> None:
        row.status = "Blocked: upload cannot preserve attachment ID"
        raise Issue(row.status)

    def preflight(self, src: httpx.Client, dst: httpx.Client, rows: list[Record]) -> dict[str, str]:
        errors = {}
        for table in dict.fromkeys(r.table for r in rows):
            self.check()
            if table == att.ATT:
                continue
            self.progress("Checking fields: " + TABLES.get(table, table))
            source = metadata(src, table, "Source")
            target = metadata(dst, table, "Target")
            if table not in TABLES:
                if self.custom_schema(table, source) != self.columns(table):
                    raise Issue("Source fields changed. Reload records.")
                self.custom_schema(table, target)
            for row in rows:
                if row.table != table:
                    continue
                reasons = compare(
                    table,
                    source,
                    target,
                    self.columns(table),
                    self.links.get(table, refs(table)),
                    row.data,
                )
                for key in COMMON if table in TABLES else ["sys_id"]:
                    if key.startswith("sys_") and not row.data.get(key, "").strip():
                        reasons.append("missing metadata " + key)
                for key in self.extra.get(table, []) if table in TABLES else []:
                    if any(
                        defs.get(key, {}).get("type") not in ("string", "integer", "boolean")
                        or defs.get(key, {}).get("reference")
                        for defs in (source, target)
                    ):
                        reasons.append("unsupported custom field " + key)
                if reasons:
                    errors[row.uid] = "Blocked: " + ", ".join(reasons)
        return errors

    def inspect(
        self,
        dst: httpx.Client,
        row: Record,
        pending: dict[str, Record],
        known: set[tuple[str, str]],
    ) -> tuple[str, set[str]]:
        t, d = row.table, row.payload()
        status = "Ready"

        if t not in TABLES:
            found = self.read(dst, t, ["sys_id"], "sys_id=" + row.uid)
        else:
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", d["number"]):
                return "Blocked: unexpected number", set()
            found = self.read(
                dst, "task", ["sys_id", "number"], "sys_id=" + row.uid + "^ORnumber=" + d["number"]
            )
        if found:
            if len(found) != 1:
                return "Blocked: multiple target matches for ID or number", set()
            match = found[0]
            if match["sys_id"] != row.uid:
                return "Blocked: number conflict with another sys_id", set()
            if t in TABLES and match.get("number") != d["number"]:
                return "Blocked: sys_id conflict with another or unreadable number", set()
            records = self.read(dst, t, self.columns(t), "sys_id=" + row.uid)
            if len(records) != 1:
                return "Blocked: matching task unavailable in " + t, set()
            row.differences = {
                k: [records[0].get(k, "[unavailable]"), d.get(k, "[unavailable]")]
                for k in sorted(d.keys() | records[0].keys())
                if d.get(k) != records[0].get(k)
            }
            policy = Policy(self.decisions.get(row.uid, self.policy))
            status, row.update = resolve(d, records[0], policy, dst.base_url.host)
            if row.update is None:
                return status, set()
        deps = set()
        for key, table in self.links.get(t, refs(t)).items():
            value = d.get(key, "")
            if not value:
                continue
            if not ID.fullmatch(value):
                return "Blocked: invalid " + key, set()
            if value in pending and (
                table == pending[value].table
                or (table == "task" and pending[value].table in TABLES)
            ):
                deps.add(value)
            elif (table, value) not in known:
                if self.read(dst, table, ["sys_id"], "sys_id=" + value) != [{"sys_id": value}]:
                    return "Blocked: unresolved " + key + " " + value, set()
                known.add((table, value))
        return status, deps

    def preview(self, rows: list[Record]) -> list[Record]:
        for r in rows:
            r.caller = None
            r.caller_hint = ""
            r.update = None
            r.differences.clear()
            r.status = ""
        pending = {r.uid: r for r in rows}
        if len(pending) != len(rows):
            raise Issue("Duplicate source IDs. Check selection.")
        graph: dict[str, set[str]] = {}
        known: set[tuple[str, str]] = set()
        numbers = set()
        file_names = set()
        used: set[str] = set()
        with self.client(self.source) as src, self.client(self.target) as dst:
            errors = self.preflight(src, dst, rows)
            for i, row in enumerate(rows, 1):
                self.progress(f"Checking target  /  {i} of {len(rows)}")
                if row.table == att.ATT:
                    d = row.data
                    key = (d["table_name"], d["table_sys_id"], d["file_name"].casefold())
                    row.status, graph[row.uid], content = self.file_status(
                        src, dst, row, pending, used
                    )
                    if row.status == "Ready" and key in file_names:
                        row.status = "Blocked: repeated file name on same parent"
                    file_names.add(key)
                    row.checksum = att.digest(content)
                    continue
                number = row.data.get("number", "").lower() if row.table in TABLES else ""
                if number and number in numbers:
                    raise Issue("Duplicate source numbers. Narrow your selection.")
                numbers.add(number)
                if row.uid in errors:
                    row.status = errors[row.uid]
                    graph[row.uid] = set()
                    continue
                choice = self.caller_choices.get(row.uid, "").strip()
                if choice:
                    try:
                        row.caller = self.match_caller(src, dst, row, choice)
                    except Issue as exc:
                        if self.stopped():
                            raise
                        row.status = f"Blocked: unresolved caller_id. {exc}"
                        graph[row.uid] = set()
                        continue
                row.status, graph[row.uid] = self.inspect(dst, row, pending, known)
                if self.show_callers and row.status.startswith("Blocked: unresolved caller_id"):
                    try:
                        row.caller_hint = self.caller_login(src, row.data["caller_id"])
                    except Issue:
                        if self.stopped():
                            raise
                    if not row.caller_hint:
                        row.status += ". Check source user visibility."
        order = TopologicalSorter(graph)
        try:
            order.prepare()
        except CycleError:
            pass
        ready = []
        while order.is_active():
            batch = order.get_ready()
            for uid in batch:
                record = pending[uid]
                if record.status == "Ready" or record.status.startswith("Update proposed:"):
                    if any(pending[x].status.startswith("Blocked") for x in graph[uid]):
                        record.status = "Blocked: dependency unavailable"
                    else:
                        ready.append(record)
                del graph[uid]
            order.done(*batch)
        for uid in graph:
            pending[uid].status = "Blocked: circular dependency"
        for r in ready:
            if r.table == att.ATT:
                continue
            excluded = sorted(set(self.columns(r.table)) - r.data.keys())
            if excluded:
                r.status += " - excludes " + ", ".join(excluded)
        return ready

    def apply_update(self, dst: httpx.Client, row: Record, proposal: Update) -> None:
        self.check()
        row.status = "Unconfirmed update - inspect target before retry"
        self.mark(row)
        result = dst.patch(
            row.table + "/" + row.uid,
            json=dict(proposal.changes),
            params={"sysparm_fields": "sys_id"},
        )
        if result.status_code != 200 or result.json()["result"]["sys_id"] != row.uid:
            raise Issue(f"PATCH {row.table} HTTP {result.status_code}. Inspect target.")
        row.actual = row.uid
        row.status = "Updated, unverified"
        self.mark(row)
        after = self.read(dst, row.table, self.columns(row.table), "sys_id=" + row.uid)
        expected = dict(proposal.before) | dict(proposal.changes)
        if len(after) != 1:
            raise Issue("Cannot verify updated record. Inspect target.")
        diff = sorted(
            k for k in expected.keys() | after[0].keys() if expected.get(k) != after[0].get(k)
        )
        if diff:
            row.status = "Updated, mismatch: " + ", ".join(diff)
            raise Issue("Updated fields differ from approved values. Inspect target.")
        excluded = sorted(set(self.columns(row.table)) - row.data.keys())
        row.status = "Update verified" + (" - excludes " + ", ".join(excluded) if excluded else "")

    def migrate(
        self, rows: list[Record], *, approved_updates: frozenset[Update] = frozenset()
    ) -> None:
        for row in rows:
            if row.update is not None and (
                row.update not in approved_updates or not row.status.startswith("Update proposed:")
            ):
                raise Issue("Explicit approval required for each proposed update.")
        with self.client(self.source) as src, self.client(self.target) as dst:
            errors = self.preflight(src, dst, rows)
            if errors:
                for row in rows:
                    row.status = errors.get(row.uid, "Not attempted")
                raise Issue("Compatibility changed. No writes. Preview again.")
            for row in rows:
                if row.update is not None:
                    continue
                if not (row.status == "Ready" or row.status.startswith("Ready - excludes ")):
                    raise Issue("Preview again before migrating.")
                row.status = "Ready"
            for i, row in enumerate(rows, 1):
                self.progress(f"Transferring  /  {i} of {len(rows)}")
                t = row.table
                row.status = "Stopped before write"
                if t == att.ATT:
                    self.transfer_file(src, dst, row)
                    continue
                if self.read(src, t, self.columns(t), "sys_id=" + row.uid) != [row.data]:
                    raise Issue("Source changed. Reload records.")
                fresh = Record(t, row.data)
                if row.caller:
                    fresh.caller = self.match_caller(src, dst, fresh, row.caller.target_login)
                    if fresh.caller != row.caller:
                        raise Issue("Caller changed after review. Preview again.")
                status, _ = self.inspect(dst, fresh, {}, set())
                if row.update is not None:
                    if fresh.update != row.update or not status.startswith("Update proposed:"):
                        raise Issue("Target, policy or references changed. Preview again.")
                    self.apply_update(dst, row, row.update)
                    self.mark(row)
                    continue
                if status != "Ready":
                    row.status = status
                    raise Issue("Target changed. Preview again.")
                self.check()
                row.status = "Unconfirmed insert - check target before retry"
                self.mark(row)
                response = dst.post(t, json=row.payload(), params={"sysparm_fields": "sys_id"})
                if response.status_code != 201:
                    raise Issue(
                        f"POST {t} HTTP {response.status_code}. Inspect target before retry."
                    )
                actual = response.json()["result"]["sys_id"]
                if not isinstance(actual, str) or not ID.fullmatch(actual):
                    raise Issue("Invalid insert response. Inspect target.")
                row.actual = actual
                row.status = "Created, unverified: " + actual
                self.mark(row)
                if actual != row.uid:
                    raise Issue("Target assigned a different sys_id. Review the created record.")
                result = self.read(dst, t, self.columns(t), "sys_id=" + actual)
                if len(result) != 1:
                    raise Issue("Cannot verify the created record.")
                diff = [k for k, v in row.payload().items() if result[0].get(k) != v]
                if diff:
                    row.status = "Created, mismatch: " + ", ".join(diff)
                    raise Issue("Target changed mapped fields. Review before continuing.")
                excluded = sorted(set(self.columns(t)) - row.data.keys())
                row.status = "Verified" + (" - excludes " + ", ".join(excluded) if excluded else "")
                self.mark(row)

            if self.checkpoint:
                for i, row in enumerate(rows, 1):
                    self.progress(f"Final comparison / {i} of {len(rows)}")
                    current = self.read(
                        dst, row.table, self.columns(row.table), "sys_id=" + row.uid
                    )
                    if current != [row.payload()]:
                        row.status = "Final mismatch: inspect later changes"
                        self.mark(row)
                        raise Issue("Target changed after verification.")
