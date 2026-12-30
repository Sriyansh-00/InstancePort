import httpx
import pytest

from snmigrate.engine.transfer import Job, Policy
from snmigrate.ops.recovery import audit, resumable
from snmigrate.store.ledger import Ledger
from tests.simulator import DEMO, Simulator


def new_job(db):
    sim = Simulator(db)
    job = Job(*DEMO, lambda _: None, lambda: False, Policy.SOURCE)
    job.transport = httpx.MockTransport(sim.handle)
    return job


def test_persistent_run(tmp_path):
    path = tmp_path / "store.sqlite"
    db = Ledger(path)
    job = new_job(db)
    job.extra = {"incident": ["u_region"]}
    rows = job.load(["incident", "incident_task"])
    assert rows[0].data["u_region"] == "West"
    plan = job.preview(rows)
    assert len(plan) == 6
    assert rows[1].differences == {"priority": ["5", "2"]}
    assert "Blocked" in rows[2].status
    assert "unresolved" in rows[5].status
    key = db.begin(dict(route="demo", demo=False, extra=job.extra), rows, plan)
    job.checkpoint = lambda r: db.mark(key, r)
    job.migrate(plan, approved_updates=frozenset(r.update for r in plan if r.update))
    db.finish(key, "Partial", rows)
    assert b"Printer queue" not in path.read_bytes()
    db = Ledger(path)
    assert db.history()[0]["state"] == "Partial"
    job = new_job(db)
    job.extra = {"incident": ["u_region"]}
    assert not job.preview(job.load(["incident", "incident_task"]))
    assert sum(r[-1] == "Matches saved source" for r in audit(job, db.entries(key))) == 7
    db.purge(key)
    assert not db.history()


def test_interruption(tmp_path):
    db = Ledger(tmp_path / "store.sqlite")
    job = new_job(db)
    rows = job.load(["incident"])[3:5]
    plan = job.preview(rows)
    key = db.begin({}, rows, plan)

    def interrupt(r):
        db.mark(key, r)
        if r.status.startswith("Unconfirmed"):
            raise RuntimeError("process exited")

    job.checkpoint = interrupt
    with pytest.raises(RuntimeError):
        job.migrate(plan)
    assert db.history()[0]["state"] == "Interrupted"
    assert [r.uid for r in resumable(job, db.entries(key))] == [rows[1].uid]
    assert audit(job, db.entries(key))[0][-1] == "Missing or inaccessible"


def test_delta_and_undo_guard(tmp_path):
    db = Ledger(tmp_path / "store.sqlite")
    job = new_job(db)
    job.since = "2026-01-09 00:00:00"
    rows = job.load(["incident"])
    assert len(rows) == 1
    key = db.begin({}, rows, job.preview(rows))
    job.migrate(rows)
    db.finish(key, "Completed", rows)
    target = db.get("simulator")
    target["incident"][-1]["sys_mod_count"] = "3"
    db.save("simulator", target)
    assert audit(new_job(db),db.entries(key),True)[0][-1].startswith("Blocked")
    assert db.get("simulator")==target
