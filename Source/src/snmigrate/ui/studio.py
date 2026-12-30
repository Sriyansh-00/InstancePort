"""Local InstancePort desktop host. The renderer never receives saved passwords."""

import csv
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Any

import keyring
from PySide6.QtCore import QObject, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from snmigrate.engine.attachments import ATT
from snmigrate.engine.transfer import TABLES, Account, Issue, Job, Policy, Record, run_state
from snmigrate.ops.recovery import audit, resumable
from snmigrate.ops.related import html_report, related
from snmigrate.schema.compatibility import metadata
from snmigrate.store.ledger import Ledger
from snmigrate.ui.checks import TABLES as CHECKS
from snmigrate.ui.checks import hostname, probe, reference
from snmigrate.ui.desktop import PROFILE, logo, vault_key

ASSETS = Path(__file__).with_name("instanceport")
INDEX = QUrl.fromLocalFile(str((ASSETS / "index.html").resolve()))
NAMES = ["Source", "Target"]
Data = dict[str, Any]


ARCHIVES = {
    "sys_script": "Business rules",
    "sys_script_include": "Script includes",
    "sys_script_client": "Client scripts",
    "sys_ui_script": "UI scripts",
    "sys_ui_action": "UI actions",
    "syslog": "System logs",
    "syslog_transaction": "Transaction logs",
}


def display_record(r):
    return [
        r.table,
        r.data.get("number") or r.uid,
        next(
            (
                r.data[k]
                for k in (
                    "short_description",
                    "name",
                    "u_name",
                    "u_student_name",
                    "u_number",
                    "title",
                )
                if r.data.get(k)
            ),
            next((v for k, v in r.data.items() if not k.startswith("sys_") and v), ""),
        ),
        r.uid,
        r.data.get("table_name", ""),
    ]


def catalog_request(job, table, term):
    if not re.fullmatch(r"[\w .-]{0,80}", term):
        raise Issue("Use letters, digits, spaces, dots, underscores or hyphens.")
    if table == "sys_db_object":
        fields = "name,label"
        query = (f"nameLIKE{term}^ORlabelLIKE{term}^" if term else "") + "ORDERBYlabel"
    elif table in ARCHIVES:
        logs = table.startswith("syslog")
        key = "url" if table == "syslog_transaction" else "message" if logs else "name"
        fields = "sys_id,sys_created_on," + (
            "url,type,response_time"
            if key == "url"
            else "level,source,message"
            if logs
            else "name,active,script,sys_scope,sys_updated_on"
        )
        query = (f"{key}LIKE{term}^" if term else "") + "ORDERBYDESCsys_created_on"
    else:
        raise Issue("Unsupported export.")
    with job.client(job.source) as src:
        response = src.get(
            table,
            params=dict(
                sysparm_query=query,
                sysparm_limit=100,
                sysparm_fields=fields,
                sysparm_exclude_reference_link="true",
            ),
        )
    if response.status_code != 200:
        raise Issue(f"Source {table} HTTP {response.status_code}. Check read access.")
    rows = response.json()["result"]
    job.check()
    return [{k: r[k] for k in fields.split(",") if k in r} for r in rows[:100]]


def export_rows(rows: list[Record]) -> list[list[str]]:
    return [[r.table, r.uid, r.actual, r.status] for r in rows if r.status]


def saved_login(host: str, identifier: str) -> str:
    # Only use a binding learned from this host after a successful, opted-in test.
    if "@" not in identifier:
        return identifier
    try:
        data = json.loads(PROFILE.read_text(encoding="utf-8-sig"))
        matches = {
            entry["user"]
            for key in NAMES
            if isinstance(data, dict)
            and isinstance(entry := data.get(key), dict)
            and entry.get("host") == host
            and entry.get("email_key") == reference(host, identifier.casefold())
            and isinstance(entry.get("user"), str)
            and re.fullmatch(r"[A-Za-z0-9_.+-]+", entry["user"])
        }
    except (OSError, ValueError):
        return identifier
    return matches.pop() if len(matches) == 1 else identifier


def profiles() -> list[list[str]]:
    try:
        data = json.loads(PROFILE.read_text(encoding="utf-8-sig"))
        pairs = [[data[k]["host"], data[k]["user"]] for k in NAMES]
        if not all(isinstance(value, str) for pair in pairs for value in pair):
            raise ValueError("Invalid connection profile.")
        return pairs
    except (ValueError, KeyError, TypeError, OSError):
        return [["", ""], ["", ""]]


