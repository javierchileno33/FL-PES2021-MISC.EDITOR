"""Callnames tab: see and change which name the commentator says for each player."""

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
from ..searchable import make_searchable

PCOLS = ["Role", "#", "Player", "Id", "Callname", "Says", "Audio"]
LCOLS = ["Name", "Callname id", "Lines", "From"]
MAX_LIST = 600


class CallnamesTab(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.com: cn.Commentary | None = None
        self._cache: dict[str, cn.Commentary] = {}
        self._index: dict[str, list[int]] | None = None
        self.entries: list[tuple[str, int, int, str, str]] = []  # (name, id, lines, from, search key)
        self.rows: list[int] = []  # player ids shown

        v = QVBoxLayout(self)
        info = QLabel(
            "The commentator says a player's name from his callname: by default the player's own id (Callname 0), "
            "or any other callname id you assign. Pick the commentary language and a team, select a player, then type "
            "a name in the search box on the right and press Assign (or double-click). Red = the commentator has no "
            "audio for that player and says nothing. Changes are written with Save All (livecpk\\FLOTPE and EDIT00000000)."
        )
        info.setWordWrap(True)
        v.addWidget(info)

        top = QHBoxLayout()
        top.addWidget(QLabel("Commentary:"))
        self.lang = make_searchable(QComboBox())
        self.lang.setMinimumWidth(200)
        self.lang.currentIndexChanged.connect(self.load_lang)
        top.addWidget(self.lang)
        top.addWidget(QLabel("Team:"))
        self.team = make_searchable(QComboBox())
        self.team.setMinimumWidth(280)
        self.team.currentIndexChanged.connect(self.load_team)
        top.addWidget(self.team)
        self.only_missing = QCheckBox("Only players without audio")
        self.only_missing.toggled.connect(self.load_team)
        top.addWidget(self.only_missing)
        top.addStretch(1)
        v.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.ptable = QTableWidget(0, len(PCOLS))
        self.ptable.setHorizontalHeaderLabels(PCOLS)
        self.ptable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.ptable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.ptable.horizontalHeader().setStretchLastSection(True)
        self.ptable.setColumnWidth(2, 200)
        self.ptable.setColumnWidth(5, 170)
        self.ptable.currentCellChanged.connect(self._player_selected)
        lv.addWidget(self.ptable, 1)
        pb = QHBoxLayout()
        b_play = QPushButton("▶ Play player's callname")
        b_play.clicked.connect(self.play_player)
        b_own = QPushButton("Use his own name (0)")
        b_own.setToolTip("Callname 0: the commentator uses the player's own id (only works if it has audio).")
        b_own.clicked.connect(self.reset_own)
        b_auto = QPushButton("Auto-match team")
        b_auto.setToolTip("For every player of this team without audio, look for his surname in the callname list "
                          "and assign it. Players that already have audio are left alone.")
        b_auto.clicked.connect(lambda: self.auto_match(False))
        b_auto_l = QPushButton("Auto-match league")
        b_auto_l.setToolTip("Same as Auto-match team, for every club of this team's league.")
        b_auto_l.clicked.connect(lambda: self.auto_match(True))
        for b in (b_play, b_own, b_auto, b_auto_l):
            pb.addWidget(b)
        lv.addLayout(pb)
        split.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Type a name or callname id to search (e.g. GONZALEZ, 56314)")
        self.q.textChanged.connect(self.filter_list)
        self.q.returnPressed.connect(self.assign)
        rv.addWidget(self.q)
        self.ltable = QTableWidget(0, len(LCOLS))
        self.ltable.setHorizontalHeaderLabels(LCOLS)
        self.ltable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.ltable.setSelectionMode(QAbstractItemView.SingleSelection)
        self.ltable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.ltable.horizontalHeader().setStretchLastSection(True)
        self.ltable.setColumnWidth(0, 220)
        self.ltable.cellDoubleClicked.connect(lambda *_: self.assign())
        rv.addWidget(self.ltable, 1)
        rb = QHBoxLayout()
        b_lplay = QPushButton("▶ Play")
        b_lplay.clicked.connect(self.play_list)
        b_assign = QPushButton("← Assign to selected player")
        b_assign.clicked.connect(self.assign)
        rb.addWidget(b_lplay)
        rb.addWidget(b_assign)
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

    # --- session / language
    def on_session_loaded(self) -> None:
        s = self.main.session
        self._cache.clear()
        self.com = None
        self.lang.blockSignals(True)
        self.lang.clear()
        if s:
            try:
                for code in cn.find_languages(s.game_dir, s.game_files.roots):
                    self.lang.addItem(f"{cn.LANG_NAMES.get(code, code)}  [{code}]", code)
            except OSError as exc:
                self.log.append(f"[WARN] {exc}")
        self.lang.blockSignals(False)
        self.team.blockSignals(True)
        self.team.clear()
        if s:
            for tid in sorted(s.db.teams, key=lambda t: s.db.teams[t].name.lower()):
                if s.db.team_squads.get(tid):
                    self.team.addItem(f"{s.db.teams[tid].name}  [{tid}]", tid)
        self.team.blockSignals(False)
        if self.lang.count() == 0 and s:
            self.log.append("No commentary found (Data\\dt41_<lang>_all.cpk).")
        self.load_lang()

    def load_lang(self, *_a) -> None:
        s = self.main.session
        code = self.lang.currentData()
        self.com = None
        self._index = None
        if s and code:
            com = self._cache.get(code)
            if com is None:
                QApplication.setOverrideCursor(Qt.WaitCursor)
                try:
                    com = cn.load(s.game_dir, code, s.game_files.roots)
                    self._cache[code] = com
                    self.log.append(f"{cn.LANG_NAMES.get(code, code)}: {len(com.cues)} callnames with audio, "
                                    f"{len(com.names)} names in the game's edit list.")
                except Exception as exc:
                    self.log.append(f"[ERROR] {code}: {exc}")
                finally:
                    QApplication.restoreOverrideCursor()
            self.com = com
        self._build_entries()
        self.filter_list()
        self.load_team()

    def _build_entries(self) -> None:
        self.entries = []
        com, s = self.com, self.main.session
        if not com or not s:
            return
        listed = set()
        for cid, nm, _cue in com.names:
            if com.has_audio(cid):
                self.entries.append((nm, cid, com.cue_count(cid), "edit list", cn.norm(nm)))
                listed.add(cid)
        for cid in sorted(com.cues):
            if cid in listed:
                continue
            p = s.db.players.get(cid)
            nm = p.name if p else f"#{cid}"
            key = cn.norm(f"{nm} {p.shirt_name}") if p else ""
            self.entries.append((nm, cid, com.cue_count(cid), "player" if p else "audio only", key))
        self.entries.sort(key=lambda e: e[4] or "~")

    def index(self) -> dict[str, list[int]]:
        if self._index is None and self.com and self.main.session:
            self._index = cn.build_index(self.com, self.main.session.db.players)
        return self._index or {}

    # --- callname list
    def filter_list(self, *_a) -> None:
        q = cn.norm(self.q.text())
        if q:
            hits = [e for e in self.entries if q in e[4] or q == str(e[1])]
            # exact name first, then names that start with it, then whole words
            hits.sort(key=lambda e: (q != str(e[1]) and e[4] != q, not e[4].startswith(q),
                                     f" {q} " not in f" {e[4]} ", e[2] == 0, e[4]))
            hits = hits[:MAX_LIST]
        else:
            hits = self.entries[:MAX_LIST]
        self.ltable.setRowCount(len(hits))
        for r, (nm, cid, lines, src, _k) in enumerate(hits):
            for c, val in enumerate((nm, cid, lines, src)):
                it = QTableWidgetItem(str(val))
                it.setData(Qt.UserRole, cid)
                self.ltable.setItem(r, c, it)
        more = " (first %d, type more to narrow)" % MAX_LIST if len(hits) >= MAX_LIST else ""
        self.count_lbl.setText(f"{len(hits)} callnames{more}")
        if hits:
            self.ltable.selectRow(0)

    def _list_cid(self) -> int | None:
        r = self.ltable.currentRow()
        it = self.ltable.item(r, 0) if r >= 0 else None
        return it.data(Qt.UserRole) if it else None

    # --- players
    def says(self, cid: int) -> str:
        if not self.com:
            return ""
        nm = self.com.name_of.get(cid)
        if nm:
            return nm
        p = self.main.session.db.players.get(cid) if self.main.session else None
        return p.name if p else ""

    def load_team(self, *_a) -> None:
        s = self.main.session
        tid = self.team.currentData()
        self.rows = []
        self.ptable.setRowCount(0)
        if not s or tid is None:
            return
        squad = sorted(s.db.team_squads.get(tid, []), key=lambda a: a.order)
        out = []
        for idx, a in enumerate(squad):
            p = s.db.players.get(a.player_id)
            if not p:
                continue
            eff = cn.effective_id(p)
            audio = bool(self.com and self.com.has_audio(eff))
            if self.only_missing.isChecked() and audio:
                continue
            role = "XI" if idx < 11 else "Bench" if idx < 22 else "Reserve"
            out.append((p, a.shirt_num, role, eff, audio))
        self.ptable.setRowCount(len(out))
        for r, (p, num, role, eff, audio) in enumerate(out):
            cur = cn.get_callname(p)
            vals = (role, num, p.name, p.id, cur if cur else "0 (own)", self.says(eff) if audio else "",
                    f"✓ {self.com.cue_count(eff)}" if audio else "✗ none")
            for c, val in enumerate(vals):
                it = QTableWidgetItem(str(val))
                if not audio:
                    it.setForeground(QColor("#ff6b6b"))
                self.ptable.setItem(r, c, it)
            self.rows.append(p.id)

    def _player(self):
        r = self.ptable.currentRow()
        s = self.main.session
        if not s or not (0 <= r < len(self.rows)):
            return None
        return s.db.players.get(self.rows[r])

    def _player_selected(self, *_a) -> None:
        p = self._player()
        if p and self.com and not self.com.has_audio(cn.effective_id(p)):
            sug = cn.suggest(p, self.index())
            if sug is not None:
                self.q.setText(str(sug))

    def _set(self, p, cid: int) -> None:
        cn.set_callname(p, 0 if cid == p.id else cid)
        self.main.session.mark_player_modified(p.id)

    def assign(self) -> None:
        p, cid = self._player(), self._list_cid()
        if p is None or cid is None:
            self.main.set_status("Select a player on the left and a callname on the right.")
            return
        row = self.ptable.currentRow()
        self._set(p, cid)
        self.log.append(f"{p.name} [{p.id}] -> callname {cid} ({self.says(cid)}). Press Save All to write it.")
        self.load_team()
        if row < self.ptable.rowCount():
            self.ptable.selectRow(row)

    def reset_own(self) -> None:
        p = self._player()
        if p is None:
            return
        row = self.ptable.currentRow()
        self._set(p, 0)
        own = "has" if self.com and self.com.has_audio(p.id) else "has NO"
        self.log.append(f"{p.name} [{p.id}] -> own name (0); the commentator {own} audio for id {p.id}.")
        self.load_team()
        if row < self.ptable.rowCount():
            self.ptable.selectRow(row)

    def auto_match(self, league: bool) -> None:
        s = self.main.session
        tid = self.team.currentData()
        if not s or not self.com or tid is None:
            return
        teams = [tid]
        if league:
            comp = s.db.team_comp.get(tid)
            teams = list(s.db.comp_teams.get(comp, [tid])) if comp is not None else [tid]
        idx = self.index()
        done, missing = 0, []
        for t in teams:
            for a in s.db.team_squads.get(t, []):
                p = s.db.players.get(a.player_id)
                if not p or self.com.has_audio(cn.effective_id(p)):
                    continue
                sug = cn.suggest(p, idx)
                if sug is None:
                    missing.append(p.name)
                    continue
                self._set(p, sug)
                done += 1
                self.log.append(f"{p.name} -> {self.says(sug)} [{sug}]")
        self.log.append(f"Auto-match: {done} player(s) got a callname; {len(missing)} without a match"
                        + (f": {', '.join(missing[:30])}{' ...' if len(missing) > 30 else ''}" if missing else "")
                        + ". Press Save All to write.")
        self.load_team()

    # --- audio
    def _play(self, cid: int | None) -> None:
        if cid is None or not self.com:
            return
        try:
            wav = self.com.wav(cid)
        except ImportError:
            QMessageBox.information(self, "Callnames", "Audio preview needs the 'cridecoder' package.")
            return
        except Exception as exc:
            self.log.append(f"[ERROR] could not play {cid}: {exc}")
            return
        if not wav:
            self.main.set_status(f"No audio for callname {cid}.")
            return
        path = cn.play_wav(wav)
        if os.name != "nt":
            self.main.set_status(f"Saved preview to {path}")

    def play_player(self) -> None:
        p = self._player()
        if p is not None:
            self._play(cn.effective_id(p))

    def play_list(self) -> None:
        self._play(self._list_cid())
