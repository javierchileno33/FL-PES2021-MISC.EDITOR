"""Adboards tab: browse available LED adboards (game + Sider packs + KitLab) and assign them to competitions or home clubs."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core import adboards as ab
from ..core.session import CACHE_DIR, sider_dir_for
from ..searchable import make_searchable

COMP_COLS = ["Competition", "comp_id", "Adboard", "Status"]
TEAM_COLS = ["Club (home)", "team_id", "Adboard", "Status"]
PAT_COLS = ["Pattern", "Source", "Used by"]
ALL_LEAGUES = -1


class AdboardsTab(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.data: ab.AdboardData | None = None
        self.dirty = False
        self.target_ids: list[int] = []
        self.pat_names: list[str] = []

        v = QVBoxLayout(self)
        info = QLabel(
            "Assign LED adboards (bill patterns) from Data\\dt90_x64.cpk and Sider livecpk packs to any "
            "competition (comp_id) or club (home team). Select a competition or club on the left, pick a "
            "pattern on the right and click Assign (or double-click). Changes are written safely to "
            "livecpk\\FLOTPE\\common\\bg\\model\\bg\\bill\\config\\config.xml with Save adboards or Save All."
        )
        info.setWordWrap(True)
        v.addWidget(info)

        top = QHBoxLayout()
        top.addWidget(QLabel("Assign to:"))
        self.mode = QComboBox()
        self.mode.addItem("Competitions (comp_id)", "comp")
        self.mode.addItem("Clubs — home team (team_id)", "team")
        self.mode.currentIndexChanged.connect(self._mode_changed)
        top.addWidget(self.mode)

        self.league_lbl = QLabel("League:")
        self.league = make_searchable(QComboBox())
        self.league.setMinimumWidth(230)
        self.league.currentIndexChanged.connect(self.fill_targets)
        top.addWidget(self.league_lbl)
        top.addWidget(self.league)

        self.tq = QLineEdit()
        self.tq.setPlaceholderText("Filter by name, code or id...")
        self.tq.textChanged.connect(self.fill_targets)
        top.addWidget(self.tq, 1)

        self.only_mod = QCheckBox("Only modified")
        self.only_mod.toggled.connect(self.fill_targets)
        top.addWidget(self.only_mod)
        v.addLayout(top)

        split = QSplitter(Qt.Horizontal)

        # Left side: competitions or clubs
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.ttable = self._table(COMP_COLS)
        self.ttable.setColumnWidth(0, 260)
        self.ttable.setColumnWidth(1, 75)
        self.ttable.setColumnWidth(2, 200)
        lv.addWidget(self.ttable, 1)

        lb = QHBoxLayout()
        self.b_comp_fallback = QPushButton("Use competition's adboard")
        self.b_comp_fallback.setToolTip("For a club: remove any club-specific adboard rule so it uses its competition's adboard.")
        self.b_comp_fallback.clicked.connect(self.set_team_generic)
        self.b_restore = QPushButton("Restore original")
        self.b_restore.setToolTip("Undo our FLOTPE override for the selected competition or club.")
        self.b_restore.clicked.connect(self.restore_selected)
        self.b_save = QPushButton("Save adboards")
        self.b_save.clicked.connect(self.save)
        for b in (self.b_comp_fallback, self.b_restore, self.b_save):
            lb.addWidget(b)
        lv.addLayout(lb)
        split.addWidget(left)

        # Right side: available patterns + optional preview
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.pq = QLineEdit()
        self.pq.setPlaceholderText("Filter patterns (e.g. premier, libertadores, global, pack)...")
        self.pq.textChanged.connect(self.fill_patterns)
        self.pq.returnPressed.connect(self.assign_selected)
        rv.addWidget(self.pq)

        self.ptable = self._table(PAT_COLS)
        self.ptable.setColumnWidth(0, 210)
        self.ptable.setColumnWidth(1, 70)
        self.ptable.cellDoubleClicked.connect(lambda *_: self.assign_selected())
        rv.addWidget(self.ptable, 1)

        self.preview_lbl = QLabel("Select a pattern and click Preview (requires ffmpeg) to inspect its LED strip.")
        self.preview_lbl.setAlignment(Qt.AlignCenter)
        self.preview_lbl.setMinimumHeight(82)
        self.preview_lbl.setMaximumHeight(110)
        self.preview_lbl.setStyleSheet("QLabel{background:#181a20;color:#9aa3b2;border:1px solid #2b303b;border-radius:4px;padding:4px}")
        rv.addWidget(self.preview_lbl)

        rb = QHBoxLayout()
        self.b_preview = QPushButton("Preview frame")
        self.b_preview.clicked.connect(self.preview_selected)
        self.b_assign = QPushButton("← Assign to selected")
        self.b_assign.clicked.connect(self.assign_selected)
        self.count_lbl = QLabel("")
        rb.addWidget(self.b_preview)
        rb.addWidget(self.b_assign)
        rb.addWidget(self.count_lbl, 1)
        rv.addLayout(rb)
        split.addWidget(right)
        split.setSizes([720, 480])
        v.addWidget(split, 1)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(95)
        v.addWidget(self.log)

        self._mode_changed()

    @staticmethod
    def _table(cols: list[str]) -> QTableWidget:
        t = QTableWidget(0, len(cols))
        t.setHorizontalHeaderLabels(cols)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.horizontalHeader().setStretchLastSection(True)
        t.verticalHeader().setVisible(False)
        return t

    def _log(self, msg: str) -> None:
        self.log.append(msg)

    def _is_team_mode(self) -> bool:
        return self.mode.currentData() == "team"

    def _mode_changed(self) -> None:
        team_mode = self._is_team_mode()
        self.league_lbl.setVisible(team_mode)
        self.league.setVisible(team_mode)
        self.b_comp_fallback.setVisible(team_mode)
        self.ttable.setHorizontalHeaderLabels(TEAM_COLS if team_mode else COMP_COLS)
        self.fill_targets()

    def _update_save_btn(self) -> None:
        self.b_save.setText("Save adboards *" if self.dirty else "Save adboards")

    def on_session_loaded(self) -> None:
        s = self.main.session
        self.dirty = False
        self._update_save_btn()
        self.log.clear()
        if not s:
            self.data = None
            self.fill_targets()
            self.fill_patterns()
            return

        # Populate league filter
        self.league.blockSignals(True)
        self.league.clear()
        self.league.addItem("All clubs", ALL_LEAGUES)
        leagues = sorted(
            [(cid, c.name or c.code) for cid, c in s.db.competitions.items() if s.db.comp_teams.get(cid)],
            key=lambda x: x[1].lower(),
        )
        for cid, name in leagues:
            self.league.addItem(f"{name} ({cid})", cid)
        self.league.blockSignals(False)

        sider = sider_dir_for(s.game_dir)
        try:
            self.data = ab.load_adboards(s.game_dir, sider)
            n_game = sum(1 for p in self.data.patterns.values() if p.source == "game")
            n_pack = sum(1 for p in self.data.patterns.values() if p.source == "pack")
            n_kl = sum(1 for p in self.data.patterns.values() if p.source == "kitlab")
            self._log(
                f"Loaded {len(self.data.patterns)} adboard patterns "
                f"(game: {n_game}, pack: {n_pack}, KitLab: {n_kl}) · base config: {self.data.config_source or 'not found'}."
            )
            if self.data.own_comps or self.data.own_teams or self.data.generic_teams:
                self._log(
                    f"Active FLOTPE overrides: {len(self.data.own_comps)} competition(s), "
                    f"{len(self.data.own_teams)} club(s), {len(self.data.generic_teams)} club(s) set to competition default."
                )
        except Exception as exc:
            self.data = None
            self._log(f"Error loading adboards: {exc}")

        self.fill_targets()
        self.fill_patterns()

    def _describe_pattern_usage(self, pat: ab.AbPattern) -> str:
        s = self.main.session
        if not pat.conds:
            return "(unused in base config)"
        names: list[str] = []
        for c in pat.conds[:4]:
            if c.hometeamid >= 0:
                t = s.db.teams.get(c.hometeamid) if s else None
                names.append(t.name if t else f"team #{c.hometeamid}")
            elif c.compeid >= 0:
                comp = s.db.competitions.get(c.compeid) if s else None
                names.append((comp.name or comp.code) if comp else f"comp #{c.compeid}")
            else:
                names.append("Global fallback")
        if len(pat.conds) > 4:
            names.append(f"+{len(pat.conds) - 4}")
        return ", ".join(names)

    def fill_targets(self) -> None:
        self.ttable.setRowCount(0)
        self.target_ids = []
        s = self.main.session
        if not s or not self.data:
            return

        q = self.tq.text().strip().lower()
        only_m = self.only_mod.isChecked()
        rows: list[tuple[int, str, str, str, bool]] = []

        if not self._is_team_mode():
            for cid, comp in sorted(s.db.competitions.items(), key=lambda kv: (kv[1].name or kv[1].code).lower()):
                label = comp.name or comp.code or f"Competition #{cid}"
                if comp.code and comp.code != label:
                    display = f"{label} ({comp.code})"
                else:
                    display = label
                eff = self.data.effective_comp(cid)
                is_own = cid in self.data.own_comps
                if only_m and not is_own:
                    continue
                if q and q not in display.lower() and q != str(cid) and q not in eff.lower():
                    continue
                status = "Modified (FLOTPE)" if is_own else ("Base rule" if eff else "Default (p_global)")
                rows.append((cid, display, eff or "(p_global)", status, is_own))
        else:
            lid = self.league.currentData()
            if lid is not None and lid != ALL_LEAGUES:
                tids = list(s.db.comp_teams.get(lid, ()))
            else:
                tids = sorted(s.db.teams.keys(), key=lambda tid: s.db.teams[tid].name.lower())
            for tid in tids:
                t = s.db.teams.get(tid)
                if not t:
                    continue
                eff = self.data.effective_team(tid)
                is_own = tid in self.data.own_teams
                is_gen = tid in self.data.generic_teams
                if only_m and not (is_own or is_gen):
                    continue
                if q and q not in t.name.lower() and q != str(tid) and q not in eff.lower():
                    continue
                if is_own:
                    status = "Modified (FLOTPE)"
                    shown = eff
                elif is_gen:
                    status = "Competition default (FLOTPE)"
                    shown = "(competition's adboard)"
                elif eff:
                    status = "Base club rule"
                    shown = eff
                else:
                    status = "Uses competition's adboard"
                    shown = "(competition's adboard)"
                rows.append((tid, t.name, shown, status, is_own or is_gen))

        self.ttable.setRowCount(len(rows))
        for r, (oid, name, ad_name, status, changed) in enumerate(rows):
            self.target_ids.append(oid)
            items = [
                QTableWidgetItem(name),
                QTableWidgetItem(str(oid)),
                QTableWidgetItem(ad_name),
                QTableWidgetItem(status),
            ]
            for c, it in enumerate(items):
                if changed:
                    it.setForeground(QColor("#22c55e"))
                self.ttable.setItem(r, c, it)

    def fill_patterns(self) -> None:
        self.ptable.setRowCount(0)
        self.pat_names = []
        if not self.data:
            self.count_lbl.setText("")
            return
        q = self.pq.text().strip().lower()
        rows: list[tuple[str, str, str]] = []
        for name, pat in self.data.patterns.items():
            usage = self._describe_pattern_usage(pat)
            if q and q not in name.lower() and q not in pat.source.lower() and q not in usage.lower():
                continue
            rows.append((name, pat.source, usage))

        self.ptable.setRowCount(len(rows))
        for r, (name, src, usage) in enumerate(rows):
            self.pat_names.append(name)
            self.ptable.setItem(r, 0, QTableWidgetItem(name))
            self.ptable.setItem(r, 1, QTableWidgetItem(src))
            self.ptable.setItem(r, 2, QTableWidgetItem(usage))
        self.count_lbl.setText(f"{len(rows)} pattern(s)")

    def _selected_target(self) -> int | None:
        r = self.ttable.currentRow()
        if 0 <= r < len(self.target_ids):
            return self.target_ids[r]
        return None

    def _selected_pattern(self) -> str | None:
        r = self.ptable.currentRow()
        if 0 <= r < len(self.pat_names):
            return self.pat_names[r]
        return None

    def assign_selected(self) -> None:
        if not self.data:
            return
        oid = self._selected_target()
        pat = self._selected_pattern()
        if oid is None or not pat:
            QMessageBox.information(self, "Adboards", "Select a competition/club on the left and a pattern on the right.")
            return
        if self._is_team_mode():
            self.data.generic_teams.discard(oid)
            self.data.own_teams[oid] = pat
            self._log(f"Club #{oid} -> {pat} (unsaved)")
        else:
            self.data.own_comps[oid] = pat
            self._log(f"Competition #{oid} -> {pat} (unsaved)")
        self.dirty = True
        self._update_save_btn()
        cur = self.ttable.currentRow()
        self.fill_targets()
        if 0 <= cur < self.ttable.rowCount():
            self.ttable.selectRow(cur)

    def set_team_generic(self) -> None:
        if not self.data or not self._is_team_mode():
            return
        tid = self._selected_target()
        if tid is None:
            return
        self.data.own_teams.pop(tid, None)
        if tid in self.data.base_teams:
            self.data.generic_teams.add(tid)
            self._log(f"Club #{tid} -> competition's adboard (base club rule suppressed, unsaved)")
        else:
            self.data.generic_teams.discard(tid)
            self._log(f"Club #{tid} -> competition's adboard (unsaved)")
        self.dirty = True
        self._update_save_btn()
        cur = self.ttable.currentRow()
        self.fill_targets()
        if 0 <= cur < self.ttable.rowCount():
            self.ttable.selectRow(cur)

    def restore_selected(self) -> None:
        if not self.data:
            return
        oid = self._selected_target()
        if oid is None:
            return
        if self._is_team_mode():
            changed = (oid in self.data.own_teams) or (oid in self.data.generic_teams)
            self.data.own_teams.pop(oid, None)
            self.data.generic_teams.discard(oid)
        else:
            changed = oid in self.data.own_comps
            self.data.own_comps.pop(oid, None)
        if not changed:
            return
        self._log(f"Restored original adboard for #{oid} (unsaved)")
        self.dirty = True
        self._update_save_btn()
        cur = self.ttable.currentRow()
        self.fill_targets()
        if 0 <= cur < self.ttable.rowCount():
            self.ttable.selectRow(cur)

    def preview_selected(self) -> None:
        s = self.main.session
        pat = self._selected_pattern()
        if not s or not pat:
            return
        if not ab.find_ffmpeg():
            self.preview_lbl.setText("ffmpeg not found (preview needs ffmpeg in PATH or KitCreatorData; assigning still works).")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            sider = sider_dir_for(s.game_dir)
            png = ab.extract_preview_png(s.game_dir, sider, pat, os.path.join(CACHE_DIR, "adboards"))
            if png and os.path.isfile(png):
                pm = QPixmap(png)
                if not pm.isNull():
                    scaled = pm.scaled(self.preview_lbl.width() - 10, self.preview_lbl.height() - 10, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    self.preview_lbl.setPixmap(scaled)
                    return
            self.preview_lbl.setText(f"Could not decode preview frame for {pat}.")
        finally:
            QApplication.restoreOverrideCursor()

    def save(self) -> bool:
        s = self.main.session
        if not s or not self.data:
            return False
        sider = sider_dir_for(s.game_dir)
        try:
            out = ab.save_adboards(sider, self.data)
            self.dirty = False
            self._update_save_btn()
            if out:
                self._log(f"Saved adboard rules to {out}")
                self.main.set_status("Saved adboard config.xml to livecpk\\FLOTPE.")
            else:
                self._log("Removed FLOTPE adboard config.xml (no overrides remaining).")
                self.main.set_status("Restored original adboard config.xml.")
            return True
        except Exception as exc:
            QMessageBox.critical(self, "Save Adboards Error", str(exc))
            return False
