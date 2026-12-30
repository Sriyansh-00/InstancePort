"""Desktop record selection, review and confirmed transfer."""

import csv
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from snmigrate.engine.attachments import ATT
from snmigrate.engine.transfer import TABLES, Account, Issue, Job, Record, fields


class Worker(QThread):
    progress = Signal(str)

    def __init__(self, accounts: list[Account], action: str, tables: list[str], rows: list[Record]):
        super().__init__()
        self.accounts = accounts
        self.action = action
        self.tables = tables
        self.rows = rows
        self.result: list[Record] = []
        self.error = ""

    def run(self) -> None:
        try:
            job = Job(
                self.accounts[0], self.accounts[1], self.progress.emit, self.isInterruptionRequested
            )
            if self.action == "Load":
                self.result = job.load(self.tables)
            elif self.action == "Preview":
                self.result = job.preview(self.rows)
            else:
                job.migrate(self.rows)
        except Issue as e:
            self.error = str(e)
        except Exception:
            self.error = "Request failed. Check connection and API response. Review any inserts."


class Picker(QDialog):
    def __init__(self, parent: QWidget, accounts: list[Account]):
        super().__init__(parent)
        self.accounts = accounts
        self.worker: Worker | None = None
        self.rows: list[Record] = []
        self.plan: list[Record] = []
        self.setWindowTitle("InstancePort  /  ITSM record migration")
        self.resize(1100, 690)
        self.setObjectName("canvas")
        self.setStyleSheet("""
        QTableWidget {background:white;alternate-background-color:#f5f9fa;border:1px solid #cfdee4;
        selection-background-color:#cef2ea;selection-color:#163542;}
        QHeaderView::section {background:#173947;color:white;padding:7px;border:none;}
        QComboBox{background:white;border:1px solid #bdd4dc;padding:6px;border-radius:5px;}
        QPushButton#primary:disabled {background:#dce8e8;color:#677e83;}
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(12)

        def line(*items: QWidget | None) -> None:
            layout = QHBoxLayout()
            for widget in items:
                if widget is None:
                    layout.addStretch()
                else:
                    layout.addWidget(widget)
            outer.addLayout(layout)

        title = QLabel("Choose ITSM records")
        title.setObjectName("title")
        route = QLabel(accounts[0][0] + "   >   " + accounts[1][0])
        route.setObjectName("field")
        line(title, None, route)
        self.scope = QComboBox()
        for key, name in TABLES.items():
            self.scope.addItem(name, key)
        self.scope.addItem("All supported ITSM tables", "all")
        self.load = QPushButton("Load records")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search number, summary or ID")
        self.search.setClearButtonEnabled(True)
        self.all = QPushButton("Select all loaded")
        self.clear = QPushButton("Clear selection")
        line(self.scope, self.load, self.search, self.all, self.clear)
        self.attachments = QCheckBox("Include attachments in the list")
        self.attachments.toggled.connect(self.reset)
        line(
            self.attachments,
            QLabel("Pick files separately. Select missing parents too. Limit: 32 MiB per file."),
            None,
        )
        hint = QLabel(
            "Only mapped fields are copied. Companies, work notes, comments "
            "and catalog variables are excluded. Referenced users and groups must already exist."
        )
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        outer.addWidget(hint)
        self.grid = QTableWidget(0, 6)
        self.grid.setHorizontalHeaderLabels(
            ["Pick", "Table", "Number", "Short description", "Result", "Source sys_id"]
        )
        self.grid.verticalHeader().hide()
        self.grid.setAlternatingRowColors(True)
        self.grid.setShowGrid(False)
        self.grid.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.grid.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        for i, w in enumerate([52, 130, 120, 225, 245, 275]):
            self.grid.setColumnWidth(i, w)
        self.grid.horizontalHeader().setStretchLastSection(True)
        self.grid.horizontalHeader().setMinimumSectionSize(48)
        self.grid.setColumnWidth(3, 205)

        outer.addWidget(self.grid, 1)
        self.notice = QLabel(
            "Load records from the source. Preview checks the target without writing."
        )
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        self.notice.setObjectName("field")
        outer.addWidget(self.notice)
        self.count = QLabel()
        self.details = QPushButton("Mapped fields")
        self.export = QPushButton("Export CSV")
        self.cancel = QPushButton("Stop")
        self.review = QPushButton("Preview")
        self.go = QPushButton("Migrate ready")
        self.go.setObjectName("primary")
        line(self.count, None, self.details, self.export, self.cancel, self.review, self.go)
        self.load.clicked.connect(lambda: self.start("Load"))
        self.review.clicked.connect(lambda: self.start("Preview"))
        self.go.clicked.connect(self.confirm)
        self.cancel.clicked.connect(self.stop)
        self.scope.currentIndexChanged.connect(self.reset)
        self.grid.itemChanged.connect(self.changed)
        self.search.textChanged.connect(self.filter)
        self.all.clicked.connect(lambda: self.select(True))
        self.clear.clicked.connect(lambda: self.select(False))
        self.export.clicked.connect(self.download)
        self.details.clicked.connect(self.mappings)
        self.refresh()

    def tables(self) -> list[str]:
        key = str(self.scope.currentData())
        tables = list(TABLES) if key == "all" else [key]
        if self.attachments.isChecked():
            tables.append(ATT)
        return tables

    def mappings(self) -> None:
        QMessageBox.information(
            self,
            "Source and target fields",
            "Shared fields\n"
            + ", ".join(fields("problem"))
            + "\n\nAdditional fields\n"
            + "\n".join(
                t + "   " + ", ".join(k for k in fields(t) if k not in fields("problem"))
                for t in self.tables()
                if t != ATT
            ),
        )

    def reset(self) -> None:
        self.grid.setRowCount(0)
        self.rows = []
        self.plan = []
        self.search.clear()
        self.notice.setText("Load the selected scope.")
        self.refresh()

    def selected(self) -> list[Record]:
        return [
            r
            for i, r in enumerate(self.rows)
            if (cell := self.grid.item(i, 0)) and cell.checkState() == Qt.CheckState.Checked
        ]

    def refresh(self) -> None:
        idle = self.worker is None
        n = len(self.selected())
        self.count.setText(f"{n} selected  /  {len(self.rows)} loaded")
        for widget in (self.grid, self.search, self.all, self.clear, self.scope, self.load):
            widget.setEnabled(idle)
        self.attachments.setEnabled(idle)
        self.cancel.setVisible(not idle)
        self.review.setEnabled(idle and n > 0)
        self.go.setEnabled(idle and bool(self.plan))
        self.go.setText(f"Migrate {len(self.plan)} ready" if self.plan else "Migrate ready")
        self.export.setEnabled(idle and bool(self.rows))

    def changed(self) -> None:
        if self.plan or any(r.status for r in self.rows):
            self.plan = []
            for r in self.rows:
                if not r.actual and not r.status.startswith("Unconfirmed"):
                    r.status = ""
            self.results()
            self.notice.setText("Selection changed. Preview again.")
        self.refresh()

    def select(self, on: bool) -> None:
        self.grid.blockSignals(True)
        self.search.clear()
        for i in range(len(self.rows)):
            cell = self.grid.item(i, 0)
            assert cell
            cell.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.grid.blockSignals(False)
        self.changed()

    def filter(self) -> None:
        term = self.search.text().casefold().strip()
        for i, r in enumerate(self.rows):
            haystack = " ".join(
                [r.table, r.uid, r.data.get("number", ""), r.data.get("short_description", "")]
            )
            self.grid.setRowHidden(i, term not in haystack.casefold())

    def display(self) -> None:
        self.grid.blockSignals(True)
        self.grid.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            for j, value in enumerate(
                [
                    "",
                    r.table,
                    r.data.get("number", ""),
                    r.data.get("short_description", ""),
                    "",
                    r.uid,
                ]
            ):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                if j == 0:
                    cell.setCheckState(Qt.CheckState.Unchecked)
                self.grid.setItem(i, j, cell)
        self.grid.blockSignals(False)

    def results(self) -> None:
        self.grid.blockSignals(True)
        for i, r in enumerate(self.rows):
            cell = self.grid.item(i, 4)
            assert cell
            cell.setText(r.status)
            cell.setToolTip(r.status)
        self.grid.blockSignals(False)

    def start(self, action: str) -> None:
        if self.worker:
            return
        if action == "Load":
            self.reset()
        self.search.clear()
        rows = self.plan if action == "Migrate" else self.selected()
        if action == "Preview":
            if any(r.actual or r.status.startswith("Unconfirmed") for r in rows):
                self.notice.setText(
                    "Review previous inserts and reload before previewing these rows."
                )
                return
            for r in rows:
                r.status = ""
        self.plan = []
        self.worker = Worker(self.accounts, action, self.tables(), rows)
        self.worker.progress.connect(self.notice.setText)
        self.worker.finished.connect(self.finish)
        self.refresh()
        self.worker.start()

    def finish(self) -> None:
        w = self.worker
        assert w
        self.worker = None
        if w.error:
            msg = w.error
        elif w.action == "Load":
            self.rows = w.result
            self.display()
            msg = (
                "Select rows or all loaded records across every page."
                if self.rows
                else ("No visible records. Check the source data and account permissions.")
            )
        elif w.action == "Preview":
            self.plan = w.result
            existing = sum(r.status == "Already present" for r in w.rows)
            msg = (
                f"{len(self.plan)} ready   /   {existing} already present   /   "
                f"{len(w.rows) - len(self.plan) - existing} blocked. Only ready rows will move."
            )
        else:
            msg = f"Verified {len(w.rows)} created records on the target."
        if w.action == "Migrate":
            for r in w.rows:
                if r.status == "Ready":
                    r.status = "Not attempted"
            if w.error:
                msg += f"  Verified before stop: {sum(r.status == 'Verified' for r in w.rows)}."
        self.results()
        self.notice.setText(msg)
        self.refresh()
        w.deleteLater()

    def confirm(self) -> None:
        if not self.plan:
            return
        if (
            QMessageBox.question(
                self,
                "Confirm target inserts",
                f"Create {len(self.plan)} records on {self.accounts[1][0]}?\n\n"
                f"Attachments selected for upload: {sum(r.table == ATT for r in self.plan)}. "
                "Uploaded files receive new attachment IDs. Target automation may run. "
                "If ServiceNow changes ITSM IDs or fields, the job stops. Created records remain. "
                "There is no automatic rollback. Test one disposable record first.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.start("Migrate")

    def stop(self) -> None:
        if self.worker:
            self.worker.requestInterruption()
            self.notice.setText("Stopping after the current request...")

    def done(self, result: int) -> None:
        if self.worker:
            self.stop()
            return
        super().done(result)

    def download(self) -> None:
        name, _ = QFileDialog.getSaveFileName(self, "Save results", "migration.csv", "CSV (*.csv)")
        if not name:
            return
        try:
            with Path(name).open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["Table", "Source ID", "Created ID", "Result"])
                for r in self.rows:
                    if r.status:
                        writer.writerow([r.table, r.uid, r.actual, r.status])
            self.notice.setText("Results saved.")
        except OSError:
            self.notice.setText("Could not save the report.")