@dataclass(repr=False)
class VerifiedSide:
    account: Account
    identifier: str
    status: str
    details: list[str]
    binding: dict[str, str]


class Session:
    def __init__(self) -> None:
        self.accounts: list[Account] = []
        self.verified: dict[int, VerifiedSide] = {}
        self.rejected: set[tuple[str, str]] = set()
        self.rows: list[Record] = []
        self.plan: list[Record] = []
        self.policy = Policy.REVIEW
        self.decisions: dict[str, Policy] = {}
        self.ledger = Ledger(PROFILE.parent / "runs.sqlite")
        self.history = self.ledger.history()
        self.extra: dict[str, list[str]] = {}
        self.since = ""
        self.report: list[list[str]] = []
        self.logs: list[str] = []

    def connect(self, p: Data, worker: "Worker") -> Data:
        self.accounts = []
        self.rows = []
        selected = p.get("side")
        if len(p["accounts"]) != 2 or (
            selected is not None and (type(selected) is not int or selected not in (0, 1))
        ):
            raise Issue("Choose a source and a target.")
        if "modes" in p:
            raise Issue("Close and reopen InstancePort to load the password form.")
        profiles_out = [[h.strip(), u.strip()] for h, u, _ in p["accounts"]]
        pending: dict[int, Account] = {}
        checks: list[list[Any]] = [["Not tested", ["Skipped"] * len(CHECKS)] for _ in NAMES]
        for i, (h, u) in enumerate(profiles_out):
            password = p["accounts"][i][2]
            active = selected is None or selected == i
            if active:
                self.verified.pop(i, None)
            try:
                host = hostname(h)
            except ValueError as exc:
                self.verified.pop(i, None)
                if not active:
                    continue
                raise Issue(f"{NAMES[i]} URL - {exc}") from exc
            profiles_out[i][0] = host
            if not active:
                cached = self.verified.get(i)
                if (
                    cached
                    and p.get("keep") is True
                    and not password
                    and cached.account[0] == host
                    and cached.identifier == u
                ):
                    checks[i] = [cached.status, cached.details]
                else:
                    self.verified.pop(i, None)
                continue
            if not re.fullmatch(r"[A-Za-z0-9@_.+-]+", u):
                raise Issue("Check " + NAMES[i].lower() + " User ID or email.")
            login = saved_login(host, u)
            if not password and ((host, login) in self.rejected or u != login):
                raise Issue("Enter the " + NAMES[i].lower() + " instance password.")
            secret = password or keyring.get_password(*vault_key(host, login))
            if not secret:
                raise Issue("Enter the " + NAMES[i].lower() + " password.")
            pending[i] = (host, login, secret)
        if profiles_out[0][0] == profiles_out[1][0]:
            raise Issue("Choose two distinct instances.")
        for i, account in pending.items():
            if worker.stop_requested():
                raise Issue("Connection check stopped.")
            host, login, _ = account
            worker.progress.emit("Checking " + NAMES[i].lower() + " at " + host)
            identifier = profiles_out[i][1]
            binding: dict[str, str] = {}
            details = ["Skipped"] * len(CHECKS)
            status = probe(
                *account,
                details.__setitem__,
                linked_email=identifier if identifier != login else "",
                verified=binding if p.get("save") else None,
            )
            checks[i] = [status, details]
            if status == "Sign-in rejected":
                self.rejected.add((host, login))
            elif status in ("Checks passed", "Limited access"):
                self.rejected.discard((host, login))
                self.verified[i] = VerifiedSide(account, identifier, status, details, binding)
        ok = len(self.verified) == 2
        if ok:
            pair = [self.verified[i] for i in range(2)]
            if p.get("save"):
                data = {}
                for name, side in zip(NAMES, pair, strict=True):
                    host, user, secret = side.account
                    keyring.set_password(*vault_key(host, user), secret)
                    data[name] = {"host": host, "user": user, **side.binding}
                PROFILE.parent.mkdir(exist_ok=True, parents=True)
                tmp = PROFILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(data), encoding="utf-8")
                tmp.replace(PROFILE)
            self.accounts = [side.account for side in pair]
        return dict(ok=ok, checks=checks, profiles=profiles_out)

    def execute(self, cmd: str, p: Data, worker: "Worker") -> Data:
        plan = self.plan
        if cmd not in {"audit", "recovery", "purge", "related"}:
            self.plan = []
        emit = worker.progress.emit
        if cmd == "purge":
            self.ledger.purge(p["key"])
            self.history = self.ledger.history()
            return {}
        if cmd == "connect":
            return self.connect(p, worker)
        if not self.accounts:
            raise Issue("Test both connections first.")
        if cmd == "preview":
            self.policy = Policy(p["policy"])
            self.decisions = {self.rows[int(i)].uid: Policy(v) for i, v in p["overrides"].items()}
        job = Job(
            self.accounts[0],
            self.accounts[1],
            emit,
            worker.stop_requested,
            self.policy,
            self.decisions,
        )
        route = " → ".join(a[0] for a in self.accounts)
        job.extra = self.extra
        if cmd in ("audit", "recovery", "resume"):
            item = next((h for h in self.history if h["id"] == p["key"]), None)
            if not item or item["route"] != route:
                raise Issue("Connect to the same source and target first.")
            entries = self.ledger.entries(item["id"])
            job.extra = item["extra"]
            if cmd == "resume":
                self.rows = resumable(job, entries)
                self.extra = job.extra
                self.since = ""
                return dict(rows=[display_record(r) for r in self.rows])
            self.report = audit(job, entries, cmd == "recovery")
            return dict(report=self.report)
        if cmd == "related":
            self.report = related(job, [self.rows[i] for i in p["selected"]])
            return dict(report=self.report)
        if cmd == "discover":
            result = []
            with job.client(job.source) as src, job.client(job.target) as dst:
                for table in TABLES:
                    if table not in p["tables"]:
                        continue
                    job.check()
                    left = metadata(src, table, "Source")
                    right = metadata(dst, table, "Target")
                    for k in sorted(left.keys() | right.keys()):
                        a, b = left.get(k, {}), right.get(k, {})
                        problems = [
                            field
                            for field in (
                                "type",
                                "reference",
                                "mandatory",
                                "max_length",
                                "internal_type",
                                "read_only",
                            )
                            if a.get(field) != b.get(field)
                        ]
                        optional = bool(
                            re.fullmatch(r"u_[a-z0-9_]+", k)
                            and not problems
                            and a.get("type") in ("string", "integer", "boolean")
                            and not a.get("reference")
                            and b.get("read_only") is False
                        )
                        result.append(
                            [
                                table,
                                k,
                                a.get("type", "Missing"),
                                b.get("type", "Missing"),
                                ", ".join(problems) or "Same definition",
                                optional,
                            ]
                        )
            return dict(discovery=result)
        if cmd == "catalog":
            results = catalog_request(job, "sys_db_object", p["term"])
            return dict(
                catalog={
                    r["name"]: r.get("label") or r["name"]
                    for r in results
                    if re.fullmatch("[a-z][a-z0-9_]*", r.get("name", ""))
                }
            )
        if cmd == "archive":
            t = p["table"]
            if t not in ARCHIVES:
                raise Issue("Unsupported archive.")
            data = catalog_request(job, t, p["term"])
            if not data:
                raise Issue("No visible matches.")
            try:
                Path(p["path"]).write_text(
                    json.dumps(dict(table=t, records=data), indent=2), encoding="utf8"
                )
            except OSError as exc:
                raise Issue("Cannot save archive.") from exc
            return dict(exported=len(data))
        if cmd == "load":
            self.extra = {}
            for table, keys in p.get("extra", {}).items():
                if table not in TABLES or any(not re.fullmatch("u_[a-z0-9_]+", k) for k in keys):
                    raise Issue("Invalid custom field.")
                self.extra[table] = sorted(set(keys))
            job.extra = self.extra
            self.since = job.since = p.get("since", "")
            self.rows = []
            tables = list(dict.fromkeys(p["tables"]))
            if any(t not in TABLES and not re.fullmatch("(u_|x_)[a-z0-9_]+", t) for t in tables):
                raise Issue("This table requires a dedicated migration method.")
            if not tables:
                raise Issue("Select a table.")
            if p["files"]:
                tables.append(ATT)
            self.rows = job.load(tables)
            return dict(rows=[display_record(r) for r in self.rows])
        if cmd == "preview":
            for r in self.rows:
                r.status = ""
            selected = [self.rows[i] for i in p["selected"]]
            job.show_callers = True
            job.caller_choices = {
                self.rows[i].uid: str(p.get("callers", {}).get(str(i), "")) for i in p["selected"]
            }
            self.plan = job.preview(selected)
            ids = {id(r) for r in self.plan}
            return dict(
                callers={
                    i: [
                        r.data.get("caller_id", ""),
                        r.caller_hint,
                        r.caller.target_id if r.caller else "",
                        r.caller.target_login if r.caller else "",
                    ]
                    for i, r in enumerate(self.rows)
                    if r.status
                    and (r.caller or r.status.startswith("Blocked: unresolved caller_id"))
                },
                diffs=[r.differences for r in self.rows],
                status=[r.status for r in self.rows],
                ready=[i for i, r in enumerate(self.rows) if id(r) in ids],
            )
        if cmd != "run" or not plan:
            raise Issue("Preview again.")
        selected = [r for r in self.rows if r.status]
        key = self.ledger.begin(
            dict(route=route, extra=self.extra, since=self.since), selected, plan
        )
        job.checkpoint = lambda record: self.ledger.mark(key, record)
        success = False
        try:
            job.migrate(plan, approved_updates=frozenset(r.update for r in plan if r.update))
            success = True
        finally:
            for r in plan:
                if r.status.startswith(("Ready", "Update proposed")):
                    r.status = "Not attempted"
            self.ledger.finish(key, run_state(selected, success), selected)
            self.history = self.ledger.history()
            self.rows = []
        return {}


