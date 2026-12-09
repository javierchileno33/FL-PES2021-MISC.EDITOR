"""Daily Updater tab (Qt) for FL: OTPE — FotMob / Transfermarkt / AI JSON live squad updates."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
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
from . import daily_sources as ds
from . import daily_updater as du


class AIImportDialog(QDialog):
    """Copy a ready-made AI prompt and paste back the JSON squad response."""

    def __init__(self, parent, club_name: str):
        super().__init__(parent)
        self.setWindowTitle(f"AI JSON Import — {club_name}")
        self.resize(720, 520)
        v = QVBoxLayout(self)
        prompt = ds.build_ai_prompt([club_name])
        b_copy = QPushButton("Copy AI Prompt to Clipboard")
        b_copy.clicked.connect(lambda: QApplication.clipboard().setText(prompt))
        v.addWidget(b_copy)
        v.addWidget(QLabel("Paste the JSON returned by ChatGPT / Gemini / Claude below:"))
        self.txt = QPlainTextEdit()
        v.addWidget(self.txt, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def raw_text(self) -> str:
        return self.txt.toPlainText()


class DailyTab(QWidget):
    """Live squad/lineup updater from FotMob, Transfermarkt, or AI JSON into FL 2027."""

    def __init__(self, main_win):
        super().__init__()
        self.win = main_win
        self.live_squad: ds.LiveSquad | None = None
        self.plan: du.DailyPlan | None = None

        # Left: FL 2027 clubs
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.addWidget(QLabel("FL 2027 Club"))
        self.filter_edit = QLineEdit(placeholderText="Filter clubs...")
        self.filter_edit.textChanged.connect(self.fill_teams)
        self.team_list = QListWidget()
        lv.addWidget(self.filter_edit)
        lv.addWidget(self.team_list, 1)

        # Right: source controls + dry-run plan table + apply
        right = QWidget()
        rv = QVBoxLayout(right)

        src_row = QHBoxLayout()
        self.src_cb = QComboBox()
        self.src_cb.addItems(["FotMob (live)", "Transfermarkt (live)", "AI JSON Prompt / Import"])
        self.override_url = QLineEdit(placeholderText="Optional FotMob ID/URL or Transfermarkt URL")
        b_fetch = QPushButton("Fetch Live Squad")
        b_fetch.clicked.connect(self.fetch_squad)
        src_row.addWidget(QLabel("Source:"))
        src_row.addWidget(self.src_cb)
        src_row.addWidget(self.override_url, 1)
        src_row.addWidget(b_fetch)
        rv.addLayout(src_row)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Slot", "XI", "Live player", "Pos", "No.", "Est. OVR", "FL 2027 Match"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        rv.addWidget(self.table, 1)

        bot = QHBoxLayout()
        self.cb_stats = QCheckBox("Also overwrite abilities of matched FL 2027 players")
        b_apply = QPushButton("APPLY UPDATE TO FL 2027")
        b_apply.setMinimumHeight(44)
        b_apply.setStyleSheet(
            "QPushButton{background:#2e7d32;color:white;font-weight:bold;border-radius:6px;padding:8px 18px}"
            "QPushButton:hover{background:#388e3c}"
        )
        b_apply.clicked.connect(self.apply_update)
        bot.addWidget(self.cb_stats)
        bot.addStretch(1)
        bot.addWidget(b_apply)
        rv.addLayout(bot)

        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumHeight(110)
        rv.addWidget(self.log)

        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([280, 900])

        root = QVBoxLayout(self)
        root.addWidget(sp, 1)

    def on_session_loaded(self) -> None:
        self.fill_teams()

    def fill_teams(self) -> None:
        self.team_list.clear()
        sess = self.win.session
        if not sess:
            return
        q = self.filter_edit.text().strip().lower()
        for t in sorted(sess.db.teams.values(), key=lambda x: x.name.lower()):
            if q and q not in t.name.lower() and q not in str(t.team_id):
                continue
            it = QListWidgetItem(f"{t.name} ({t.team_id})")
            it.setData(Qt.UserRole, t.team_id)
            self.team_list.addItem(it)

    def fetch_squad(self) -> None:
        sess = self.win.session
        it = self.team_list.currentItem()
        if not sess or not it:
            QMessageBox.information(self, "Daily Updater", "Select a Football Life 2027 club first.")
            return
        tid = int(it.data(Qt.UserRole))
        team = sess.db.teams[tid]
        mode = self.src_cb.currentIndex()
        override = self.override_url.text().strip()

        try:
            self.win.set_status(f"Fetching live squad for {team.name}...")
            QApplication.processEvents()
            if mode == 2:
                dlg = AIImportDialog(self, team.name)
                if dlg.exec() != QDialog.Accepted:
                    return
                parsed = ds.parse_ai_response(dlg.raw_text())
                if not parsed:
                    QMessageBox.warning(self, "AI Import", "No valid club squad found in the pasted JSON.")
                    return
                self.live_squad = next(iter(parsed.values()))
            elif mode == 0:
                fid = ds.parse_fotmob_id(override) if override else None
                if not fid:
                    hits = ds.search_fotmob_team(team.name)
                    if not hits:
                        QMessageBox.warning(self, "FotMob", f"No FotMob match found for '{team.name}'.")
                        return
                    fid = hits[0][0]
                self.live_squad = ds.fetch_fotmob_team(fid, use_cache=True)
            else:
                parsed_tm = ds.parse_tm_url(override) if override else None
                if parsed_tm:
                    slug, vid = parsed_tm
                else:
                    hits = ds.search_transfermarkt_team(team.name)
                    if not hits:
                        QMessageBox.warning(self, "Transfermarkt", f"No Transfermarkt match found for '{team.name}'.")
                        return
                    slug, vid = hits[0][0], hits[0][1]
                self.live_squad = ds.fetch_transfermarkt_team(slug, vid, use_cache=True)

            self.plan = du.build_daily_plan(sess, tid, self.live_squad)
            self._populate_plan()
            self.log.setPlainText(
                f"Fetched {len(self.plan.rows)} players for {team.name} from {self.plan.source_name} "
                f"(Formation: {self.plan.formation})."
            )
            self.win.set_status(f"Dry-run ready for {team.name} ({len(self.plan.rows)} players).")
        except Exception as exc:
            QMessageBox.critical(self, "Fetch error", str(exc))

    def _populate_plan(self) -> None:
        self.table.setRowCount(0)
        if not self.plan:
            return
        self.table.setRowCount(len(self.plan.rows))
        for r, row in enumerate(self.plan.rows):
            vals = [
                str(row.slot),
                "XI" if row.is_starter else "SUB",
                row.live.name,
                POS_NAMES[row.pos_idx] if 0 <= row.pos_idx < len(POS_NAMES) else "CMF",
                str(row.shirt_num),
                str(row.est_ovr),
                f"[{row.status}] {row.target_label}",
            ]
            for c, val in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(val))
        self.table.resizeColumnsToContents()

    def apply_update(self) -> None:
        if not self.win.session or not self.plan:
            QMessageBox.information(self, "Daily Updater", "Fetch a live squad first.")
            return
        try:
            lines = du.apply_daily_plan(
                self.win.session,
                self.plan,
                update_existing_stats=self.cb_stats.isChecked(),
                save_now=True,
            )
            self.log.setPlainText("\n".join(lines))
            self.win.set_status(f"Daily update saved for {self.plan.team_name}.")
        except Exception as exc:
            QMessageBox.critical(self, "Apply error", str(exc))
