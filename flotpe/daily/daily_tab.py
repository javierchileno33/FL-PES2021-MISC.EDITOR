"""Daily Updater tab (Qt) for FL: OTPE — modular League & multi-club updater (base + FL Mod Studio leagues)."""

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
    """Copy a ready-made AI prompt (for 1 club or a whole league) and paste back the JSON response."""

    def __init__(self, parent, club_names: list[str]):
        super().__init__(parent)
        title = club_names[0] if len(club_names) == 1 else f"{len(club_names)} clubs"
        self.setWindowTitle(f"AI JSON Import — {title}")
        self.resize(760, 540)
        v = QVBoxLayout(self)
        prompt = ds.build_ai_prompt(club_names)
        b_copy = QPushButton(f"Copy AI Prompt for {title} to Clipboard")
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
    """Modular Daily Updater: browse by League (including FL Mod Studio injected leagues), check 1, N, or whole league."""

    def __init__(self, main_win):
        super().__init__()
        self.win = main_win
        self.live_squad: ds.LiveSquad | None = None
        self.plan: du.DailyPlan | None = None
        # Modular grouping: list of (key, display_label, [team_ids])
        self._league_groups: list[tuple[str, str, list[int]]] = []
        self._checked_tids: set[int] = set()
        self._populating = False

        # Left: League selector + checkable club list
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.addWidget(QLabel("League (Base + FL Mod Studio)"))
        self.league_filter = QLineEdit(placeholderText="Filter leagues (e.g. Chile, Premier, Kuwait)...")
        self.league_filter.textChanged.connect(self._fill_league_combo)
        self.league_cb = QComboBox()
        self.league_cb.currentIndexChanged.connect(self.fill_teams)
        lv.addWidget(self.league_filter)
        lv.addWidget(self.league_cb)

        lv.addWidget(QLabel("Clubs (check 1, several, or whole league)"))
        self.filter_edit = QLineEdit(placeholderText="Filter clubs...")
        self.filter_edit.textChanged.connect(self.fill_teams)
        self.team_list = QListWidget()
        self.team_list.itemChanged.connect(self._on_item_checked)
        lv.addWidget(self.filter_edit)
        lv.addWidget(self.team_list, 1)

        sel_row = QHBoxLayout()
        b_sel_lg = QPushButton("Select League")
        b_sel_lg.setToolTip("Check all visible clubs in the current league")
        b_sel_lg.clicked.connect(self.select_visible_league)
        b_unsel_lg = QPushButton("Uncheck League")
        b_unsel_lg.clicked.connect(self.unselect_visible_league)
        b_clear = QPushButton("Clear All")
        b_clear.clicked.connect(self.clear_all_checked)
        sel_row.addWidget(b_sel_lg)
        sel_row.addWidget(b_unsel_lg)
        sel_row.addWidget(b_clear)
        lv.addLayout(sel_row)

        self.checked_lbl = QLabel("Checked: 0 club(s)")
        self.checked_lbl.setStyleSheet("font-weight:bold;")
        lv.addWidget(self.checked_lbl)

        # Right: source controls + dry-run plan table + single/batch apply
        right = QWidget()
        rv = QVBoxLayout(right)

        src_row = QHBoxLayout()
        self.src_cb = QComboBox()
        self.src_cb.addItems(["FotMob (live)", "Transfermarkt (live)", "AI JSON Prompt / Import"])
        self.override_url = QLineEdit(placeholderText="Optional FotMob ID/URL or Transfermarkt URL (single club)")
        b_fetch = QPushButton("Preview Highlighted Club")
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
        b_apply = QPushButton("Apply Highlighted Club")
        b_apply.setMinimumHeight(42)
        b_apply.setStyleSheet(
            "QPushButton{background:#2e7d32;color:white;font-weight:bold;border-radius:6px;padding:6px 14px}"
            "QPushButton:hover{background:#388e3c}"
        )
        b_apply.clicked.connect(self.apply_update)

        self.b_batch = QPushButton("BATCH UPDATE CHECKED (0)")
        self.b_batch.setMinimumHeight(42)
        self.b_batch.setStyleSheet(
            "QPushButton{background:#1565c0;color:white;font-weight:bold;border-radius:6px;padding:6px 16px}"
            "QPushButton:hover{background:#1976d2}"
        )
        self.b_batch.clicked.connect(self.batch_update_checked)

        bot.addWidget(self.cb_stats)
        bot.addStretch(1)
        bot.addWidget(b_apply)
        bot.addWidget(self.b_batch)
        rv.addLayout(bot)

        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumHeight(130)
        rv.addWidget(self.log)

        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([350, 860])

        root = QVBoxLayout(self)
        root.addWidget(sp, 1)

    def on_session_loaded(self) -> None:
        self._checked_tids.clear()
        self._build_league_groups()
        self._fill_league_combo()
        self._update_checked_ui()

    def _build_league_groups(self) -> None:
        self._league_groups.clear()
        sess = self.win.session
        if not sess:
            return
        db = sess.db
        assigned_tids: set[int] = set()

        # 1. Domestic leagues (base + FL Mod Studio injected leagues with cid >= 150 / cidwide)
        leagues = []
        for cid, comp in db.competitions.items():
            if not comp.is_league:
                continue
            tids = [tid for tid in db.comp_teams.get(cid, []) if tid in db.teams]
            if not tids:
                continue
            name = comp.display_name("es") or comp.display_name("en") or comp.code or f"League {cid}"
            tag = " [ModStudio]" if cid >= 150 else ""
            leagues.append((f"league:{cid}", f"{name}{tag} ({len(tids)})", tids, name.lower()))
            assigned_tids.update(tids)
        leagues.sort(key=lambda x: x[3])

        # 2. National teams by confederation
        nationals = []
        for cid, comp in db.competitions.items():
            if not comp.is_national_group:
                continue
            tids = [tid for tid in db.comp_teams.get(cid, []) if tid in db.teams]
            if not tids:
                continue
            name = comp.display_name("es") or comp.display_name("en") or comp.code
            nationals.append((f"nat:{cid}", f"[National] {name} ({len(tids)})", tids, name.lower()))
            assigned_tids.update(tids)
        nationals.sort(key=lambda x: x[3])

        # 3. Remaining clubs not in any league
        others = [tid for tid in db.teams if tid not in assigned_tids]
        others.sort(key=lambda tid: db.teams[tid].name.lower())

        all_tids = sorted(db.teams.keys(), key=lambda tid: db.teams[tid].name.lower())
        self._league_groups.append(("all", f"All Teams ({len(all_tids)})", all_tids))
        for k, lbl, tids, _ in leagues:
            self._league_groups.append((k, lbl, tids))
        for k, lbl, tids, _ in nationals:
            self._league_groups.append((k, lbl, tids))
        if others:
            self._league_groups.append(("other", f"Other Clubs / Unassigned ({len(others)})", others))

    def _fill_league_combo(self) -> None:
        q = self.league_filter.text().strip().lower()
        cur_key = self.league_cb.currentData()
        self.league_cb.blockSignals(True)
        self.league_cb.clear()
        restore_idx = 0
        for key, lbl, _tids in self._league_groups:
            if q and key != "all" and q not in lbl.lower():
                continue
            self.league_cb.addItem(lbl, key)
            if key == cur_key:
                restore_idx = self.league_cb.count() - 1
        # Default to first real league if available and not filtering
        if cur_key is None and not q and self.league_cb.count() > 1:
            restore_idx = 1
        if self.league_cb.count() > 0:
            self.league_cb.setCurrentIndex(restore_idx)
        self.league_cb.blockSignals(False)
        self.fill_teams()

    def _current_league_tids(self) -> list[int]:
        key = self.league_cb.currentData()
        for k, _lbl, tids in self._league_groups:
            if k == key:
                return tids
        return []

    def fill_teams(self) -> None:
        self._populating = True
        self.team_list.clear()
        sess = self.win.session
        if sess:
            q = self.filter_edit.text().strip().lower()
            tids = self._current_league_tids()
            for tid in tids:
                t = sess.db.teams.get(tid)
                if t is None:
                    continue
                if q and q not in t.name.lower() and q not in str(tid):
                    continue
                it = QListWidgetItem(f"{t.name} ({tid})")
                it.setData(Qt.UserRole, tid)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if tid in self._checked_tids else Qt.Unchecked)
                self.team_list.addItem(it)
        self._populating = False

    def _on_item_checked(self, item: QListWidgetItem) -> None:
        if self._populating:
            return
        tid = item.data(Qt.UserRole)
        if tid is None:
            return
        if item.checkState() == Qt.Checked:
            self._checked_tids.add(int(tid))
        else:
            self._checked_tids.discard(int(tid))
        self._update_checked_ui()

    def _update_checked_ui(self) -> None:
        n = len(self._checked_tids)
        self.checked_lbl.setText(f"Checked: {n} club(s)")
        self.b_batch.setText(f"BATCH UPDATE CHECKED ({n})")

    def select_visible_league(self) -> None:
        self._populating = True
        for i in range(self.team_list.count()):
            it = self.team_list.item(i)
            it.setCheckState(Qt.Checked)
            self._checked_tids.add(int(it.data(Qt.UserRole)))
        self._populating = False
        self._update_checked_ui()

    def unselect_visible_league(self) -> None:
        self._populating = True
        for i in range(self.team_list.count()):
            it = self.team_list.item(i)
            it.setCheckState(Qt.Unchecked)
            self._checked_tids.discard(int(it.data(Qt.UserRole)))
        self._populating = False
        self._update_checked_ui()

    def clear_all_checked(self) -> None:
        self._checked_tids.clear()
        self.unselect_visible_league()

    def _fetch_one_live(self, team_name: str, mode: int, override: str = "") -> ds.LiveSquad | None:
        if mode == 0:
            fid = ds.parse_fotmob_id(override) if override else None
            if not fid:
                hits = ds.search_fotmob_team(team_name)
                if not hits:
                    return None
                fid = hits[0][0]
            return ds.fetch_fotmob_team(fid, use_cache=True)
        parsed_tm = ds.parse_tm_url(override) if override else None
        if parsed_tm:
            slug, vid = parsed_tm
        else:
            hits = ds.search_transfermarkt_team(team_name)
            if not hits:
                return None
            slug, vid = hits[0][0], hits[0][1]
        return ds.fetch_transfermarkt_team(slug, vid, use_cache=True)

    def fetch_squad(self) -> None:
        sess = self.win.session
        it = self.team_list.currentItem()
        if not sess or not it:
            QMessageBox.information(self, "Daily Updater", "Highlight a Football Life 2027 club first.")
            return
        tid = int(it.data(Qt.UserRole))
        team = sess.db.teams[tid]
        mode = self.src_cb.currentIndex()
        override = self.override_url.text().strip()

        try:
            self.win.set_status(f"Fetching live squad for {team.name}...")
            QApplication.processEvents()
            if mode == 2:
                dlg = AIImportDialog(self, [team.name])
                if dlg.exec() != QDialog.Accepted:
                    return
                parsed = ds.parse_ai_response(dlg.raw_text())
                if not parsed:
                    QMessageBox.warning(self, "AI Import", "No valid club squad found in the pasted JSON.")
                    return
                self.live_squad = next(iter(parsed.values()))
            else:
                self.live_squad = self._fetch_one_live(team.name, mode, override)
                if self.live_squad is None:
                    QMessageBox.warning(self, "Not found", f"No live match found for '{team.name}'.")
                    return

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
            QMessageBox.information(self, "Daily Updater", "Preview a club first, or use BATCH UPDATE CHECKED.")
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

    def batch_update_checked(self) -> None:
        sess = self.win.session
        if not sess:
            return
        tids = [tid for tid in self._checked_tids if tid in sess.db.teams]
        if not tids:
            QMessageBox.information(
                self,
                "Batch Daily Updater",
                "Check 1 or more clubs (or click 'Select League') before running a batch update.",
            )
            return

        mode = self.src_cb.currentIndex()
        ai_map: dict[str, ds.LiveSquad] = {}
        if mode == 2:
            names = [sess.db.teams[tid].name for tid in tids]
            dlg = AIImportDialog(self, names)
            if dlg.exec() != QDialog.Accepted:
                return
            raw_ai = ds.parse_ai_response(dlg.raw_text())
            ai_map = {du._norm(k): v for k, v in raw_ai.items()}

        claimed: set[int] = set()
        logs: list[str] = []
        ok_count = 0

        for idx, tid in enumerate(tids, start=1):
            tname = sess.db.teams[tid].name
            self.win.set_status(f"Batch Daily Updater ({idx}/{len(tids)}): {tname}...")
            QApplication.processEvents()
            try:
                if mode == 2:
                    sq = ai_map.get(du._norm(tname))
                else:
                    sq = self._fetch_one_live(tname, mode)
                if sq is None or not sq.players:
                    logs.append(f"[SKIP] {tname} ({tid}): no live squad found.")
                    continue
                plan = du.build_daily_plan(sess, tid, sq, claimed_pids=claimed)
                for row in plan.rows:
                    if row.target_pid is not None:
                        claimed.add(row.target_pid)
                res = du.apply_daily_plan(
                    sess,
                    plan,
                    update_existing_stats=self.cb_stats.isChecked(),
                    save_now=False,
                )
                logs.extend(res)
                ok_count += 1
            except Exception as exc:
                logs.append(f"[ERR] {tname} ({tid}): {exc}")

        if ok_count > 0:
            saved = sess.save()
            logs.append(f"Batch finished: {ok_count}/{len(tids)} club(s) updated. Saved {len(saved)} file(s).")
        else:
            logs.append("Batch finished: no clubs were updated.")
        self.log.setPlainText("\n".join(logs))
        self.win.set_status(f"Batch Daily Updater done ({ok_count}/{len(tids)} clubs updated).")
