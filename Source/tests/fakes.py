"""A tiny in-memory fake of the ServiceNow Table API, mounted on respx."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from typing import Any

import httpx
import respx


class FakeInstance:
    def __init__(
        self,
        host: str,
        *,
        preserve_ids: bool = True,
        preserve_meta: bool = True,
        actor: str = "api.user",
        stamp: str = "2026-12-15 10:00:00",
    ) -> None:
        self.host = host
        self.actor = actor
        self.stamp = stamp
        self.preserve_ids = preserve_ids
        self.preserve_meta = preserve_meta
        self.tables: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        self._incident_counter = 10

    def install(self, router: respx.MockRouter) -> None:
        router.route(host=self.host, method="POST").mock(side_effect=self._post)
        router.route(host=self.host, method="GET").mock(side_effect=self._get)

        router.route(host=self.host, method="DELETE").mock(side_effect=self._delete)

    def _delete(self, request: httpx.Request) -> httpx.Response:
        table, key = self._parts(request)
        del self.tables[table][key]
        return httpx.Response(204)

    @staticmethod
    def _parts(request: httpx.Request) -> list[str]:
        return request.url.path.removeprefix("/api/now/table/").split("/")

    def _post(self, request: httpx.Request) -> httpx.Response:
        table = self._parts(request)[0]
        body: dict[str, Any] = json.loads(request.content)
        row = dict(body)
        row["sys_id"] = (
            body["sys_id"] if (self.preserve_ids and "sys_id" in body) else uuid.uuid4().hex
        )
        if not self.preserve_meta or "sys_created_on" not in body:
            row.update(
                sys_created_on=self.stamp,
                sys_created_by=self.actor,
                sys_updated_on=self.stamp,
                sys_updated_by=self.actor,
                sys_mod_count="0",
            )
        if table == "incident" and not row.get("number"):
            self._incident_counter += 1
            row["number"] = f"INC{self._incident_counter:07d}"
        self.tables[table][row["sys_id"]] = row
        return httpx.Response(201, json={"result": row})

    def _get(self, request: httpx.Request) -> httpx.Response:
        parts = self._parts(request)
        if parts[0] == "sys_properties":
            props = [
                {"name": "glide.buildname", "value": "Australia"},
                {"name": "glide.war", "value": "fake"},
            ]
            return httpx.Response(200, json={"result": props})
        row = self.tables[parts[0]].get(parts[1]) if len(parts) > 1 else None
        if row is None:
            return httpx.Response(404, json={"error": {"message": "No Record found"}})
        return httpx.Response(200, json={"result": row})
