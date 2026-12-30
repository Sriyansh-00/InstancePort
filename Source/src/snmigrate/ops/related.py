"""Compare related records without writing private journal text into the report."""

from snmigrate.engine.transfer import ID, TABLES, Issue, Job, Record, refs

IDENTITY = [
    "sys_id",
    "sys_created_by",
    "sys_created_on",
    "sys_updated_by",
    "sys_updated_on",
    "sys_mod_count",
]
RELATED = {
    "sys_journal_field": ("element_id", ["name", "element", "value"]),
    "sysapproval_approver": ("sysapproval", ["state", "approver"]),
}
FOUNDATION = {
    "sys_user": ["user_name", "active"],
    "sys_user_group": ["name", "active"],
    "cmn_location": ["name"],
    "cmdb_ci": ["name", "sys_class_name"],
    "sc_cat_item": ["name", "active"],
}


def compare_rows(
    table: str,
    parent: str,
    columns: list[str],
    left: list[dict[str, str]],
    right: list[dict[str, str]],
) -> list[list[str]]:
    a = {d["sys_id"]: d for d in left}
    b = {d["sys_id"]: d for d in right}
    if not a and not b:
        return [[table, parent, "", "No visible records on either side"]]
    output = []
    for key in sorted(a.keys() | b.keys()):
        if key not in a:
            note = "Target only or hidden at source"
        elif key not in b:
            note = "Missing or inaccessible on target"
        else:
            delta = [
                k
                for k in columns
                if k not in a[key]
                or k not in b[key]
                or a[key][k] != b[key][k]
                or (k in IDENTITY and not a[key][k])
            ]
            note = (
                "Different or unavailable: " + ", ".join(delta) if delta else "Mapped fields match"
            )
        output.append([table, key if key in a else "", key if key in b else "", note])
    return output


def related(job: Job, rows: list[Record]) -> list[list[str]]:
    results = []
    queries: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        if row.table not in TABLES:
            continue
        for table, (field, cols) in RELATED.items():
            queries[(table, field + "=" + row.uid)] = IDENTITY + [field] + cols
        for k, t in refs(row.table).items():
            uid = row.data.get(k, "")
            if t in FOUNDATION and ID.fullmatch(uid):
                queries[(t, "sys_id=" + uid)] = IDENTITY + FOUNDATION[t]
                if t == "sys_user":
                    queries[("sys_user_grmember", "user=" + uid)] = IDENTITY + ["user", "group"]
    if not queries:
        raise Issue("Select at least one business record.")
    with job.client(job.source) as src, job.client(job.target) as dst:
        for i, ((table, query), keys) in enumerate(queries.items(), 1):
            job.check()
            job.progress(f"Related records / {i} of {len(queries)}")
            parent = query.split("=")[1]
            try:
                left = job.read(src, table, keys, query)
                right = job.read(dst, table, keys, query)
                if any(d.get(query.split("=")[0]) != parent for d in left + right):
                    raise Issue("Unexpected visible relationship")
                results.extend(compare_rows(table, parent, keys, left, right))
            except Issue as exc:
                job.check()
                results.append([table, parent, "", "Check incomplete: " + str(exc)])
    return results


def html_report(rows: list[list[str]], title: str) -> str:
    from collections import Counter
    from html import escape

    counts = Counter(r[3].split(":")[0] for r in rows)
    cards = "".join(f"<li>{escape(k)} <b>{v}</b></li>" for k, v in counts.items())
    data = "".join(
        "<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in r) + "</tr>" for r in rows
    )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
    <title>InstancePort report</title><style>
    body{{font:15px Segoe UI,sans-serif;margin:4%;color:#162d46}}
    table{{width:100%;border-collapse:collapse}}th,td{{padding:10px;text-align:left}}
    tr:nth-child(even){{background:#eef4fa}}th{{background:#202244;color:white}}
    li{{display:inline-block;padding:8px;background:#e2f6f1;margin:3px}}
    td{{word-break:break-word}}ul{{padding:0}}</style><b>InstancePort</b>
    <h1>{escape(title)}</h1><p>{len(rows)} results. Comparisons cover visible mapped fields only.
    Check permissions and exclusions before using these results.</p><ul>{cards}</ul>
    <table><thead><tr><th>Table</th><th>Source or parent ID</th><th>Target ID</th>
    <th>Outcome</th></tr></thead><tbody>{data}</tbody></table></html>"""
