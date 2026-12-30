"""Standalone ServiceNow desktop connection checks."""

import csv
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import keyring
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from snmigrate.ui.checks import TABLES, hostname, probe, reference
from snmigrate.ui.migrate import Picker

PROFILE = (
    Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "InstancePort" / "connections.json"
)
STYLE = """
QWidget {font: 10pt "Segoe UI"; color:#203747;}
QWidget#canvas,QScrollArea {background:#f2f6f8;border:none;}
QFrame#header {background:#102d3b;border:none;}
QLabel#brand {color:white;font-size:17pt;font-weight:700;}
QLabel#safe {color:#a9ead9;font-weight:600;}
QLabel#title {font-size:19pt;font-weight:700;color:#122e40;}
QLabel#section {font-size:13pt;font-weight:700;}
QLabel#muted {color:#526b7b;font-size:9.5pt;}
QLabel#field {font-size:9pt;font-weight:600;color:#385366;}
QFrame#card {background:white;border:1px solid #d4e0e6;border-radius:12px;}
QLineEdit {border:1px solid #c6d5de;border-radius:6px;padding:6px 9px;background:#fbfdff;}
QLineEdit:focus {border:1px solid #008774;background:white;}
QPushButton {font-weight:600;color:#126659;background:white;padding:7px 14px;
border-radius:6px;border:1px solid #b4d2cc;}
QPushButton:hover {background:#e8f6f1;}
QPushButton#primary {background:#007765;color:white;border:1px solid #007765;}
QPushButton#primary:hover {background:#005848;}
QPushButton:disabled {color:#8397a1;background:#edf2f4;border-color:#dbe5eb;}
QPushButton:focus {border:2px solid #549ae0;}
QLabel#row {border-top:1px solid #e6edf1;padding:5px 0;}
"""


def logo() -> QIcon:
    return QIcon(str(Path(__file__).with_name("instanceport") / "instanceport.ico"))


def label(text: str, style: str = "muted") -> QLabel:
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setObjectName(style)
    return item


def line(*widgets: QWidget | None) -> QHBoxLayout:
    layout = QHBoxLayout()
    for widget in widgets:
        if widget is None:
            layout.addStretch()
        else:
            layout.addWidget(widget)
    return layout


def panel() -> QFrame:
    card = QFrame()
    card.setObjectName("card")
    return card


def vault_key(host: str, user: str) -> tuple[str, str]:
    digest = reference(host, user)
    return "instanceport-" + digest, user


class Check(QThread):
    progress = Signal(int, str)
    done = Signal(str)

    def __init__(self, host: str, user: str, secret: str) -> None:
        super().__init__()
        self.host, self.user, self.secret = host, user, secret

    def run(self) -> None:
        try:
            secret = self.secret or keyring.get_password(*vault_key(self.host, self.user))
            if not secret:
                self.done.emit("Password required")
                return
            self.done.emit(probe(self.host, self.user, secret, self.progress.emit))
        except Exception:
            self.done.emit("Check vault or network")
        finally:
            self.secret = ""


class Connection(QFrame):
    def __init__(self, title: str, profile: dict[str, str]) -> None:
        super().__init__()
        self.setObjectName("card")
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 15, 20, 16)
        box.setSpacing(6)
        self.status = label("")
        box.addLayout(line(label(title, "section"), None, self.status))
        self.host = QLineEdit(profile.get("host", ""))
        self.user = QLineEdit(profile.get("user", ""))
        self.password = QLineEdit()
        self.host.textChanged.connect(self.password.clear)
        self.user.textChanged.connect(self.password.clear)
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.host.setPlaceholderText("dev123456.service-now.com")
        self.user.setPlaceholderText("ServiceNow username or email")
        self.password.setPlaceholderText("Leave blank to use Windows credentials")
        for caption, edit in [
            ("Instance name or URL", self.host),
            ("User ID or email", self.user),
            ("Password", self.password),
        ]:
            edit.setAccessibleName(title + " " + caption)
            box.addWidget(label(caption, "field"))
            box.addWidget(edit)
        box.addSpacing(4)
        self.test = QPushButton("Test " + title.lower())
        box.addWidget(self.test)
        self.set_status("Not tested")

    def set_status(self, text: str) -> None:
        color = {
            "Not tested": "#526b7b",
            "Checking...": "#235eaa",
            "Checks passed": "#007765",
            "Limited access": "#925200",
        }.get(text, "#ad3342")
        self.status.setText(text)
        self.status.setStyleSheet(f"font-weight:600;color:{color};")

    def account(self) -> tuple[str, str]:
        user = self.user.text().strip()
        if not re.fullmatch(r"[A-Za-z0-9@_.+-]+", user):
            raise ValueError("Enter a valid User ID or email.")
        return hostname(self.host.text()), user


