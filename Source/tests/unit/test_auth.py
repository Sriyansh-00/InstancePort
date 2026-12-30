import base64

import pytest
import respx

from snmigrate.engine.transfer import Job
from snmigrate.ui.checks import hostname, probe


@pytest.mark.parametrize(
    "signal,expected",
    [("MFA token missing", "MFA"), ("Account locked", "lock"), ("Basic blocked", "restriction")],
)
def test_diagnostics(signal, expected):
    with respx.mock() as router:
        router.get().respond(401, json={"error": {"message": signal, "detail": "sensitive text"}})
        report = {}
        assert probe("dev1", "admin", "sample", report.__setitem__) == "Sign-in rejected"
        assert expected in report[0] and "sensitive" not in report[0] and len(router.calls) == 1


def test_later_401_is_not_a_password_rejection():
    with respx.mock() as router:
        router.get(path="/api/now/table/sys_user").respond(
            json={"result": [{"sys_id": "1", "user_name": "Admin"}]}
        )
        router.get().respond(401)
        report = {}
        assert probe("dev1", "admin", "test", report.__setitem__) == "Table access rejected"
        assert "verified earlier" in report[1] and len(router.calls) == 2


def test_saved_email_links(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from snmigrate.ui import studio

    profile = tmp_path / "test.json"
    monkeypatch.setattr(studio, "PROFILE", profile)
    session = studio.Session()
    params = {"accounts": [["dev1", "admin", "first"], ["dev2", "reader", "second"]], "save": True}
    worker = studio.Worker(session, "connect", params)

    def connect():
        return session.execute("connect", params, worker)

    with respx.mock() as router:
        src = router.get(host="dev1.service-now.com", path="/api/now/table/sys_user")
        src.respond(
            json={"result": [{"sys_id": "1", "user_name": "admin", "email": "me+dev@example.org"}]}
        )
        router.get(host="dev2.service-now.com", path="/api/now/table/sys_user").respond(
            json={"result": [{"sys_id": "2", "user_name": "reader", "email": "me+dev@example.org"}]}
        )
        router.get().respond(json={"result": [{"sys_id": "3"}]})
        assert connect()["ok"]
        assert all(x not in profile.read_text() for x in ("first", "second", "me+dev@"))
        assert (
            studio.saved_login("dev3.service-now.com", "me+dev@example.org") == "me+dev@example.org"
        )
        params["save"] = False
        for account in params["accounts"]:
            account[1] = "Me+Dev@example.org"
        assert connect()["ok"]
        assert [a[1] for a in session.accounts] == ["admin", "reader"]
        job = Job(*session.accounts, lambda x: None, lambda: False)
        for account in session.accounts:
            with job.client(account) as client:
                client.get("incident")
        for call in router.calls:
            req = call.request
            pair = "admin:first" if req.url.host.startswith("dev1.") else "reader:second"
            assert (
                req.headers["Authorization"] == "Basic " + base64.b64encode(pair.encode()).decode()
            )
        src.respond(
            json={"result": [{"sys_id": "1", "user_name": "admin", "email": "changed@example.org"}]}
        )
        assert not connect()["ok"] and not session.accounts
        src.respond(
            json={
                "result": [{"sys_id": "1", "user_name": "admin", "email": "me+dev@example.org"}] * 2
            }
        )
        assert connect()["checks"][0][0] == "Ambiguous account"
        src.respond(401)
        before = len(src.calls)
        assert not connect()["ok"] and len(src.calls) == before + 1


def test_retry_only_failed_target(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from snmigrate.ui import studio

    monkeypatch.setattr(studio, "PROFILE", tmp_path / "test.json")
    session = studio.Session()
    args = {"accounts": [["dev1", "admin", "source-secret"], ["dev2", "admin", "target-secret"]]}
    worker = studio.Worker(session, "connect", args)
    with respx.mock() as router:
        bad = router.get(host="dev2.service-now.com").respond(
            401, headers={"X-Transaction-ID": "00112233ffee8811"}, json={"detail": "private"}
        )
        router.get().respond(json={"result": [{"sys_id": "1", "user_name": "admin"}]})
        result = session.execute("connect", args, worker)
        assert not result["ok"] and not session.accounts and len(bad.calls) == 1
        assert "00112233ffee8811" in str(result) and "private" not in str(result)
        assert "secret" not in str(result)
        args.update(side=1, keep=True)
        args["accounts"][0][2] = ""
        args["accounts"][1] = ["dev3", "admin", "corrected-secret"]
        assert session.execute("connect", args, worker)["ok"]
        assert session.accounts == [
            ("dev1.service-now.com", "admin", "source-secret"),
            ("dev3.service-now.com", "admin", "corrected-secret"),
        ]
        assert [c.request.url.host for c in router.calls] == (
            ["dev1.service-now.com"] * 4 + ["dev2.service-now.com"] + ["dev3.service-now.com"] * 4
        )
        args["accounts"][0][0] = "dev4"
        result = session.execute("connect", args, worker)
        assert not result["ok"] and not session.accounts and result["checks"][0][0] == "Not tested"


def test_target_first_without_source(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from snmigrate.ui import studio

    monkeypatch.setattr(studio, "PROFILE", tmp_path / "test.json")
    session = studio.Session()
    args = {"side": 1, "accounts": [["", "", ""], ["dev2", "admin", "target"]]}
    worker = studio.Worker(session, "connect", args)
    with respx.mock() as router:
        router.get().respond(json={"result": [{"sys_id": "1", "user_name": "admin"}]})
        result = session.execute("connect", args, worker)
        assert not result["ok"] and result["checks"][1][0] == "Checks passed"
        assert not session.accounts and len(router.calls) == 4
        args.update(
            side=0, keep=True, accounts=[["dev1", "admin", "source"], ["dev2", "admin", ""]]
        )
        assert session.execute("connect", args, worker)["ok"]
        assert len(router.calls) == 8 and session.accounts[1][2] == "target"


def test_invalid_transaction_header():
    with respx.mock() as router:
        router.get().respond(401, headers={"X-Transaction-ID": "private-data"})
        report = {}
        probe("dev1", "admin", "value", report.__setitem__)
        assert "private-data" not in report[0] and "UTC" in report[0]


def test_missing_dot_is_local():
    with respx.mock() as router:
        with pytest.raises(ValueError, match="Missing dot after dev123"):
            probe("https://dev123service-now.com", "admin", "test", lambda *_: None)
        assert len(router.calls) == 0


def test_instance_input_formats():
    for name in (
        "dev123",
        "dev123.service-now.com",
        "https://DEV123.service-now.com/",
        "https://dev123.service-now.com/now/nav/ui?private=example#test",
    ):
        assert hostname(name) == "dev123.service-now.com"


@pytest.mark.parametrize(
    "url",
    [
        "https://dev123.service-now.com.evil.example/path",
        "https://dev123.service-now.com@another.service-now.com/ui",
        "https://dev123.service-now.com:8443/nav",
        "http://dev123.service-now.com/now",
        "https://dev123service-now.com/path",
    ],
)
def test_bad_instance_authority(url):
    with pytest.raises(ValueError):
        hostname(url)


def test_source_retry_keeps_verified_target(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from snmigrate.ui import studio

    monkeypatch.setattr(studio, "PROFILE", tmp_path / "test.json")
    monkeypatch.setattr(studio.keyring, "get_password", lambda *args: "stale")
    session = studio.Session()
    p = dict(accounts=[["dev1", "admin", ""], ["dev2", "admin", "target"]], save=False)
    worker = studio.Worker(session, "connect", p)
    seen = []

    def simulate(host, user, password, report, **kwargs):
        seen.append((host, password))
        return "Sign-in rejected" if password == "stale" else "Checks passed"

    monkeypatch.setattr(studio, "probe", simulate)
    assert not session.connect(p, worker)["ok"]
    p.update(side=0, keep=True, accounts=[["dev1", "admin", " fresh! "], ["dev2", "admin", ""]])
    assert session.connect(p, worker)["ok"]
    assert seen == [
        ("dev1.service-now.com", "stale"),
        ("dev2.service-now.com", "target"),
        ("dev1.service-now.com", " fresh! "),
    ]
    assert session.accounts[1][2] == "target"
