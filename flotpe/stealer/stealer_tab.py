"""Stealer tab (Qt) for FL: OTPE — steal teams & leagues from WEPES or another FL/PES21 into FL 2027."""

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.pesdb import POS_NAMES
from . import steal


class WholeLeagueDialog(QDialog):
    """Map every team of a source league to a target FL 2027 club and steal them in batch."""

    def __init__(self, parent, source: steal.StealSource, session, league_name: str):
        super().__init__(parent)
        self.setWindowTitle(f"Steal Whole League — {league_name}")
        self.resize(840, 560)
        self.source = source
        self.session = session
        self.src_teams = sorted(
            [t for t in source.teams.values() if t.league == league_name],
            key=lambda t: t.name.lower(),
        )
        self.dst_teams = sorted(session.db.teams.values(), key=lambda t: t.name.lower())
        dst_by_norm = {steal._norm(t.name): t.team_id for t in self.dst_teams}

        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"Map source teams in '{league_name}' to Football Life 2027 clubs:"))
        self.table = QTableWidget(len(self.src_teams), 3)
        self.table.setHorizontalHeaderLabels(["Source team", "Players", "Target FL 2027 team"])
        self.table.verticalHeader().setVisible(False)
        self.combos: list[QComboBox] = []

        for r, st in enumerate(self.src_teams):
            self.table.setItem(r, 0, QTableWidgetItem(st.name))
            self.table.setItem(r, 1, QTableWidgetItem(str(len(st.players))))
            cb = QComboBox()
            cb.addItem("-- Skip --", None)
            match_idx = 0
            norm_s = steal._norm(st.name)
            matched_tid = dst_by_norm.get(norm_s)
            for i, dt in enumerate(self.dst_teams, start=1):
                cb.addItem(f"{dt.name} ({dt.team_id})", dt.team_id)
                if matched_tid == dt.team_id:
                    match_idx = i
            cb.setCurrentIndex(match_idx)
            self.combos.append(cb)
            self.table.setCellWidget(r, 2, cb)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(2, 320)
        v.addWidget(self.table, 1)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Steal mapped teams")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def mappings(self) -> list[tuple[steal.SourceTeam, int]]:
        out = []
        for st, cb in zip(self.src_teams, self.combos):
            tid = cb.currentData()
            if tid is not None:
                out.append((st, int(tid)))
        return out


