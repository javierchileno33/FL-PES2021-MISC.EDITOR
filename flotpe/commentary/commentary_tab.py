"""Commentary & Callnames tab (Qt) for FL: OTPE — CRI ACB/AWB browser + Player.bin callname ID editor."""

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.session import get_player_callname_id, set_player_callname_id
from . import acb_awb


class CommentaryTab(QWidget):
    """Browse FL 2027 commentary/callnames (dt41_*.cpk ACB/AWB), replace clips via livecpk, and edit Player.bin callname IDs."""

    def __init__(self, main_win):
        super().__init__()
        self.win = main_win
        self.bank: acb_awb.CommentaryBank | None = None
        self._filtered_cues: list[acb_awb.CueEntry] = []

        # Top controls
        top = QHBoxLayout()
        self.lang_cb = QComboBox()
        self.bank_cb = QComboBox()
        self.bank_cb.addItems(acb_awb.COMMENTARY_BANKS)
        b_load = QPushButton("Load Bank")
        b_load.clicked.connect(self.load_bank)
        self.cue_filter = QLineEdit(placeholderText="Filter cues (e.g. R007511, F0102, PMB)...")
        self.cue_filter.textChanged.connect(self.refresh_cues)
        top.addWidget(QLabel("Language:"))
        top.addWidget(self.lang_cb)
        top.addWidget(QLabel("Bank:"))
        top.addWidget(self.bank_cb)
        top.addWidget(b_load)
        top.addWidget(self.cue_filter, 1)

        # Left: ACB/AWB cue table + audio actions
        left = QWidget()
        lv = QVBoxLayout(left)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Cue Index", "Cue Name", "AWB ID", "Sample Rate", "Callname / Team ID"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        lv.addWidget(self.table, 1)

        arow = QHBoxLayout()
        b_play = QPushButton("Play Clip")
        b_play.clicked.connect(self.play_selected)
        b_export = QPushButton("Export .HCA...")
        b_export.clicked.connect(self.export_selected)
        b_replace = QPushButton("Replace Clip in livecpk\\FLOTPE (.HCA)...")
        b_replace.clicked.connect(self.replace_selected)
        arow.addWidget(b_play)
        arow.addWidget(b_export)
        arow.addWidget(b_replace)
        arow.addStretch(1)
        lv.addLayout(arow)

        # Right: Player.bin Callname ID assigner (+0x04)
        right = QGroupBox("Player.bin Callname ID Assigner (+0x04)")
        rv = QVBoxLayout(right)
        self.p_search = QLineEdit(placeholderText="Search FL 2027 player...")
        self.p_search.textChanged.connect(self.fill_players)
        self.p_list = QListWidget()
        self.p_list.currentItemChanged.connect(self.on_player_selected)
        rv.addWidget(self.p_search)
        rv.addWidget(self.p_list, 1)

        crow = QHBoxLayout()
        self.sp_callname = QSpinBox()
        self.sp_callname.setRange(0, 999999)
        b_use_cue = QPushButton("Use Selected Cue ID")
        b_use_cue.clicked.connect(self.copy_cue_callname)
        b_save_cn = QPushButton("Assign & Save")
        b_save_cn.setStyleSheet("background:#1565c0;color:white;font-weight:bold;padding:6px 12px;")
        b_save_cn.clicked.connect(self.save_callname)
        crow.addWidget(QLabel("Callname ID:"))
        crow.addWidget(self.sp_callname)
        crow.addWidget(b_use_cue)
        crow.addWidget(b_save_cn)
        rv.addLayout(crow)
        rv.addWidget(QLabel("Tip: 0 = default (game uses the player's own ID R<player_id:06d>)."))

        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([760, 420])

        root = QVBoxLayout(self)
        root.addLayout(top)
        root.addWidget(sp, 1)

    def on_session_loaded(self) -> None:
        sess = self.win.session
        if not sess:
            return
        self.lang_cb.clear()
        langs = acb_awb.list_commentary_languages(sess.game_dir)
        self.lang_cb.addItems(langs or ["eng"])
        self.fill_players()

    def load_bank(self) -> None:
        sess = self.win.session
        if not sess:
            return
        lang = self.lang_cb.currentText()
        bank_name = self.bank_cb.currentText()
        try:
            self.bank = acb_awb.CommentaryBank(sess, lang, bank_name)
            self.refresh_cues()
            self.win.set_status(f"Loaded {lang}/{bank_name}: {len(self.bank.cues)} cues.")
        except Exception as exc:
            QMessageBox.critical(self, "Commentary Load Error", str(exc))

    def refresh_cues(self) -> None:
        self.table.setRowCount(0)
        self._filtered_cues = []
        if not self.bank:
            return
        q = self.cue_filter.text().strip().lower()
        for c in self.bank.cues:
            if q and q not in c.cue_name.lower() and q not in str(c.awb_id) and q != str(c.callname_id or ""):
                continue
            self._filtered_cues.append(c)
            if len(self._filtered_cues) >= 500:
                break
        self.table.setRowCount(len(self._filtered_cues))
        for r, c in enumerate(self._filtered_cues):
            extra = f"R{c.callname_id:06d}" if c.callname_id is not None else (f"Team {c.team_id}" if c.team_id is not None else "")
            vals = [str(c.cue_index), c.cue_name, str(c.awb_id), f"{c.sample_rate} Hz", extra]
            for col, v in enumerate(vals):
                self.table.setItem(r, col, QTableWidgetItem(v))
        self.table.resizeColumnsToContents()

    def _selected_cue(self) -> acb_awb.CueEntry | None:
        r = self.table.currentRow()
        if 0 <= r < len(self._filtered_cues):
            return self._filtered_cues[r]
        return None

    def play_selected(self) -> None:
        c = self._selected_cue()
        if not self.bank or not c:
            return
        raw = self.bank.extract_clip(c.awb_id)
        if not raw:
            QMessageBox.warning(self, "Play", f"Clip AWB ID {c.awb_id} not found.")
            return
        msg = acb_awb.play_hca_bytes(raw)
        self.win.set_status(f"{c.cue_name} ({len(raw)} B): {msg}")

    def export_selected(self) -> None:
        c = self._selected_cue()
        if not self.bank or not c:
            return
        raw = self.bank.extract_clip(c.awb_id)
        if not raw:
            return
        p, _ = QFileDialog.getSaveFileName(self, "Export HCA Clip", f"{c.cue_name}.hca", "CRI HCA (*.hca);;All (*.*)")
        if p:
            with open(p, "wb") as fh:
                fh.write(raw)
            self.win.set_status(f"Exported {p} ({len(raw)} B).")

    def replace_selected(self) -> None:
        c = self._selected_cue()
        if not self.bank or not c:
            return
        p, _ = QFileDialog.getOpenFileName(self, "Select Replacement .HCA Clip", "", "CRI HCA (*.hca);;All (*.*)")
        if not p:
            return
        try:
            with open(p, "rb") as fh:
                payload = fh.read()
            dst = self.bank.replace_clip_livecpk(c.awb_id, payload)
            self.win.set_status(f"Replaced AWB ID {c.awb_id} non-destructively at {dst}.")
            QMessageBox.information(self, "Commentary Replaced", f"Written patched AWB to:\n{dst}")
        except Exception as exc:
            QMessageBox.critical(self, "Replace Error", str(exc))

    def fill_players(self) -> None:
        self.p_list.clear()
        sess = self.win.session
        if not sess:
            return
        q = self.p_search.text().strip().lower()
        shown = 0
        for pid, p in sess.db.players.items():
            if q and q not in p.name.lower() and q not in str(pid):
                continue
            cn = get_player_callname_id(p)
            it = QListWidgetItem(f"{p.name} ({pid}) [callname={cn}]")
            it.setData(Qt.UserRole, pid)
            self.p_list.addItem(it)
            shown += 1
            if shown >= 400:
                break

    def on_player_selected(self) -> None:
        it = self.p_list.currentItem()
        sess = self.win.session
        if not it or not sess:
            return
        pid = int(it.data(Qt.UserRole))
        p = sess.db.players.get(pid)
        if p:
            self.sp_callname.setValue(get_player_callname_id(p))

    def copy_cue_callname(self) -> None:
        c = self._selected_cue()
        if c and c.callname_id is not None:
            self.sp_callname.setValue(c.callname_id)

    def save_callname(self) -> None:
        it = self.p_list.currentItem()
        sess = self.win.session
        if not it or not sess:
            return
        pid = int(it.data(Qt.UserRole))
        p = sess.db.players.get(pid)
        if not p:
            return
        cn = self.sp_callname.value()
        set_player_callname_id(p, cn)
        sess.mark_player_modified(pid)
        saved = sess.save()
        it.setText(f"{p.name} ({pid}) [callname={cn}]")
        self.win.set_status(f"Assigned callname {cn} to {p.name} (saved {len(saved)} file(s)).")
