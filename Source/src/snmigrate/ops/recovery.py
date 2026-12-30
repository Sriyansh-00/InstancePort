"""Read-only reconciliation and conservative recovery for a recorded run."""

from typing import Any

from snmigrate.engine.attachments import ATT
from snmigrate.engine.transfer import Issue, Job, Record


def audit(job: Job, entries: list[dict[str, Any]], undo: bool = False) -> list[list[str]]:
    result = []
    with job.client(job.target) as dst, job.client(job.source) as src:
        for i, x in enumerate(entries, 1):
            job.progress(f"Checking saved records / {i} of {len(entries)}")
            t, d = x["table"], x["data"]
            if x.get("mapped_caller"):
                d = d | {"caller_id": x["mapped_caller"]}
            uid = d["sys_id"]
            if t == ATT:
                state, _, content = job.file_status(src, dst, Record(t, d), {})
                from snmigrate.engine.attachments import digest

                if state == "Already present" and digest(content) != x["checksum"]:
                    state = "Blocked: file changed since preview"
            else:
                current = job.read(dst, t, job.columns(t), "sys_id=" + uid)
                if not current:
                    state = "Missing or inaccessible"
                elif current != [d]:
                    keys = sorted(
                        k for k in current[0].keys() | d.keys() if d.get(k) != current[0].get(k)
                    )
                    state = "Different: " + ", ".join(keys)
                else:
                    state = (
                        "Matches mapped record"
                        if x.get("mapped_caller")
                        else "Matches saved source"
                    )
                if undo:
                    if not eligible(x):
                        state = "No verified write to undo"
                    elif current != [d]:
                        state = "Blocked: later change or unavailable"
                    elif x["before"]:
                        state = "Restore " + ", ".join(x["changes"])
                    else:
                        state = "Remove verified insert"
            result.append([t, uid, x["actual"], state])
    return result


def eligible(x: dict[str, Any]) -> bool:
    return bool(
        x["planned"]
        and x["actual"] == x["data"]["sys_id"]
        and x["status"].startswith(("Verified", "Update verified"))
    )


def resumable(job: Job, entries: list[dict[str, Any]]) -> list[Record]:
    # A timeout with no visible target is not evidence that a write failed.
    pending = []
    with job.client(job.source) as src:
        for x in entries:
            if not x["planned"] or x["status"] not in ("Not attempted", "Stopped before write"):
                continue
            t, d = x["table"], x["data"]
            if job.read(src, t, job.columns(t), "sys_id=" + d["sys_id"]) != [d]:
                raise Issue("Source changed. Reload and review the selection.")
            pending.append(Record(t, d))
    if not pending:
        raise Issue("No unsent rows. Reconcile uncertain writes separately.")
    return pending