class StealerTab(QWidget):
    """Port of PES 13: OTPE Stealer tab targeting SP Football Life 2027."""

    def __init__(self, main_win):
        super().__init__()
        self.win = main_win
        self.source: steal.StealSource | None = None
        self.plan: steal.StealPlan | None = None

        src_row = QHBoxLayout()
        self.src_kind = QComboBox()
        self.src_kind.addItems([
            "GigaPack / FL Mod Studio World Pack (.zip)...",
            "WEPES Option File (.ted/.png)...",
            "Other FL / PES 2021 folder...",
            "Unpacked pesdb tables...",
        ])
        self.src_path = QLineEdit(readOnly=True, placeholderText="Choose a GigaPack .zip, WEPES folder, another FL/PES 2021 install, or pesdb tables")
        b_load = QPushButton("Browse & Load...")
        b_load.clicked.connect(self.browse_source)
        src_row.addWidget(QLabel("Steal from"))
        src_row.addWidget(self.src_kind)
        src_row.addWidget(self.src_path, 1)
        src_row.addWidget(b_load)

        # Left: source teams
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("Source team"))
        self.league_cb = QComboBox()
        self.league_cb.currentIndexChanged.connect(self.fill_source_teams)
        self.src_filter = QLineEdit(placeholderText="Filter source teams...")
        self.src_filter.textChanged.connect(self.fill_source_teams)
        self.src_list = QListWidget()
        self.src_list.currentItemChanged.connect(self.on_source_chosen)
        b_whole = QPushButton("STEAL WHOLE LEAGUE...")
        b_whole.setStyleSheet("font-weight:bold; padding:8px;")
        b_whole.clicked.connect(self.steal_whole_league)
        lv.addWidget(self.league_cb)
        lv.addWidget(self.src_filter)
        lv.addWidget(self.src_list, 1)
        lv.addWidget(b_whole)

        # Middle: squad plan & controls
        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Slot", "Role", "Source player", "No.", "Age", "Ovr", "Target in FL 2027"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        mv.addWidget(self.table, 1)

        self.cb_keep = QCheckBox("Keep existing FL 2027 players (preserves faces & callnames)")
        self.cb_keep.setChecked(True)
        self.cb_stats = QCheckBox("Update their abilities & positions")
        self.cb_stats.setChecked(True)
        self.cb_rename = QCheckBox("Rename target FL 2027 team")
        self.cb_emblem = QCheckBox("Steal emblem (livecpk\\FLOTPE)")
        self.cb_emblem.setChecked(True)
        self.cb_kits = QCheckBox("Steal kits (Sider content\\kits\\FLOTPE)")
        self.cb_kits.setChecked(True)
        for c in (self.cb_keep, self.cb_stats, self.cb_rename):
            c.toggled.connect(self.rebuild_plan)

        b_steal = QPushButton("STEAL SQUAD")
        b_steal.setMinimumHeight(58)
        b_steal.setMinimumWidth(220)
        f = QFont()
        f.setPointSize(14)
        f.setBold(True)
        b_steal.setFont(f)
        b_steal.setStyleSheet(
            "QPushButton{background:#c62828;color:white;border-radius:8px;padding:8px 20px}"
            "QPushButton:hover{background:#e53935}"
        )
        b_steal.clicked.connect(self.do_steal)

        opts = QHBoxLayout()
        c1, c2 = QVBoxLayout(), QVBoxLayout()
        for c in (self.cb_keep, self.cb_stats, self.cb_rename):
            c1.addWidget(c)
        for c in (self.cb_emblem, self.cb_kits):
            c2.addWidget(c)
        opts.addLayout(c1)
        opts.addLayout(c2)
        opts.addStretch(1)
        opts.addWidget(b_steal)
        mv.addLayout(opts)

        self.report = QPlainTextEdit(readOnly=True)
        self.report.setMaximumHeight(130)
        mv.addWidget(self.report)

        # Right: target FL 2027 teams
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(QLabel("Target FL 2027 team"))
        self.dst_filter = QLineEdit(placeholderText="Filter FL 2027 teams...")
        self.dst_filter.textChanged.connect(self.fill_target_teams)
        self.dst_list = QListWidget()
        self.dst_list.currentItemChanged.connect(self.rebuild_plan)
        rv.addWidget(self.dst_filter)
        rv.addWidget(self.dst_list, 1)

        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(mid)
        sp.addWidget(right)
        sp.setSizes([250, 760, 250])

        root = QVBoxLayout(self)
        root.addLayout(src_row)
        root.addWidget(sp, 1)

    def on_session_loaded(self) -> None:
        self.fill_target_teams()

    def browse_source(self) -> None:
        idx = self.src_kind.currentIndex()
        if idx == 0:
            path, _ = QFileDialog.getOpenFileName(
                self, "Select GigaPack / FL Mod Studio World Pack (.zip)", "", "World Pack ZIP (*.zip)"
            )
            if not path:
                return
            kind = "zip_world"
        else:
            path = QFileDialog.getExistingDirectory(self, "Select Source Folder")
            if not path:
                return
            kind = "wepes" if idx == 1 else ("game" if idx == 2 else "tables")
            if kind == "wepes" and not steal.has_teds(path):
                kind = steal.detect_source_kind(path)
        try:
            self.win.set_status(f"Loading {kind} source from {path}...")
            self.source = steal.StealSource(kind, path)
            self.src_path.setText(path)
            self.league_cb.blockSignals(True)
            self.league_cb.clear()
            self.league_cb.addItem("All leagues")
            self.league_cb.addItems(self.source.leagues)
            self.league_cb.blockSignals(False)
            self.fill_source_teams()
            self.win.set_status(
                f"Loaded {len(self.source.teams)} teams across {len(self.source.leagues)} leagues from {os.path.basename(path)}."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Source load error", str(exc))

    def fill_source_teams(self) -> None:
        self.src_list.clear()
        if not self.source:
            return
        lg = self.league_cb.currentText()
        q = self.src_filter.text().strip().lower()
        for t in sorted(self.source.teams.values(), key=lambda x: x.name.lower()):
            if lg and lg != "All leagues" and t.league != lg:
                continue
            if q and q not in t.name.lower() and q not in str(t.tid):
                continue
            it = QListWidgetItem(f"{t.name} ({len(t.players)})")
            it.setData(Qt.UserRole, t.tid)
            self.src_list.addItem(it)

    def fill_target_teams(self) -> None:
        self.dst_list.clear()
        sess = self.win.session
        if not sess:
            return
        q = self.dst_filter.text().strip().lower()
        for t in sorted(sess.db.teams.values(), key=lambda x: x.name.lower()):
            if q and q not in t.name.lower() and q not in str(t.team_id):
                continue
            it = QListWidgetItem(f"{t.name} ({t.team_id})")
            it.setData(Qt.UserRole, t.team_id)
            self.dst_list.addItem(it)

    def on_source_chosen(self) -> None:
        it = self.src_list.currentItem()
        if not it or not self.source or not self.win.session:
            return
        st = self.source.teams.get(it.data(Qt.UserRole))
        if st:
            norm = steal._norm(st.name)
            for i in range(self.dst_list.count()):
                dit = self.dst_list.item(i)
                tid = dit.data(Qt.UserRole)
                dt = self.win.session.db.teams.get(tid)
                if dt and steal._norm(dt.name) == norm:
                    self.dst_list.setCurrentRow(i)
                    break
        self.rebuild_plan()

    def rebuild_plan(self) -> None:
        self.table.setRowCount(0)
        self.plan = None
        if not self.source or not self.win.session:
            return
        sit = self.src_list.currentItem()
        dit = self.dst_list.currentItem()
        if not sit or not dit:
            return
        st = self.source.teams.get(sit.data(Qt.UserRole))
        dst_tid = dit.data(Qt.UserRole)
        if not st or dst_tid is None:
            return
        self.plan = steal.build_plan(st, self.win.session, dst_tid, keep_existing=self.cb_keep.isChecked())
        self.table.setRowCount(len(self.plan.rows))
        for r, row in enumerate(self.plan.rows):
            vals = [
                str(row.slot),
                row.role,
                row.src_player.name,
                str(row.shirt_num),
                str(row.src_player.age),
                str(row.src_player.ovr),
                f"[{row.action}] {row.target_name}",
            ]
            for c, val in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(val))
        self.table.resizeColumnsToContents()

    def do_steal(self) -> None:
        if not self.plan or not self.source or not self.win.session:
            QMessageBox.information(self, "Stealer", "Load a source and select both source and target teams first.")
            return
        try:
            lines = steal.apply_plan(
                self.plan,
                self.source,
                self.win.session,
                update_existing_stats=self.cb_stats.isChecked(),
                rename_team=self.cb_rename.isChecked(),
                steal_emblem=self.cb_emblem.isChecked(),
                steal_kits=self.cb_kits.isChecked(),
                save_now=True,
            )
            self.report.setPlainText("\n".join(lines))
            self.win.set_status(f"Stolen {self.plan.src_team.name} -> {self.plan.dst_name}.")
        except Exception as exc:
            QMessageBox.critical(self, "Steal error", str(exc))

    def steal_whole_league(self) -> None:
        if not self.source or not self.win.session:
            return
        lg = self.league_cb.currentText()
        if not lg or lg == "All leagues":
            QMessageBox.information(self, "Whole League", "Select a specific source league first.")
            return
        dlg = WholeLeagueDialog(self, self.source, self.win.session, lg)
        if dlg.exec() != QDialog.Accepted:
            return
        claimed: set[int] = set()
        logs: list[str] = []
        for st, dst_tid in dlg.mappings():
            plan = steal.build_plan(st, self.win.session, dst_tid, keep_existing=self.cb_keep.isChecked(), claimed_pids=claimed)
            for row in plan.rows:
                if row.target_pid is not None:
                    claimed.add(row.target_pid)
            res = steal.apply_plan(
                plan,
                self.source,
                self.win.session,
                update_existing_stats=self.cb_stats.isChecked(),
                rename_team=self.cb_rename.isChecked(),
                steal_emblem=self.cb_emblem.isChecked(),
                steal_kits=self.cb_kits.isChecked(),
                save_now=False,
            )
            logs.append(f"=== {st.name} -> {dst_tid} ===")
            logs.extend(res)
        saved = self.win.session.save()
        logs.append(f"Batch complete. Saved {len(saved)} file(s).")
        self.report.setPlainText("\n".join(logs))
        self.win.set_status(f"Whole league '{lg}' stolen into FL 2027.")
