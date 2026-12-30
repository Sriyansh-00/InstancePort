import json

import httpx
import pytest

from snmigrate.engine.transfer import Issue, Job
from snmigrate.ui.studio import catalog_request, display_record


def test_student_migration():
    student = dict(sys_id="a" * 32, u_name="Student", u_course="b" * 32)
    schema = {k: dict(type="string", mandatory=False, read_only=False) for k in student}
    schema["u_course"].update(type="reference", reference="u_course")
    target = []
    courses = []

    def serve(req):
        name = req.url.path.split("/")[-1]
        if "/meta/" in req.url.path:
            result = dict(columns=schema)
        elif name == "u_course":
            result = courses
        else:
            assert name == "x_ums_student"
            if req.method == "POST":
                assert req.url.host.startswith("target.")
                target.append(json.loads(req.content))
                return httpx.Response(201, json=dict(result=target[0]))
            result = [student] if req.url.host.startswith("source.") else target
        return httpx.Response(200, json=dict(result=result))

    job = Job(
        ("source", "u", "p"),
        ("target", "u", "q"),
        print,
        lambda: False,
        transport=httpx.MockTransport(serve),
    )
    rows = job.load(["x_ums_student"])
    assert display_record(rows[0])[2] == "Student"
    assert not job.preview(rows)
    assert "unresolved u_course" in rows[0].status
    courses.append(dict(sys_id=student["u_course"]))
    assert job.preview(rows)
    schema["u_new"] = schema["u_name"]
    with pytest.raises(Issue, match="changed"):
        job.migrate(rows)
    assert not target
    del schema["u_new"]
    job.migrate(job.preview(rows))
    assert target == [student]
    assert rows[0].status == "Verified"
    assert not job.preview(rows)
    with pytest.raises(Issue):
        job.load(["sys_script"])


def test_catalog_and_archive():
    def serve(req):
        assert req.method == "GET" and req.url.params["sysparm_limit"] == "100"
        if req.url.path.endswith("sys_db_object"):
            assert "labelLIKEUMS Student" in req.url.params["sysparm_query"]
        return httpx.Response(
            200,
            json=dict(
                result=[dict(name="u_student", label="UMS Student", message="info", script="test")]
            ),
        )

    job = Job(
        ("source", "u", "p"),
        ("target", "u", "q"),
        print,
        lambda: False,
        transport=httpx.MockTransport(serve),
    )
    assert catalog_request(job, "sys_db_object", "UMS Student") == [
        dict(name="u_student", label="UMS Student")
    ]
    assert catalog_request(job, "syslog", "") == [dict(message="info")]
    assert catalog_request(job, "sys_script_include", "")[0]["script"] == "test"
    with pytest.raises(Issue):
        catalog_request(job, "syslog", "a^ORname=b")
