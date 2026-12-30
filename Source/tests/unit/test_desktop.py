import json

import pytest
import respx

from snmigrate.ui.checks import hostname, probe


def test_host_safety():
    assert hostname("https://dev123.service-now.com/") == "dev123.service-now.com"
    for value in (
        "http://dev123.service-now.com",
        "example.org",
        "dev.service-now.com@x.org",
        "dev/x",
    ):
        with pytest.raises(ValueError):
            hostname(value)


def test_denied_and_empty():
    with respx.mock() as router:
        router.get(path="/api/now/table/sys_user").respond(
            json={"result": [{"sys_id": "1", "user_name": "svc"}]}
        )
        router.get(path="/api/now/table/problem").respond(403)
        router.get(path="/api/now/table/incident").respond(json={"result": []})
        router.get(path="/api/now/table/change_request").respond(json={"result": []})
        rows = {}
        assert probe("dev1", "svc", "test", rows.__setitem__) == "Limited access"
        assert "denied" in rows[1] and "No visible" in rows[2]
        assert all(c.request.method == "GET" for c in router.calls)


def test_auth_stops():
    with respx.mock() as router:
        router.get().respond(401)
        assert probe("dev1", "svc", "test", lambda *_: None) == "Sign-in rejected"
        assert len(router.calls) == 1


def test_window(tmp_path, monkeypatch, request):
    pytest.importorskip("PySide6")
    qtbot = request.getfixturevalue("qtbot")
    from snmigrate.ui import desktop

    path = tmp_path / "settings.json"
    win = desktop.Window(path)
    qtbot.addWidget(win)
    win.show()
    for i, card in enumerate(win.cards):
        card.host.setText("dev" + str(i))
        card.user.setText("tester")
        card.password.setText("private-test")
    win.save.click()
    assert "private-test" not in path.read_text()
    assert json.loads(path.read_text())["Source"]["host"] == "dev0.service-now.com"

    def fake(host, user, secret, send):
        assert secret == "private-test"
        send(0, "200   Account found")
        return "Limited access" if host.startswith("dev0.") else "Checks passed"

    monkeypatch.setattr(desktop, "probe", fake)
    win.both.click()
    qtbot.waitUntil(lambda: not win.workers)
    assert [c.status.text() for c in win.cards] == ["Limited access", "Checks passed"]
    assert win.cells[1][0].text() == "200   Account found"
    report = tmp_path / "checks.csv"
    monkeypatch.setattr(desktop.QFileDialog, "getSaveFileName", lambda *args: (str(report), ""))
    win.export.click()
    assert "private-test" not in report.read_text(encoding="utf-8-sig")
    win.cards[0].host.setText("dev1")
    assert win.cells[0][0].text() == "-"
    win.both.click()
    assert "distinct" in win.notice.text()
    win.cards[0].host.setText("dev99")
    win.cards[0].test.click()
    qtbot.waitUntil(lambda: not win.workers)
    assert win.cards[0].status.text() == "Password required"


@pytest.mark.parametrize("mode", ["email", "username", "duplicate", "wrong", "401", "redirect"])
def test_account_email(mode):
    login = "Tester+lab@example.org"
    row = {"sys_id": "1", "user_name": "tester", "email": login.lower()}
    if mode == "username":
        row = {"sys_id": "1", "user_name": login}
    if mode == "wrong":
        row["email"] = "other@example.org"
    with respx.mock() as router:
        account = router.get(path="/api/now/table/sys_user")
        if mode == "401":
            account.respond(401)
        elif mode == "redirect":
            account.respond(302, headers={"Location": "https://example.org"})
        else:
            account.respond(json={"result": [row, row] if mode == "duplicate" else [row]})
        if mode in ("email", "username"):
            router.get().respond(json={"result": [{"sys_id": "1"}]})
        reports = {}
        result = probe("dev123", login, "fake", reports.__setitem__)
        assert result == {
            "duplicate": "Ambiguous account",
            "wrong": "Check account",
            "401": "Sign-in rejected",
            "redirect": "Login redirect",
        }.get(mode, "Checks passed")
        assert (
            account.calls[0].request.url.params["sysparm_query"]
            == "user_name=" + login + "^ORemail=" + login
        )
        assert all(c.request.method == "GET" for c in router.calls)
        if mode == "401":
            assert "User ID" in reports[0] and len(router.calls) == 1


def test_mixed_pair(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from snmigrate.ui import studio

    monkeypatch.setattr(studio, "PROFILE", tmp_path / "settings.json")
    session = studio.Session()
    settings = {"accounts": [["dev111", "a@example.org", "fake"], ["dev222", "jsmith", "fake"]]}
    worker = studio.Worker(session, "connect", settings)
    with respx.mock() as router:
        src = router.get(host="dev111.service-now.com", path="/api/now/table/sys_user")
        src.respond(401)
        router.get(host="dev222.service-now.com", path="/api/now/table/sys_user").respond(
            json={"result": [{"sys_id": "2", "user_name": "jsmith"}]}
        )
        router.get().respond(json={"result": [{"sys_id": "2"}]})
        result = session.execute("connect", settings, worker)
        assert not result["ok"] and not session.accounts
        assert result["checks"][1][0] == "Checks passed"
        src.respond(
            json={"result": [{"sys_id": "1", "user_name": "asmith", "email": "a@example.org"}]}
        )
        assert session.execute("connect", settings, worker)["ok"]
        assert session.accounts[0][1] == "a@example.org"
        assert session.accounts[1][1] == "jsmith"


def test_missing_tls_file(monkeypatch):
    import httpx

    def unavailable(**kwargs):
        raise FileNotFoundError("private path")

    monkeypatch.setattr(httpx, "Client", unavailable)
    rows = {}
    assert probe("dev1", "svc", "fake", rows.__setitem__) == "HTTPS setup failed"
    assert "Missing HTTPS" in rows[0] and "private path" not in rows[0]


def test_windows_icon_and_password_changes(request, tmp_path):
    pytest.importorskip("PySide6")
    from snmigrate.ui import desktop

    qtbot = request.getfixturevalue("qtbot")
    win = desktop.Window(tmp_path / "profile.json")
    qtbot.addWidget(win)
    for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
        icon = win.windowIcon().pixmap(size, size)
        assert not icon.isNull()
        assert icon.toImage().pixelColor(0, 0).alpha() == 0
    card = win.cards[1]
    card.password.setText("dummy")
    card.host.setText("dev2")
    assert not card.password.text()
    card.password.setText("dummy")
    card.user.setText("new")
    assert not card.password.text()
