"""Local Table API simulator. No outbound connections."""

import json
import re
from typing import Any

import httpx

from snmigrate.engine.transfer import TABLES, fields, refs
from snmigrate.store.ledger import Ledger

DEMO = [("origin.service-now.com", "demo", ""), ("sandbox.service-now.com", "demo", "")]


def fixture() -> dict[str, list[dict[str, str]]]:
    src = {t: [] for t in TABLES}
    labels = [
        "Printer queue stuck",
        "VPN timeout",
        "New laptop setup",
        "Email delivery delay",
        "Badge reader unavailable",
        "Conference room audio",
        "Integration alert",
        "Remote access",
    ]
    for i, t in enumerate(TABLES):
        for j, title in enumerate(labels if t == "incident" else [TABLES[t] + " pilot"]):
            data = dict.fromkeys(fields(t), "")
            data.update(
                sys_id=f"{100 * i + j + 1:032x}",
                number=f"{'INC' if not i else 'TSK'}{10001 + i * 100 + j}",
                short_description=title,
                active="true",
                priority=str(j % 4 + 1),
                sys_created_on="2026-01-01 09:00:00",
                sys_created_by="pilot",
                sys_updated_by="pilot",
                sys_updated_on=f"2026-01-{j + 2:02} 10:00:00",
                sys_mod_count="1",
                u_region="West",
            )
            src[t].append(data)
    src["incident"][5]["caller_id"] = "a" * 32
    src["incident"][6]["parent_incident"] = src["incident"][0]["sys_id"]
    src["incident_task"][0]["incident"] = src["incident"][0]["sys_id"]
    return src


class Simulator:
    def __init__(self, ledger: Ledger):
        self.ledger = ledger
        self.source = fixture()
        ini = {t: [] for t in TABLES}
        a, b, c = self.source["incident"][:3]
        ini["incident"] = [a.copy(), b | {"priority": "5"}, c | {"sys_mod_count": "9"}]
        self.target = ledger.get("simulator", ini)

    def handle(self, req: httpx.Request) -> httpx.Response:
        assert req.url.host in (DEMO[0][0], DEMO[1][0])
        source = req.url.host == DEMO[0][0]
        db = self.source if source else self.target
        parts = req.url.path.split("/")

        def response(data: Any, code: int = 200) -> httpx.Response:
            return httpx.Response(code, json={"result": data})

        if "meta" in parts:
            t = parts[-1]
            return response(
                {
                    "columns": {
                        k: dict(
                            type="reference" if k in refs(t) else "string",
                            mandatory=k in ("number", "sys_id"),
                            read_only=False,
                            reference=refs(t).get(k),
                        )
                        for k in fields(t) + ["u_region"]
                    }
                }
            )
        if "attachment" in parts:
            return response([])
        t = parts[4]
        if req.method != "GET":
            if source or t not in TABLES:
                return response({}, 403)
            if req.method == "POST":
                d = json.loads(req.content)
                if any(r["sys_id"] == d["sys_id"] for r in db[t]):
                    return response({}, 409)
                db[t].append(d)
            else:
                d = next(r for r in db[t] if r["sys_id"] == parts[-1])
                if req.method == "DELETE":
                    db[t].remove(d)
                elif req.method == "PATCH":
                    d.update(json.loads(req.content))
                else:
                    return response({}, 405)
            self.ledger.save("simulator", db)
            if req.method == "DELETE":
                return httpx.Response(204)
            return response({"sys_id": d["sys_id"]}, 201 if req.method == "POST" else 200)
        if t == "sys_journal_field":
            rows = [
                dict(
                    sys_id=f"{3000 + i:032x}",
                    element_id=f"{1:032x}",
                    name="incident",
                    element=k,
                    value="Synthetic demo text",
                    sys_created_on="2026-01-01 10:00:00",
                    sys_updated_on="2026-01-01 10:00:00",
                    sys_mod_count="0",
                    sys_created_by="pilot",
                    sys_updated_by="pilot",
                )
                for i, k in enumerate(["comments", "work_notes"])
            ]
            rows = [
                r
                for r in rows
                if "element_id=" + r["element_id"] in req.url.params.get("sysparm_query", "")
            ]
            return response(rows)
        rows = [r for table in TABLES for r in db.get(table, [])] if t == "task" else db.get(t, [])
        p = req.url.params
        q = p.get("sysparm_query", "")
        uid = re.search(r"sys_id=([a-f0-9]{32})", q)
        number = re.search(r"ORnumber=([A-Za-z0-9_-]+)", q)
        since = re.search(r"sys_updated_on>=([^\^]+)", q)
        if uid:
            rows = [
                r for r in rows if r["sys_id"] == uid[1] or (number and r["number"] == number[1])
            ]
        if t == "sys_user" and q.startswith("user_name="):
            login = q.split("^", 1)[0].removeprefix("user_name=")
            rows = [r for r in rows if r.get("user_name") == login]
        if since:
            rows = [r for r in rows if r["sys_updated_on"] >= since[1]]
        columns = p.get("sysparm_fields", "").split(",")
        offset = int(p.get("sysparm_offset", "0"))
        return response(
            [
                {k: r[k] for k in columns if k in r}
                for r in rows[offset : offset + int(p.get("sysparm_limit", "200"))]
            ]
        )