class Window(QWidget):
    def __init__(self, profile_path: Path = PROFILE) -> None:
        super().__init__()
        self.profile_path = profile_path
        self.setWindowTitle("InstancePort  /  Connection manager")
        self.setWindowIcon(logo())
        self.resize(990, 735)
        self.setMinimumSize(680, 500)
        self.workers: dict[int, Check] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        header = QFrame()
        header.setObjectName("header")
        icon = QLabel()
        icon.setPixmap(logo().pixmap(32, 32))
        top = line(icon, label(" InstancePort", "brand"), None, label("ITSM MIGRATION", "safe"))
        top.setContentsMargins(28, 12, 28, 12)
        header.setLayout(top)
        root.addWidget(header)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        root.addWidget(scroll)
        page = QWidget()
        page.setObjectName("canvas")
        scroll.setWidget(page)
        box = QVBoxLayout(page)
        box.setContentsMargins(28, 18, 28, 18)
        box.setSpacing(14)
        self.save = QPushButton("Save connections")
        self.both = QPushButton("Test both")
        self.choose = QPushButton("Choose records")
        self.choose.setEnabled(False)
        self.choose.setObjectName("primary")
        self.choose.clicked.connect(self.pick)
        box.addLayout(
            line(label("Instance connections", "title"), None, self.save, self.both, self.choose)
        )
        self.notice = label(
            "Leave passwords blank to use saved credentials. Save stores new passwords locally."
        )
        self.notice.setWordWrap(True)
        box.addWidget(self.notice)
        profiles: dict[str, Any] = {}
        if profile_path.exists():
            try:
                profiles = json.loads(profile_path.read_text(encoding="utf-8-sig"))
                if not isinstance(profiles, dict) or not all(
                    isinstance(v, dict) and all(isinstance(s, str) for s in v.values())
                    for v in profiles.values()
                ):
                    raise ValueError
            except (OSError, ValueError):
                profiles = {}
                self.notice.setText(
                    "Could not read saved profiles. Enter your connection details again."
                )
        self.names = ["Source", "Target"]
        self.cards = [Connection(n, profiles.get(n, {})) for n in self.names]
        pair = QHBoxLayout()
        pair.setSpacing(18)
        self.cells: list[list[QLabel]] = []
        area = panel()
        grid = QGridLayout(area)
        grid.setContentsMargins(20, 14, 20, 14)
        grid.setVerticalSpacing(2)
        self.export = QPushButton("Export CSV")
        self.export.setEnabled(False)
        grid.addLayout(line(label("Table access", "section"), None, self.export), 0, 0, 1, 3)
        for col, text in enumerate(["Table", *self.names]):
            grid.addWidget(label(text, "field"), 1, col)
            grid.setColumnStretch(col, 1)
        for row, name in enumerate(TABLES):
            grid.addWidget(label(name, "row"), row + 2, 0)
        for i, card in enumerate(self.cards):
            pair.addWidget(card, 1)
            cells = [label("-", "row") for _ in TABLES]
            self.cells.append(cells)
            for row, cell in enumerate(cells):
                cell.setWordWrap(True)
                grid.addWidget(cell, row + 2, i + 1)
            card.test.clicked.connect(lambda checked=False, index=i: self.start([index]))
            for edit in (card.host, card.user, card.password):
                edit.textChanged.connect(lambda text, index=i: self.reset(index))
        box.addLayout(pair)
        box.addWidget(area)
        note = label("No visible rows may mean an empty table or restricted access.")
        note.setWordWrap(True)
        box.addWidget(note)
        box.addStretch()
        self.save.clicked.connect(self.persist)
        self.both.clicked.connect(lambda: self.start([0, 1]))
        self.export.clicked.connect(self.download)
        self.times = ["", ""]

    def reset(self, i: int) -> None:
        self.choose.setEnabled(False)
        self.cards[i].set_status("Not tested")
        self.times[i] = ""
        for cell in self.cells[i]:
            cell.setText("-")
        self.export.setEnabled(any(self.times) and not self.workers)

    def pick(self) -> None:
        accounts = []
        try:
            for card in self.cards:
                host, user = card.account()
                password = card.password.text() or keyring.get_password(*vault_key(host, user))
                if not password:
                    raise ValueError("Enter or save credentials for both instances.")
                accounts.append((host, user, password))
            if accounts[0][0] == accounts[1][0]:
                raise ValueError("Choose two distinct instances.")
        except ValueError as exc:
            self.notice.setText(str(exc))
            return
        except Exception:
            self.notice.setText("Could not access Windows credentials.")
            return
        dialog = Picker(self, accounts)
        dialog.exec()
        dialog.deleteLater()

    def persist(self) -> None:
        profiles = {}
        try:
            accounts = [card.account() for card in self.cards]
            if accounts[0][0] == accounts[1][0]:
                raise ValueError("Choose two distinct instances.")
        except ValueError as exc:
            self.notice.setText(str(exc))
            return
        try:
            for i, (host, user) in enumerate(accounts):
                card = self.cards[i]
                if card.password.text():
                    keyring.set_password(*vault_key(host, user), card.password.text())
                    card.password.clear()
                profiles[self.names[i]] = {"host": host, "user": user}
            self.profile_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.profile_path.with_suffix(".tmp")
            temp.write_text(json.dumps(profiles), encoding="utf-8")
            temp.replace(self.profile_path)
            self.notice.setText(
                "Saved both profiles. Blank passwords leave existing credentials unchanged."
            )
        except Exception:
            self.notice.setText(
                "Save incomplete. Check Windows Credential Manager and local folder access."
            )

    def start(self, indices: list[int]) -> None:
        if self.workers:
            return
        try:
            accounts = [self.cards[i].account() for i in indices]
            if len(set(h for h, u in accounts)) != len(indices):
                raise ValueError("Choose two distinct instances.")
        except ValueError as exc:
            self.notice.setText(str(exc))
            return
        self.notice.setText("Checking account and table access...")
        self.choose.setEnabled(False)
        self.both.setEnabled(False)
        self.save.setEnabled(False)
        self.export.setEnabled(False)
        for card in self.cards:
            card.setEnabled(False)
        for i, (host, user) in zip(indices, accounts, strict=True):
            self.reset(i)
            self.export.setEnabled(False)
            card = self.cards[i]
            card.set_status("Checking...")
            worker = Check(host, user, card.password.text())
            self.workers[i] = worker
            worker.progress.connect(self.progress)
            worker.done.connect(self.complete)
            worker.finished.connect(self.finished)
            worker.start()

    def index(self) -> int:
        sender = self.sender()
        return next(i for i, w in self.workers.items() if w == sender)

    def progress(self, row: int, text: str) -> None:
        self.cells[self.index()][row].setText(text)

    def complete(self, text: str) -> None:
        i = self.index()
        self.cards[i].set_status(text)
        self.times[i] = datetime.now().astimezone().isoformat(timespec="seconds")

    def finished(self) -> None:
        self.workers.pop(self.index()).deleteLater()
        if not self.workers:
            for card in self.cards:
                card.setEnabled(True)
            self.choose.setEnabled(
                all(c.status.text() in ("Checks passed", "Limited access") for c in self.cards)
            )
            self.both.setEnabled(True)
            self.save.setEnabled(True)
            self.export.setEnabled(True)
            self.notice.setText(
                "Checks finished at "
                + datetime.now().strftime("%H:%M:%S")
                + ". A dash means the check was skipped. Save connections to keep new credentials."
            )

    def download(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export checks", "connection-checks.csv", "CSV (*.csv)"
        )
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream)
                writer.writerow(["Time", "Side", "Host", "Status", "Table", "Result"])
                for i, card in enumerate(self.cards):
                    if self.times[i]:
                        for j, name in enumerate(TABLES):
                            writer.writerow(
                                [
                                    self.times[i],
                                    self.names[i],
                                    card.account()[0],
                                    card.status.text(),
                                    name,
                                    self.cells[i][j].text(),
                                ]
                            )
            self.notice.setText("Report exported. It contains no passwords or record contents.")
        except OSError:
            self.notice.setText("Could not write the report. Choose a writable location.")

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.workers:
            self.notice.setText("Wait for the current requests to finish before closing.")
            event.ignore()
        else:
            event.accept()


def main() -> None:
    from snmigrate.ui.studio import main as launch

    launch()


if __name__ == "__main__":
    main()
