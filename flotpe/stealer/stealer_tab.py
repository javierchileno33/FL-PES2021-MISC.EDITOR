"""Stealer tab (Qt) for EZ MISC. EDITOR — steal teams & leagues from WEPES or another FL/PES21 into FL 2027."""

import os

from PIL import Image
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

from ..searchable import make_searchable
from ..core.pesdb import POS_NAMES
from . import steal


class WholeLeagueDialog(QDialog):
    """Replace an entire FL 2027 league (or create a new league) with a source league, renaming & stealing logo."""

    def __init__(self, parent, source: steal.StealSource, session, league_name: str):
        super().__init__(parent)
        self.setWindowTitle(f"Steal Whole League — {league_name}")
        self.resize(900, 640)
        self.source = source
        self.session = session
        self.league_name = league_name
        self.custom_logo: Image.Image | None = None
        self.src_teams = sorted(
            [t for t in source.teams.values() if t.league == league_name],
            key=lambda t: t.name.lower(),
        )
        self.dst_teams = sorted(session.db.teams.values(), key=lambda t: t.name.lower())

        v = QVBoxLayout(self)

        # Target FL 2027 league selector (replace existing league OR create brand-new league)
        lg_row = QHBoxLayout()
        lg_row.addWidget(QLabel("Target FL 2027 league:"))
        self.target_league_cb = make_searchable(QComboBox())
        fl_leagues = [
            (cid, c.display_name("es") or c.display_name("en") or c.code, session.db.comp_teams.get(cid, []))
            for cid, c in session.db.competitions.items()
            if c.is_league and session.db.comp_teams.get(cid)
        ]
        fl_leagues.sort(key=lambda x: x[1].lower())
        match_lg_idx = 0
        norm_src_lg = steal._norm(league_name)
        for i, (cid, lname, tids) in enumerate(fl_leagues):
            self.target_league_cb.addItem(f"Replace: {lname} ({len(tids)} clubs, ID {cid})", cid)
            if steal._norm(lname) == norm_src_lg:
                match_lg_idx = i
        self.target_league_cb.addItem("+ Create NEW league in FL 2027 (creates new clubs)", steal.CREATE_NEW_LEAGUE)
        self.target_league_cb.setCurrentIndex(match_lg_idx)
        self.target_league_cb.currentIndexChanged.connect(self._auto_map_to_target_league)
        lg_row.addWidget(self.target_league_cb, 1)
        v.addLayout(lg_row)

        # League rename & logo controls
        opt_row = QHBoxLayout()
        self.cb_rename_lg = QCheckBox("Rename target league:")
        self.cb_rename_lg.setChecked(True)
        self.ed_lg_name = QLineEdit(league_name)
        self.cb_lg_logo = QCheckBox("Steal league logo (emblemLc)")
        self.cb_lg_logo.setChecked(True)
        b_logo = QPushButton("Custom Logo PNG...")
        b_logo.clicked.connect(self._pick_custom_logo)
        opt_row.addWidget(self.cb_rename_lg)
        opt_row.addWidget(self.ed_lg_name, 1)
        opt_row.addWidget(self.cb_lg_logo)
        opt_row.addWidget(b_logo)
        v.addLayout(opt_row)

        club_opt_row = QHBoxLayout()
        self.cb_rename_clubs = QCheckBox("Rename replaced clubs")
        self.cb_rename_clubs.setChecked(True)
        self.cb_emblems = QCheckBox("Steal club emblems")
        self.cb_emblems.setChecked(True)
        self.cb_kits = QCheckBox("Steal club kits")
        self.cb_kits.setChecked(True)
        club_opt_row.addWidget(self.cb_rename_clubs)
        club_opt_row.addWidget(self.cb_emblems)
        club_opt_row.addWidget(self.cb_kits)
        club_opt_row.addStretch(1)
        v.addLayout(club_opt_row)

        self.table = QTableWidget(len(self.src_teams), 3)
        self.table.setHorizontalHeaderLabels(["Source club", "Players", "Target FL 2027 slot / club"])
        self.table.verticalHeader().setVisible(False)
        self.combos: list[QComboBox] = []

        for r, st in enumerate(self.src_teams):
            self.table.setItem(r, 0, QTableWidgetItem(st.name))
            self.table.setItem(r, 1, QTableWidgetItem(str(len(st.players))))
            cb = QComboBox()
            cb.addItem("-- Skip --", None)
            cb.addItem("+ Create NEW club in target league", steal.CREATE_NEW_TEAM)
            for dt in self.dst_teams:
                cb.addItem(f"{dt.name} ({dt.team_id})", dt.team_id)
            self.combos.append(cb)
            self.table.setCellWidget(r, 2, cb)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(2, 360)
        v.addWidget(self.table, 1)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("REPLACE / STEAL WHOLE LEAGUE")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

        self._auto_map_to_target_league()

    def _pick_custom_logo(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Select League Logo PNG", "", "Images (*.png *.webp *.jpg)")
        if p:
            self.custom_logo = Image.open(p).convert("RGBA")
            self.cb_lg_logo.setChecked(True)

    def _select_combo_data(self, cb: QComboBox, val) -> None:
        for i in range(cb.count()):
            if cb.itemData(i) == val:
                cb.setCurrentIndex(i)
                return

    def _auto_map_to_target_league(self) -> None:
        target_cid = self.target_league_cb.currentData()
        if target_cid == steal.CREATE_NEW_LEAGUE:
            for cb in self.combos:
                self._select_combo_data(cb, steal.CREATE_NEW_TEAM)
            return

        league_tids = [
            tid for tid in self.session.db.comp_teams.get(int(target_cid), [])
            if tid in self.session.db.teams
        ]
        by_norm = {steal._norm(self.session.db.teams[tid].name): tid for tid in league_tids}
        used: set[int] = set()
        assigned: dict[int, int] = {}

        # 1. Exact name matches inside the target league first
        for idx, st in enumerate(self.src_teams):
            mtid = by_norm.get(steal._norm(st.name))
            if mtid is not None and mtid not in used:
                assigned[idx] = mtid
                used.add(mtid)

        # 2. Fill remaining clubs of the target league slot-by-slot
        rem_tids = [tid for tid in league_tids if tid not in used]
        ri = 0
        for idx, cb in enumerate(self.combos):
            if idx in assigned:
                self._select_combo_data(cb, assigned[idx])
            elif ri < len(rem_tids):
                self._select_combo_data(cb, rem_tids[ri])
                ri += 1
            else:
                self._select_combo_data(cb, steal.CREATE_NEW_TEAM)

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
        self.league_cb = make_searchable(QComboBox())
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
        try:
            logs = steal.steal_whole_league(
                self.source,
                self.win.session,
                lg,
                int(dlg.target_league_cb.currentData()),
                dlg.mappings(),
                new_league_name=dlg.ed_lg_name.text().strip(),
                rename_league=dlg.cb_rename_lg.isChecked(),
                steal_league_logo=dlg.cb_lg_logo.isChecked(),
                custom_league_logo=dlg.custom_logo,
                keep_existing=self.cb_keep.isChecked(),
                update_existing_stats=self.cb_stats.isChecked(),
                rename_teams=dlg.cb_rename_clubs.isChecked(),
                steal_emblems=dlg.cb_emblems.isChecked(),
                steal_kits=dlg.cb_kits.isChecked(),
                save_now=True,
            )
            self.report.setPlainText("\n".join(logs))
            self.fill_target_teams()
            self.win.set_status(f"Whole league '{lg}' stolen into FL 2027.")
        except Exception as exc:
            QMessageBox.critical(self, "Steal Whole League Error", str(exc))
