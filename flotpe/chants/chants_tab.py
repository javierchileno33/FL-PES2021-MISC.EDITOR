"""Chants tab: see which chants (cánticos) each team's fans sing and give a team the chants of another."""

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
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

from ..core import callnames as cn
from ..core import chants as ch
from ..searchable import make_searchable

TCOLS = ["Team", "Id", "Chants", "Songs"]
SCOLS = ["Chants of", "Id", "Tag", "Songs"]
CCOLS = ["Song (cue)", "Length", "Audio"]
ALL_LEAGUES = -1


class ChantsTab(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.cl: ch.ChantList | None = None
        self.bank: ch.ChantBank | None = None
        self.dirty = False
        self.trows: list[int] = []
        self.srows: list[int] = []

        v = QVBoxLayout(self)
        info = QLabel(
            "The fans sing the chants of their team from Data\\dt44_all.cpk (ChantList.bin + CHANT.acb/awb). "
            "A team without chants only gets the generic crowd. Select a team on the left, type a team on the right to "
            "find chants (e.g. Boca, Colo Colo, 1256), press Play to hear them and Give (or double-click) to copy them "
            "to your team. Written to livecpk\\FLOTPE\\common\\sound\\match\\ChantList.bin with Save chants or Save All."
        )
        info.setWordWrap(True)
        v.addWidget(info)

        top = QHBoxLayout()
        top.addWidget(QLabel("League:"))
        self.league = make_searchable(QComboBox())
        self.league.setMinimumWidth(260)
        self.league.currentIndexChanged.connect(self.fill_teams)
        top.addWidget(self.league)
        self.tq = QLineEdit()
        self.tq.setPlaceholderText("Type a team name or id to filter")
        self.tq.textChanged.connect(self.fill_teams)
        top.addWidget(self.tq, 1)
        self.only_missing = QCheckBox("Only teams without chants")
        self.only_missing.toggled.connect(self.fill_teams)
        top.addWidget(self.only_missing)
        v.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.ttable = self._table(TCOLS)
        self.ttable.setColumnWidth(0, 230)
        self.ttable.setColumnWidth(2, 210)
        self.ttable.currentCellChanged.connect(self._team_selected)
        lv.addWidget(self.ttable, 1)
        lv.addWidget(QLabel("Songs of the selected team:"))
        self.ctable = self._table(CCOLS)
        self.ctable.setColumnWidth(0, 200)
        self.ctable.setMaximumHeight(190)
        self.ctable.cellDoubleClicked.connect(lambda *_: self.play_team_song())
        lv.addWidget(self.ctable)
        lb = QHBoxLayout()
        b_play = QPushButton("▶ Play song")
        b_play.clicked.connect(self.play_team_song)
        b_rm = QPushButton("Remove chants")
        b_rm.setToolTip("The team goes back to the generic crowd (no own chants).")
        b_rm.clicked.connect(self.remove)
        b_orig = QPushButton("Restore original")
        b_orig.setToolTip("Put back what the game's own ChantList.bin has for this team.")
        b_orig.clicked.connect(self.restore)
        self.b_save = QPushButton("Save chants")
        self.b_save.clicked.connect(self.save)
        for b in (b_play, b_rm, b_orig, self.b_save):
            lb.addWidget(b)
        lv.addLayout(lb)
        split.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.sq = QLineEdit()
        self.sq.setPlaceholderText("Type a team, tag or id to find chants (e.g. BOCA, COLO, 139)")
        self.sq.textChanged.connect(self.fill_sources)
        self.sq.returnPressed.connect(self.give)
        rv.addWidget(self.sq)
        self.stable = self._table(SCOLS)
        self.stable.setColumnWidth(0, 230)
        self.stable.cellDoubleClicked.connect(lambda *_: self.give())
        rv.addWidget(self.stable, 1)
        rb = QHBoxLayout()
        b_splay = QPushButton("▶ Play")
        b_splay.setToolTip("Play the first song of these chants.")
        b_splay.clicked.connect(self.play_source)
        b_give = QPushButton("← Give these chants to selected team")
        b_give.clicked.connect(self.give)
        rb.addWidget(b_splay)
        rb.addWidget(b_give)
        self.count_lbl = QLabel("")
        rb.addWidget(self.count_lbl, 1)
        rv.addLayout(rb)
        split.addWidget(right)
        split.setSizes([700, 500])
        v.addWidget(split, 1)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)
        v.addWidget(self.log)

    @staticmethod
    def _table(cols) -> QTableWidget:
        t = QTableWidget(0, len(cols))
        t.setHorizontalHeaderLabels(cols)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.horizontalHeader().setStretchLastSection(True)
        t.verticalHeader().setVisible(False)
        return t

    # --- names
    def team_name(self, tid: int) -> str:
        s = self.main.session
        t = s.db.teams.get(tid) if s else None
        if t:
            return t.name
        if tid == ch.GENERIC_TEAM:
            return "Generic songs"
        tc = self.cl.teams.get(tid) if self.cl else None
        return f"({tc.tag()})" if tc and tc.tag() else f"#{tid}"

    def songs(self, tc: ch.TeamChants) -> int:
        if not self.bank:
            return len(tc.slots)
        return sum(1 for c in tc.cue_names() if self.bank.has(c))

    def describe(self, tid: int) -> str:
        tc = self.cl.teams.get(tid) if self.cl else None
        if tc is None:
            return "none (generic crowd)"
        src = tc.source_team()
        if src is None or src == tid:
            return "own"
        return f"from {self.team_name(src)} [{src}]"

    # --- session
    def on_session_loaded(self) -> None:
        s = self.main.session
        self.cl, self.bank, self.dirty = None, None, False
        if s:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self.cl, self.bank, where = ch.load(s.game_dir, s.game_files.roots)
                mod = sum(1 for t, o in self.cl.original.items() if o not in (None, t))
                self.log.append(f"ChantList.bin from {where}: {len(self.cl.teams)} teams with chants"
                                + (f" ({mod} using another team's chants)" if mod else "")
                                + (f"; CHANT.acb: {len(self.bank.track)} songs." if self.bank else
                                   "; CHANT.acb not found (no preview)."))
            except Exception as exc:
                self.log.append(f"[ERROR] chants: {exc}")
            finally:
                QApplication.restoreOverrideCursor()
        self.league.blockSignals(True)
        self.league.clear()
        self.league.addItem("All teams", ALL_LEAGUES)
        if s:
            comps = [(c, s.db.competitions[c].display_name() if c in s.db.competitions else f"Competition {c}")
                     for c in s.db.comp_teams]
            for cid, nm in sorted(comps, key=lambda x: x[1].lower()):
                if s.db.comp_teams.get(cid):
                    self.league.addItem(f"{nm}  [{cid}]", cid)
        self.league.blockSignals(False)
        self.fill_teams()
        self.fill_sources()

    # --- left: teams
    def fill_teams(self, *_a) -> None:
        s = self.main.session
        self.trows = []
        self.ttable.setRowCount(0)
        if not s:
            return
        comp = self.league.currentData()
        ids = list(s.db.teams) if comp in (None, ALL_LEAGUES) else list(s.db.comp_teams.get(comp, []))
        q = cn.norm(self.tq.text())
        out = []
        for tid in ids:
            t = s.db.teams.get(tid)
            if not t:
                continue
            has = bool(self.cl and tid in self.cl.teams)
            if self.only_missing.isChecked() and has:
                continue
            if q and q not in cn.norm(f"{t.name} {t.short_name}") and q != str(tid):
                continue
            out.append((t.name.lower(), tid))
        out.sort()
        self.ttable.setRowCount(len(out))
        for r, (_k, tid) in enumerate(out):
            tc = self.cl.teams.get(tid) if self.cl else None
            vals = (self.team_name(tid), tid, self.describe(tid), self.songs(tc) if tc else 0)
            for c, val in enumerate(vals):
                it = QTableWidgetItem(str(val))
                if tc is None:
                    it.setForeground(QColor("#ff6b6b"))
                elif self.cl.original.get(tid) != tc.source_team():
                    it.setForeground(QColor("#4fc3f7"))
                self.ttable.setItem(r, c, it)
            self.trows.append(tid)
        self._team_selected()

    def _team(self) -> int | None:
        r = self.ttable.currentRow()
        return self.trows[r] if 0 <= r < len(self.trows) else None

    def _team_selected(self, *_a) -> None:
        tid = self._team()
        tc = self.cl.teams.get(tid) if self.cl and tid is not None else None
        cues = tc.cue_names() if tc else []
        self.ctable.setRowCount(len(cues))
        for r, cue in enumerate(cues):
            has = bool(self.bank and self.bank.has(cue))
            secs = self.bank.seconds.get(cue, 0) if self.bank else 0
            vals = (cue, f"{int(secs) // 60}:{int(secs) % 60:02d}" if secs else "", "✓" if has else "✗ none")
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if not has:
                    it.setForeground(QColor("#888888"))
                self.ctable.setItem(r, c, it)
        first = next((i for i, c in enumerate(cues) if self.bank and self.bank.has(c)), 0)
        if cues:
            self.ctable.selectRow(first)

    # --- right: chant sources
    def fill_sources(self, *_a) -> None:
        self.srows = []
        if not self.cl:
            self.stable.setRowCount(0)
            return
        q = cn.norm(self.sq.text())
        seen, out = set(), []
        for tid, tc in self.cl.teams.items():
            src = tc.source_team()
            key = src if src is not None else tid
            if key in seen:
                continue
            seen.add(key)
            nm = self.team_name(key) if src is not None else self.team_name(tid)
            text = cn.norm(f"{nm} {tc.tag()}")
            if q and q not in text and q != str(key):
                continue
            out.append(((q and not text.startswith(q)), nm.lower(), tid, key, nm, tc))
        out.sort(key=lambda x: x[:2])
        self.stable.setRowCount(len(out))
        for r, (_a1, _b, tid, key, nm, tc) in enumerate(out):
            for c, val in enumerate((nm, key, tc.tag(), self.songs(tc))):
                self.stable.setItem(r, c, QTableWidgetItem(str(val)))
            self.srows.append(tid)
        self.count_lbl.setText(f"{len(out)} chant sets")
        if out:
            self.stable.selectRow(0)

    def _source(self) -> int | None:
        r = self.stable.currentRow()
        return self.srows[r] if 0 <= r < len(self.srows) else None

    # --- edits
    def _changed(self, tid: int) -> None:
        self.dirty = True
        row = self.ttable.currentRow()
        self.fill_teams()
        if 0 <= row < self.ttable.rowCount():
            self.ttable.selectRow(row)
        self.fill_sources()

    def give(self) -> None:
        tid, src = self._team(), self._source()
        if not self.cl or tid is None or src is None:
            self.main.set_status("Select a team on the left and chants on the right.")
            return
        if tid == ch.GENERIC_TEAM:
            return
        self.cl.set_from(tid, src)
        tc = self.cl.teams[tid]
        self.log.append(f"{self.team_name(tid)} [{tid}] now sings the chants of "
                        f"{self.team_name(tc.source_team() or src)} ({self.songs(tc)} songs). Press Save chants or Save All.")
        self._changed(tid)

    def remove(self) -> None:
        tid = self._team()
        if not self.cl or tid is None or tid not in self.cl.teams or tid == ch.GENERIC_TEAM:
            return
        self.cl.remove(tid)
        self.log.append(f"{self.team_name(tid)} [{tid}]: chants removed (generic crowd).")
        self._changed(tid)

    def restore(self) -> None:
        tid = self._team()
        if not self.cl or tid is None:
            return
        orig = self.cl.original.get(tid)
        if orig is None and tid not in self.cl.original:
            self.cl.remove(tid)
        elif orig is not None and orig in self.cl.teams and self.cl.teams[orig].source_team() == orig:
            self.cl.set_from(tid, orig)
        else:
            self.log.append(f"{self.team_name(tid)}: reload the game files to restore it.")
            return
        self.log.append(f"{self.team_name(tid)} [{tid}]: back to the original ({self.describe(tid)}).")
        self._changed(tid)

    def save(self) -> str | None:
        s = self.main.session
        if not s or not self.cl:
            return None
        if not self.dirty:
            self.main.set_status("No unsaved chant changes.")
            return None
        try:
            from ..core.session import BACKUP_DIR, LIVECPK_ROOT_NAME, ensure_sider_livecpk_root

            path = ch.save(self.cl, s.output_livecpk_dir, BACKUP_DIR)
            if s.sider_dir:
                ensure_sider_livecpk_root(s.sider_dir, LIVECPK_ROOT_NAME, BACKUP_DIR)
        except Exception as exc:
            QMessageBox.critical(self, "Chants", f"Could not save ChantList.bin: {exc}")
            return None
        self.dirty = False
        self.log.append(f"Saved {path}")
        self.main.set_status("Chants saved to livecpk\\FLOTPE (restart the game to hear them).")
        return path

    # --- audio
    def _play(self, cue: str | None) -> None:
        if not cue or not self.bank:
            return
        try:
            wav = self.bank.wav(cue)
        except ImportError:
            QMessageBox.information(self, "Chants", "Audio preview needs the 'cridecoder' package.")
            return
        except Exception as exc:
            self.log.append(f"[ERROR] could not play {cue}: {exc}")
            return
        if not wav:
            self.main.set_status(f"No audio for {cue}.")
            return
        path = cn.play_wav(wav)
        if os.name != "nt":
            self.main.set_status(f"Saved preview to {path}")

    def play_team_song(self) -> None:
        r = self.ctable.currentRow()
        it = self.ctable.item(r, 0) if r >= 0 else None
        self._play(it.text() if it else None)

    def play_source(self) -> None:
        tid = self._source()
        tc = self.cl.teams.get(tid) if self.cl and tid is not None else None
        if tc and self.bank:
            self._play(next((c for c in tc.cue_names() if self.bank.has(c)), None))