class Worker(QThread):
    progress = Signal(str)

    def __init__(self, session: Session, cmd: str, p: Data):
        super().__init__()
        self.session = session
        self.cmd = cmd
        self.p = p
        self.result: Data = {}

        self.play = Event()
        self.play.set()

    def stop_requested(self) -> bool:
        while not self.play.wait(0.2):
            if self.isInterruptionRequested():
                return True
        return self.isInterruptionRequested()

    def run(self) -> None:
        try:
            self.result = self.session.execute(self.cmd, self.p, self)
        except (Issue, ValueError) as exc:
            self.result = {
                "error": str(exc)
                if isinstance(exc, Issue)
                else "Check instance names and selection."
            }
        except Exception:
            self.result = {"error": "Request failed. Check network, credentials and permissions."}
        finally:
            self.p.clear()


class Bridge(QObject):
    reply = Signal(str)

    def __init__(self, window: "Studio"):
        super().__init__(window)
        self.window = window
        self.session = Session()
        self.worker: Worker | None = None

    def send(self, cmd: str, **data: Any) -> None:
        self.reply.emit(json.dumps(dict(cmd=cmd, **data)))

    @Slot(str)
    def request(self, raw: str) -> None:
        p = json.loads(raw)
        cmd = p["cmd"]
        s = self.session
        if self.worker:
            if cmd == "pause":
                self.worker.play.clear()
            if cmd == "continue":
                self.worker.play.set()
            if cmd == "stop":
                self.worker.requestInterruption()
            return
        if cmd == "init":
            self.send(
                "init",
                profiles=profiles(),
                tables=TABLES,
                archives=ARCHIVES,
                checks=CHECKS,
                history=s.history,
            )
            return
        if cmd == "archive":
            path, _ = QFileDialog.getSaveFileName(
                self.window,
                "Save sensitive source records locally",
                "InstancePort-export.json",
                "JSON (*.json)",
            )
            if not path:
                self.send("cancel")
                return
            p["path"] = path
        if cmd == "export":
            rows = s.history[p["index"]]["rows"] if p["index"] >= 0 else export_rows(s.rows)
            if p["index"] == -2:
                rows = s.report
            path, _ = QFileDialog.getSaveFileName(
                self.window, "Export report", "InstancePort", "CSV (*.csv);;HTML (*.html)"
            )
            if path:
                try:
                    if path.lower().endswith(".html"):
                        name = "Selection check"
                        if p["index"] >= 0:
                            h = s.history[p["index"]]
                            name = h["route"] + " / " + h["state"] + " / " + h["time"]
                        Path(path).write_text(html_report(rows, name), encoding="utf8")
                        return
                    with Path(path).open("w", encoding="utf-8-sig", newline="") as f:
                        writer = csv.writer(f)
                        writer.writerow(["Table", "Source ID", "Target write ID", "Result"])
                        for row in rows:
                            writer.writerow(
                                [
                                    "'" + str(v)
                                    if str(v).lstrip().startswith(("=", "+", "-", "@"))
                                    else v
                                    for v in row
                                ]
                            )
                except OSError:
                    QMessageBox.warning(self.window, "Export", "Cannot save this file.")
            return
        if cmd == "purge":
            prompt = "Permanently delete this local report and recovery data?"
            if (
                QMessageBox.question(
                    self.window,
                    "InstancePort",
                    prompt,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                != QMessageBox.StandardButton.Yes
            ):
                self.send("cancel")
                return
        if cmd == "run":
            if not s.plan:
                self.send("run", error="Preview again.")
                return
            updates = sum(r.update is not None for r in s.plan)
            files = sum(r.table == ATT for r in s.plan)
            message = (
                f"Write to {s.accounts[1][0]}?\n\n"
                f"New: {len(s.plan) - updates - files}\nUpdates: {updates}\nFiles: {files}\n\n"
                f"Mapped callers: {sum(r.caller is not None for r in s.plan)}\n"
                "Updates overwrite listed fields. Automation may run. Strict verification stops "
                "on differences. Earlier writes remain. No automatic rollback."
            )
            if (
                QMessageBox.question(
                    self.window,
                    "Confirm migration",
                    message,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                != QMessageBox.StandardButton.Yes
            ):
                self.send("cancel")
                return
        if cmd not in {
            "connect",
            "preview",
            "load",
            "run",
            "discover",
            "catalog",
            "archive",
            "related",
            "resume",
            "audit",
            "recovery",
            "purge",
        }:
            return
        self.worker = Worker(s, cmd, p)
        self.worker.progress.connect(self.progress)
        self.worker.finished.connect(self.finish)
        self.worker.start()

    @Slot(str)
    def progress(self, text: str) -> None:
        self.send("progress", message=text)

    @Slot()
    def finish(self) -> None:
        w = self.worker
        assert w
        self.worker = None
        self.send(w.cmd, **w.result, history=self.session.history)
        w.deleteLater()


class Page(QWebEnginePage):
    def acceptNavigationRequest(
        self, url: QUrl | str, kind: QWebEnginePage.NavigationType, main: bool
    ) -> bool:
        return main and url == INDEX


class Studio(QWebEngineView):
    def __init__(self) -> None:
        super().__init__()
        self.resize(1280, 820)
        self.setMinimumSize(860, 570)
        self.setWindowTitle("InstancePort • Migration Studio")
        self.setWindowIcon(logo())
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.profile = QWebEngineProfile(self)
        self.local = Page(self.profile, self)
        self.setPage(self.local)
        self.channel = QWebChannel(self)
        self.bridge = Bridge(self)
        self.channel.registerObject("studio", self.bridge)
        self.local.setWebChannel(self.channel)
        for attr in (
            "LocalContentCanAccessRemoteUrls",
            "JavascriptCanOpenWindows",
            "JavascriptCanAccessClipboard",
            "AllowRunningInsecureContent",
        ):
            self.settings().setAttribute(getattr(QWebEngineSettings.WebAttribute, attr), False)
        self.load(INDEX)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.bridge.worker:
            self.bridge.worker.requestInterruption()
            event.ignore()
            return
        super().closeEvent(event)


def main() -> None:
    from keyring.backends.Windows import WinVaultKeyring

    keyring.set_keyring(WinVaultKeyring())  # type: ignore[no-untyped-call]
    app = QApplication(sys.argv)
    app.setWindowIcon(logo())
    window = Studio()
    if "--self-test" in sys.argv:
        if window.windowIcon().pixmap(32, 32).isNull():
            sys.exit(4)
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        QTimer.singleShot(25000, lambda: app.exit(2))

        def verify() -> None:
            window.page().runJavaScript(
                "Boolean(window.studioReady && document.querySelector('.hero')"
                " && document.querySelector('aside img')?.naturalWidth)",
                lambda ok: app.exit(0) if ok else QTimer.singleShot(300, verify),
            )

        QTimer.singleShot(500, verify)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
