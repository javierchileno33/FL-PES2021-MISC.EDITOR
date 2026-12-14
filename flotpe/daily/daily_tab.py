"""Daily Updater tab (Qt) for EZ MISC. EDITOR — League & per-club Auto/Manual loaders + batch updates."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.pesdb import POS_NAMES
from . import daily_sources as ds
from . import daily_updater as du
from ..searchable import make_searchable


class TacticalPitchWidget(QWidget):
    """2D football tactical pitch showing the previewed Starting XI (formation, numbers, surnames, OVR)."""

    # Normalized (x_default, y_depth) in [0..1], well spaced from CF (top) to GK (bottom)
    _POS_COORDS = {
        0:  (0.50, 0.90),  # GK
        1:  (0.50, 0.74),  # CB
        2:  (0.13, 0.69),  # LB
        3:  (0.87, 0.69),  # RB
        4:  (0.50, 0.58),  # DMF
        5:  (0.50, 0.46),  # CMF
        6:  (0.13, 0.44),  # LMF
        7:  (0.87, 0.44),  # RMF
        8:  (0.50, 0.33),  # AMF
        9:  (0.16, 0.21),  # LWF
        10: (0.84, 0.21),  # RWF
        11: (0.50, 0.22),  # SS
        12: (0.50, 0.10),  # CF
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(380, 490)
        self._plan: du.DailyPlan | None = None

    def set_plan(self, plan: du.DailyPlan | None) -> None:
        self._plan = plan
        self.update()

    @staticmethod
    def _short_name(full: str) -> str:
        parts = (full or "").strip().split()
        if not parts:
            return "?"
        if len(parts) == 1:
            return parts[0][:12]
        # Keep surname (or last two if short particle like "De", "Da", "Van")
        if len(parts) >= 3 and len(parts[-2]) <= 3:
            return f"{parts[-2]} {parts[-1]}"[:14]
        return parts[-1][:12]

    def _layout_starters(self, starters: list[du.DailyRow]) -> list[tuple[du.DailyRow, float, float]]:
        # Group starters sharing the same pos_idx so multiple CBs / CMFs / CFs spread cleanly across width
        groups: dict[int, list[du.DailyRow]] = {}
        for row in starters[:11]:
            groups.setdefault(row.pos_idx, []).append(row)

        placed: list[list] = []
        for pos_idx, rows in groups.items():
            bx, by = self._POS_COORDS.get(pos_idx, (0.50, 0.46))
            k = len(rows)
            if k == 1:
                placed.append([rows[0], bx, by])
            elif k == 2:
                spread = 0.21 if pos_idx in (1, 4, 5, 8, 12) else 0.15
                xs = [max(0.13, bx - spread), min(0.87, bx + spread)]
                for r, x in zip(rows, xs):
                    placed.append([r, x, by])
            elif k == 3:
                xs = [0.20, 0.50, 0.80]
                for r, x in zip(rows, xs):
                    placed.append([r, x, by])
            else:
                for idx, r in enumerate(rows):
                    frac = idx / float(max(1, k - 1))
                    placed.append([r, 0.13 + 0.74 * frac, by])

        # Gentle collision-repulsion pass so player pills never overlap
        min_dx, min_dy = 0.19, 0.115
        for _ in range(12):
            for i in range(len(placed)):
                for j in range(i + 1, len(placed)):
                    dx = placed[j][1] - placed[i][1]
                    dy = placed[j][2] - placed[i][2]
                    if abs(dx) < min_dx and abs(dy) < min_dy:
                        if abs(dx) >= abs(dy):
                            push = (min_dx - abs(dx)) * 0.52
                            sgn = 1.0 if dx >= 0 else -1.0
                            placed[i][1] = max(0.11, min(0.89, placed[i][1] - sgn * push))
                            placed[j][1] = max(0.11, min(0.89, placed[j][1] + sgn * push))
                        else:
                            push = (min_dy - abs(dy)) * 0.52
                            sgn = 1.0 if dy >= 0 else -1.0
                            placed[i][2] = max(0.08, min(0.91, placed[i][2] - sgn * push))
                            placed[j][2] = max(0.08, min(0.91, placed[j][2] + sgn * push))
        return [(r, x, y) for r, x, y in placed]

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        # Header strip
        hdr_h = 28
        p.fillRect(0, 0, w, hdr_h, QColor("#1e242c"))
        p.setPen(QColor("#eceff4"))
        hf = QFont()
        hf.setBold(True)
        hf.setPointSize(9)
        p.setFont(hf)
        if self._plan:
            starters = [r for r in self._plan.rows if r.is_starter][:11] or self._plan.rows[:11]
            avg_ovr = int(round(sum(r.est_ovr for r in starters) / max(1, len(starters))))
            title = f"{self._plan.team_name}  |  {self._plan.formation}  |  XI OVR: {avg_ovr}"
        else:
            starters = []
            title = "Tactical Pitch Preview (Starting XI)"
        p.drawText(QRectF(8, 0, w - 16, hdr_h), Qt.AlignVCenter | Qt.AlignLeft, title)

        # Footer legend
        foot_h = 22
        p.fillRect(0, h - foot_h, w, foot_h, QColor("#1e242c"))
        lf = QFont()
        lf.setPointSize(8)
        p.setFont(lf)
        lx = 10
        for col, lbl in (
            ("#f5b041", "GK"),
            ("#2980b9", "Matched"),
            ("#e67e22", "Reuse Free Agent"),
            ("#27ae60", "New"),
        ):
            p.setBrush(QBrush(QColor(col)))
            p.setPen(Qt.NoPen)
            p.drawEllipse(lx, h - foot_h + 6, 10, 10)
            p.setPen(QColor("#d8dee9"))
            p.drawText(lx + 14, h - 6, lbl)
            lx += 26 + len(lbl) * 6

        # Pitch canvas
        pad = 10
        rx, ry = pad, hdr_h + pad
        rw, rh = max(40, w - 2 * pad), max(60, h - hdr_h - foot_h - 2 * pad)
        p.fillRect(0, hdr_h, w, h - hdr_h - foot_h, QColor("#1b4d2e"))

        # Alternating mowed grass stripes
        stripes = 10
        sh = rh / float(stripes)
        for i in range(stripes):
            c = QColor("#256b3d") if i % 2 == 0 else QColor("#215f36")
            p.fillRect(QRectF(rx, ry + i * sh, rw, sh + 1), c)

        # Pitch lines
        line_pen = QPen(QColor(255, 255, 255, 190), 1.6)
        p.setPen(line_pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(rx, ry, rw, rh))
        # Halfway line + center circle
        mid_y = ry + rh * 0.5
        p.drawLine(QPointF(rx, mid_y), QPointF(rx + rw, mid_y))
        cr = min(rw, rh) * 0.13
        p.drawEllipse(QPointF(rx + rw * 0.5, mid_y), cr, cr)
        # Top & bottom penalty areas + 6-yard boxes
        pen_w, pen_h = rw * 0.56, rh * 0.16
        six_w, six_h = rw * 0.28, rh * 0.06
        p.drawRect(QRectF(rx + (rw - pen_w) * 0.5, ry, pen_w, pen_h))
        p.drawRect(QRectF(rx + (rw - six_w) * 0.5, ry, six_w, six_h))
        p.drawRect(QRectF(rx + (rw - pen_w) * 0.5, ry + rh - pen_h, pen_w, pen_h))
        p.drawRect(QRectF(rx + (rw - six_w) * 0.5, ry + rh - six_h, six_w, six_h))

        if not starters:
            p.setPen(QColor(235, 245, 235, 200))
            p.drawText(QRectF(rx, ry, rw, rh), Qt.AlignCenter, "Click Auto or Manual on any club\nto preview its Starting XI")
            return

        # Draw each of the 11 starters
        num_font = QFont()
        num_font.setBold(True)
        num_font.setPointSize(9)
        name_font = QFont()
        name_font.setBold(True)
        name_font.setPointSize(8)
        sub_font = QFont()
        sub_font.setPointSize(7)

        for row, nx, ny in self._layout_starters(starters):
            cx = rx + rw * nx
            cy = ry + rh * ny
            rad = 12.5

            if row.pos_idx == 0:
                fill = QColor("#f5b041")
            elif row.status == "matched":
                fill = QColor("#2980b9")
            elif row.status == "reuse":
                fill = QColor("#e67e22")
            else:
                fill = QColor("#27ae60")

            # Shadow
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 90))
            p.drawEllipse(QPointF(cx + 1.5, cy + 2.0), rad, rad)

            # Jersey circle
            p.setBrush(QBrush(fill))
            p.setPen(QPen(QColor("#ffffff"), 1.8))
            p.drawEllipse(QPointF(cx, cy), rad, rad)

            # Shirt number
            p.setFont(num_font)
            p.setPen(QColor("#ffffff"))
            p.drawText(QRectF(cx - rad, cy - rad, rad * 2, rad * 2), Qt.AlignCenter, str(row.shirt_num))

            # Name pill below circle
            sname = self._short_name(row.live.name)
            pos_txt = POS_NAMES[row.pos_idx] if 0 <= row.pos_idx < len(POS_NAMES) else "CM"
            pill_w = max(58.0, len(sname) * 6.2 + 10.0)
            pill_rect = QRectF(cx - pill_w * 0.5, cy + rad + 2, pill_w, 24)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(15, 20, 26, 205))
            p.drawRoundedRect(pill_rect, 4, 4)

            p.setFont(name_font)
            p.setPen(QColor("#ffffff"))
            p.drawText(QRectF(pill_rect.x(), pill_rect.y() + 1, pill_rect.width(), 12), Qt.AlignCenter, sname)

            p.setFont(sub_font)
            p.setPen(QColor("#a3be8c"))
            p.drawText(
                QRectF(pill_rect.x(), pill_rect.y() + 12, pill_rect.width(), 11),
                Qt.AlignCenter,
                f"{pos_txt} · {row.est_ovr}",
            )


class ManualLinkDialog(QDialog):
    """Dialog to paste a FotMob or Transfermarkt URL/ID manually for a club."""

    def __init__(self, parent, title_label: str, existing_link: str = ""):
        super().__init__(parent)
        self.setWindowTitle(f"Manual Link — {title_label}")
        self.resize(560, 170)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"Paste FotMob ID/URL or Transfermarkt URL for <b>{title_label}</b>:"))
        self.url_edit = QLineEdit(existing_link)
        self.url_edit.setPlaceholderText(
            "e.g. https://www.fotmob.com/teams/9825/overview/arsenal  or  9825  or  Transfermarkt URL"
        )
        v.addWidget(self.url_edit)
        self.cb_save = QCheckBox("Remember this link for future Auto loads")
        self.cb_save.setChecked(True)
        v.addWidget(self.cb_save)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Load from Link")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def link_text(self) -> str:
        return self.url_edit.text().strip()

    def remember(self) -> bool:
        return self.cb_save.isChecked()


class ManualLeagueLinksDialog(QDialog):
    """Dialog to paste manual FotMob / Transfermarkt links for clubs in a league (one per row)."""

    def __init__(self, parent, league_label: str, clubs: list[tuple[int, str]], saved_links: dict):
        super().__init__(parent)
        self.setWindowTitle(f"Manual League Links — {league_label}")
        self.resize(780, 520)
        self.clubs = clubs
        v = QVBoxLayout(self)
        v.addWidget(QLabel(
            f"Paste FotMob ID/URL or Transfermarkt URL for any club(s) in <b>{league_label}</b> "
            "(leave blank to skip or use Auto):"
        ))
        self.table = QTableWidget(len(clubs), 2)
        self.table.setHorizontalHeaderLabels(["Club", "Manual FotMob / Transfermarkt Link or ID"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._edits: list[QLineEdit] = []
        for r, (tid, tname) in enumerate(clubs):
            self.table.setItem(r, 0, QTableWidgetItem(f"{tname} ({tid})"))
            prev = saved_links.get(f"fl:{tid}", {})
            prev_val = str(prev.get("url") or prev.get("fotmob_id") or "")
            le = QLineEdit(prev_val)
            le.setPlaceholderText("FotMob URL/ID or Transfermarkt URL...")
            self._edits.append(le)
            self.table.setCellWidget(r, 1, le)
        v.addWidget(self.table, 1)

        self.cb_save = QCheckBox("Remember pasted links for future Auto loads")
        self.cb_save.setChecked(True)
        v.addWidget(self.cb_save)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Update Clubs with Links")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def links_map(self) -> dict[int, str]:
        out: dict[int, str] = {}
        for (tid, _tname), le in zip(self.clubs, self._edits):
            txt = le.text().strip()
            if txt:
                out[tid] = txt
        return out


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
    """Daily Updater with League [Auto][Manual] and per-club [Auto][Manual] loaders + batch apply."""

    def __init__(self, main_win):
        super().__init__()
        self.win = main_win
        self.live_squad: ds.LiveSquad | None = None
        self.plan: du.DailyPlan | None = None
        self._league_groups: list[tuple[str, str, list[int]]] = []
        self._checked_tids: set[int] = set()
        self._visible_tids: list[int] = []
        self._saved_links: dict = ds.load_links()
        self._populating = False

        # Top source bar
        top_bar = QHBoxLayout()
        self.src_cb = QComboBox()
        for label, key in (
            ("Transfermarkt (main) > FotMob (backup) > browser", 1),
        ):
            self.src_cb.addItem(label, key)
        self.cb_stats = QCheckBox("Also overwrite abilities of matched FL 2027 players")
        top_bar.addWidget(QLabel("Default Auto Source:"))
        top_bar.addWidget(self.src_cb)
        top_bar.addSpacing(12)
        self.lineup_cb = QComboBox()
        self.lineup_cb.addItem("Last XI (most recent match)", ds.LINEUP_LAST)
        self.lineup_cb.addItem(f"Average of last {ds.LINEUP_MATCHES} matches", ds.LINEUP_AVG)
        tip = (
            "Which Starting XI the game uses after the update.\n"
            "Last XI: the lineup and formation of the club's most recent match.\n"
            f"Average of last {ds.LINEUP_MATCHES} matches: the most used formation of those matches and, "
            "slot by slot, the player who started there most often (ties go to the most recent starter).\n"
            "The XI is placed in the game's formation-slot order. Bench: 1 GK, 4 DEF, 3 MID, 3 FWD "
            "(most involved players first), then the rest of the squad."
        )
        self.lineup_cb.setToolTip(tip)
        lbl_lineup = QLabel("Play with:")
        lbl_lineup.setToolTip(tip)
        top_bar.addWidget(lbl_lineup)
        top_bar.addWidget(self.lineup_cb)
        top_bar.addSpacing(12)
        self.cb_instant = QCheckBox("Apply instantly after download")
        self.cb_instant.setChecked(True)
        self.cb_instant.setToolTip(
            "When a club is loaded with Auto/Manual, write its squad (best XI + bench) to the game right away "
            "(files are backed up first). Untick to only preview and press APPLY yourself."
        )
        top_bar.addWidget(self.cb_instant)
        top_bar.addSpacing(12)
        top_bar.addWidget(self.cb_stats)
        top_bar.addStretch(1)

        # Division level: keep each club's ratings realistic for the division it plays in
        level_bar = QHBoxLayout()
        self.cb_fit = QCheckBox("Fit ratings to the club's division")
        self.cb_fit.setChecked(True)
        level_tip = (
            "The stars a club gets in the game come from its best 11 players. FL rates many lower-division "
            "players like top-flight ones, so after the update every player of the club is moved by the same "
            "amount until the club's level (average of its best 11) falls between the weakest and the strongest "
            "club of its league.\n"
            "Level as: 'Own league' compares with the club's own league. For a club with no league in the game "
            "(e.g. a third-tier club), pick a league and how many divisions below it the club plays "
            f"(about {du.DIVISION_GAP} OVR per division). The choice is remembered per club."
        )
        self.cb_fit.setToolTip(level_tip)
        self.level_cb = QComboBox()
        self.level_cb.setToolTip(level_tip)
        self.level_cb.setMinimumWidth(240)
        make_searchable(self.level_cb)
        self.level_below = QSpinBox()
        self.level_below.setRange(0, 4)
        self.level_below.setSuffix(" division(s) below")
        self.level_below.setToolTip(level_tip)
        level_bar.addWidget(self.cb_fit)
        level_bar.addSpacing(12)
        level_bar.addWidget(QLabel("Level as:"))
        level_bar.addWidget(self.level_cb)
        level_bar.addWidget(self.level_below)
        level_bar.addStretch(1)

        # Left panel: League [Auto][Manual] + Per-club table [✓][Club][Auto][Manual]
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)

        self.league_filter = QLineEdit(placeholderText="Filter leagues (e.g. Chile, Premier, Argentina)...")
        self.league_filter.textChanged.connect(self._fill_league_combo)
        lv.addWidget(self.league_filter)

        # League name + [Auto] [Manual] right next to it
        lg_row = QHBoxLayout()
        self.league_cb = QComboBox()
        self.league_cb.currentIndexChanged.connect(self.fill_teams)
        self.b_league_auto = QPushButton("Auto")
        self.b_league_auto.setToolTip("Auto-load & update ALL clubs in this league")
        self.b_league_auto.setStyleSheet(
            "QPushButton{background:#1565c0;color:white;font-weight:bold;padding:4px 10px;border-radius:4px}"
            "QPushButton:hover{background:#1976d2}"
        )
        self.b_league_auto.clicked.connect(self.auto_load_league)
        self.b_league_manual = QPushButton("Manual")
        self.b_league_manual.setToolTip("Open manual links window for clubs in this league")
        self.b_league_manual.setStyleSheet("padding:4px 10px;")
        self.b_league_manual.clicked.connect(self.manual_load_league)
        lg_row.addWidget(self.league_cb, 1)
        lg_row.addWidget(self.b_league_auto)
        lg_row.addWidget(self.b_league_manual)
        lv.addLayout(lg_row)

        # Club filter + quick check controls
        cf_row = QHBoxLayout()
        self.filter_edit = QLineEdit(placeholderText="Filter clubs in league...")
        self.filter_edit.textChanged.connect(self.fill_teams)
        b_sel_all = QPushButton("All")
        b_sel_all.setToolTip("Check all visible clubs")
        b_sel_all.clicked.connect(self.select_visible_league)
        b_clr = QPushButton("None")
        b_clr.setToolTip("Clear all checked clubs")
        b_clr.clicked.connect(self.clear_all_checked)
        cf_row.addWidget(self.filter_edit, 1)
        cf_row.addWidget(b_sel_all)
        cf_row.addWidget(b_clr)
        lv.addLayout(cf_row)

        # Per-club table: [✓] [Club] [Auto] [Manual]
        self.team_table = QTableWidget(0, 4)
        self.team_table.setHorizontalHeaderLabels(["", "Club", "Auto", "Manual"])
        self.team_table.verticalHeader().setVisible(False)
        self.team_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.team_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.team_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.team_table.setColumnWidth(0, 28)
        self.team_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.team_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self.team_table.setColumnWidth(2, 62)
        self.team_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.team_table.setColumnWidth(3, 68)
        self.team_table.itemChanged.connect(self._on_table_check_changed)
        lv.addWidget(self.team_table, 1)

        self.b_batch = QPushButton("BATCH UPDATE CHECKED (0)")
        self.b_batch.setMinimumHeight(38)
        self.b_batch.setStyleSheet(
            "QPushButton{background:#1565c0;color:white;font-weight:bold;border-radius:6px;padding:6px 12px}"
            "QPushButton:hover{background:#1976d2}"
        )
        self.b_batch.clicked.connect(self.batch_update_checked)
        lv.addWidget(self.b_batch)

        # Right panel: Tactical Pitch + Dry-run squad table + Apply + Log
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)

        self.preview_lbl = QLabel("Click Auto or Manual on any club to preview its live squad, or Auto/Manual on a league.")
        self.preview_lbl.setStyleSheet("font-weight:bold;")
        rv.addWidget(self.preview_lbl)

        self.pitch = TacticalPitchWidget()
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Slot", "XI", "Live player", "Pos", "No.", "Est. OVR", "FL 2027 Match"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)

        preview_sp = QSplitter(Qt.Horizontal)
        preview_sp.addWidget(self.pitch)
        preview_sp.addWidget(self.table)
        preview_sp.setSizes([420, 440])
        rv.addWidget(preview_sp, 1)

        act_row = QHBoxLayout()
        act_row.addStretch(1)
        b_apply = QPushButton("APPLY PREVIEWED CLUB TO FL 2027")
        b_apply.setMinimumHeight(42)
        b_apply.setStyleSheet(
            "QPushButton{background:#2e7d32;color:white;font-weight:bold;border-radius:6px;padding:6px 18px}"
            "QPushButton:hover{background:#388e3c}"
        )
        b_apply.clicked.connect(self.apply_update)
        act_row.addWidget(b_apply)
        rv.addLayout(act_row)

        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumHeight(140)
        rv.addWidget(self.log)

        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([450, 780])

        root = QVBoxLayout(self)
        root.addLayout(top_bar)
        root.addLayout(level_bar)
        root.addWidget(sp, 1)

    def on_session_loaded(self) -> None:
        self._checked_tids.clear()
        self._saved_links = ds.load_links()
        self._build_league_groups()
        self._fill_league_combo()
        self._fill_level_combo()
        self._update_checked_ui()

    def _build_league_groups(self) -> None:
        self._league_groups.clear()
        sess = self.win.session
        if not sess:
            return
        db = sess.db
        assigned_tids: set[int] = set()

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

        others = [tid for tid in db.teams if tid not in assigned_tids]
        others.sort(key=lambda tid: db.teams[tid].name.lower())

        for k, lbl, tids, _ in leagues:
            self._league_groups.append((k, lbl, tids))
        for k, lbl, tids, _ in nationals:
            self._league_groups.append((k, lbl, tids))
        if others:
            self._league_groups.append(("other", f"Other Clubs / Unassigned ({len(others)})", others))
        all_tids = sorted(db.teams.keys(), key=lambda tid: db.teams[tid].name.lower())
        self._league_groups.append(("all", f"All Teams ({len(all_tids)})", all_tids))

    def _fill_level_combo(self) -> None:
        self.level_cb.clear()
        self.level_cb.addItem("Own league (auto)", None)
        sess = self.win.session
        if not sess:
            return
        db = sess.db
        leagues = [c for c in db.competitions.values() if c.is_league and db.comp_teams.get(c.id)]
        for c in sorted(leagues, key=lambda c: (c.display_name("es") or c.code).lower()):
            self.level_cb.addItem(f"{c.display_name('es') or c.code} ({c.id})", c.id)

    def _level_args(self, tid: int) -> dict:
        """build_daily_plan arguments for the division level of a club (remembered per club)."""
        if not self.cb_fit.isChecked():
            return {"fit_level": False}
        ref = self.level_cb.currentData()
        below = self.level_below.value()
        if ref is not None:
            du.save_level_ref(tid, ref, below)
            return {"level_ref": ref, "level_below": below}
        saved = du.load_level_refs().get(str(tid))
        db = self.win.session.db
        own = db.team_comp.get(tid)
        if saved and (own is None or du.division_range(db, tid) is None):
            return {"level_ref": saved.get("ref"), "level_below": int(saved.get("below", 0))}
        return {}

    def _fill_league_combo(self) -> None:
        q = self.league_filter.text().strip().lower()
        cur_key = self.league_cb.currentData()
        self.league_cb.blockSignals(True)
        self.league_cb.clear()
        restore_idx = 0
        for key, lbl, _tids in self._league_groups:
            if q and q not in lbl.lower():
                continue
            self.league_cb.addItem(lbl, key)
            if key == cur_key:
                restore_idx = self.league_cb.count() - 1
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
        self.team_table.setRowCount(0)
        self._visible_tids = []
        sess = self.win.session
        if sess:
            q = self.filter_edit.text().strip().lower()
            tids = self._current_league_tids()
            filtered = []
            for tid in tids:
                t = sess.db.teams.get(tid)
                if t is None:
                    continue
                if q and q not in t.name.lower() and q not in str(tid):
                    continue
                filtered.append((tid, t.name))
                if len(filtered) >= 250:
                    break
            self._visible_tids = [tid for tid, _ in filtered]
            self.team_table.setRowCount(len(filtered))
            for r, (tid, tname) in enumerate(filtered):
                chk = QTableWidgetItem()
                chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                chk.setCheckState(Qt.Checked if tid in self._checked_tids else Qt.Unchecked)
                chk.setData(Qt.UserRole, tid)
                self.team_table.setItem(r, 0, chk)

                has_link = f"fl:{tid}" in self._saved_links
                lbl = f"{tname} ({tid})" + (" ★" if has_link else "")
                name_it = QTableWidgetItem(lbl)
                name_it.setData(Qt.UserRole, tid)
                self.team_table.setItem(r, 1, name_it)

                b_auto = QPushButton("Auto")
                b_auto.setStyleSheet("padding:2px 6px;")
                b_auto.clicked.connect(lambda _=False, t_id=tid: self.auto_load_club(t_id))
                self.team_table.setCellWidget(r, 2, b_auto)

                b_man = QPushButton("Manual")
                b_man.setStyleSheet("padding:2px 6px;")
                b_man.clicked.connect(lambda _=False, t_id=tid: self.manual_load_club(t_id))
                self.team_table.setCellWidget(r, 3, b_man)
                self.team_table.setRowHeight(r, 28)
        self._populating = False

    def _on_table_check_changed(self, item: QTableWidgetItem) -> None:
        if self._populating or item.column() != 0:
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
        self.b_batch.setText(f"BATCH UPDATE CHECKED ({len(self._checked_tids)})")

    def select_visible_league(self) -> None:
        self._populating = True
        for r in range(self.team_table.rowCount()):
            it = self.team_table.item(r, 0)
            if it is not None:
                it.setCheckState(Qt.Checked)
                self._checked_tids.add(int(it.data(Qt.UserRole)))
        self._populating = False
        self._update_checked_ui()

    def clear_all_checked(self) -> None:
        self._checked_tids.clear()
        self._populating = True
        for r in range(self.team_table.rowCount()):
            it = self.team_table.item(r, 0)
            if it is not None:
                it.setCheckState(Qt.Unchecked)
        self._populating = False
        self._update_checked_ui()

    def _mode(self) -> int:
        return int(self.src_cb.currentData())

    def _lineup_mode(self) -> str:
        return self.lineup_cb.currentData() or ds.LINEUP_LAST

    def _browser_fetch(self, tid: int, team_name: str, manual_link: str = "", auto: bool = False) -> ds.LiveSquad | None:
        from .browser_source import BrowserSourceDialog
        from . import sofascore as sf
        saved = self._saved_links.get(f"fl:{tid}", {})
        sofa = self._saved_links.get(f"sofa:{tid}", {})
        tm_link = ""
        if saved.get("source") == "transfermarkt" and saved.get("slug") and saved.get("id"):
            tm_link = "tm:%s:%s" % (saved["slug"], saved["id"])
        manual = manual_link.strip()
        sofa_id = int(sofa.get("id") or 0)
        if manual:
            sid = sf.parse_sofa_url(manual)
            if sid:
                sofa_id = sid
            elif ds.parse_tm_url(manual):
                tm_link = manual
        manual_other = bool(manual) and not sf.parse_sofa_url(manual)
        if auto and not manual_other:
            dlg = BrowserSourceDialog(self, team_name, self._lineup_mode(), sofa_id=sofa_id, tm_link=tm_link,
                                      auto_search=True)
        else:
            link = manual or tm_link or str(saved.get("url") or saved.get("id") or saved.get("fotmob_id") or "")
            dlg = BrowserSourceDialog(self, team_name, self._lineup_mode(), auto_link=link, first_site=1)
        if dlg.exec() != QDialog.Accepted or dlg.squad is None:
            return None
        sid = sf.parse_sofa_url(dlg.used_url)
        if sid:
            ds.save_link(f"sofa:{tid}", sid, team_name, source="sofascore")
            self._saved_links = ds.load_links()
        else:
            self._save_manual_link(tid, team_name, dlg.used_url)
        return dlg.squad

    def _fetch_from_link_or_auto(self, tid: int, team_name: str, mode: int, manual_link: str = "") -> ds.LiveSquad | None:
        if mode in (3, 4):
            return self._browser_fetch(tid, team_name, manual_link, auto=(mode == 4))
        if mode == 1:
            # Main: Transfermarkt. Backup: FotMob (straight from the program). Last resort: the browser window.
            for src, label in ((1, "Transfermarkt"), (0, "FotMob")):
                try:
                    sq = self._fetch_plain(tid, team_name, src, manual_link if src == 1 else "")
                    if sq is not None and len(sq.members) >= 14:
                        if src == 0:
                            sq.source += " [backup: Transfermarkt failed]"
                        return sq
                    raise ValueError("no squad" if sq is None else "only %d players" % len(sq.members))
                except Exception as exc:  # noqa: BLE001
                    self.win.set_status(f"{label} failed ({str(exc)[:70]}); trying the next source...")
                    QApplication.processEvents()
            return self._browser_fetch(tid, team_name, manual_link, auto=False)
        return self._fetch_plain(tid, team_name, mode, manual_link)

    def _fetch_plain(self, tid: int, team_name: str, mode: int, manual_link: str = "") -> ds.LiveSquad | None:
        link = manual_link.strip()
        if not link:
            saved = self._saved_links.get(f"fl:{tid}", {})
            if saved.get("source") == "transfermarkt" and saved.get("slug") and saved.get("id"):
                return ds.fetch_transfermarkt_team(saved["slug"], int(saved["id"]), use_cache=True, lineup_mode=self._lineup_mode())
            link = str(saved.get("url") or saved.get("id") or saved.get("fotmob_id") or "").strip()

        if link:
            # Auto-detect Transfermarkt vs FotMob from the pasted link
            tm = ds.parse_tm_url(link)
            if tm:
                return ds.fetch_transfermarkt_team(tm[0], tm[1], use_cache=True, lineup_mode=self._lineup_mode())
            fid = ds.parse_fotmob_id(link)
            if fid:
                return ds.fetch_fotmob_team(fid, use_cache=True, lineup_mode=self._lineup_mode())

        if mode == 0:
            hit = ds._best_fotmob_match(team_name)
            if not hit:
                return None
            return ds.fetch_fotmob_team(hit[0], use_cache=True, lineup_mode=self._lineup_mode())
        hits = ds.search_transfermarkt_team(team_name)
        if not hits:
            return None
        return ds.fetch_transfermarkt_team(hits[0][0], hits[0][1], use_cache=True, lineup_mode=self._lineup_mode())

    def _save_manual_link(self, tid: int, team_name: str, link: str) -> None:
        tm = ds.parse_tm_url(link)
        if tm:
            ds.save_link(f"fl:{tid}", tm[1], team_name, source="transfermarkt", slug=tm[0])
        else:
            fid = ds.parse_fotmob_id(link)
            if fid:
                ds.save_link(f"fl:{tid}", fid, team_name, source="fotmob")
        self._saved_links = ds.load_links()

    def auto_load_club(self, tid: int) -> None:
        sess = self.win.session
        if not sess or tid not in sess.db.teams:
            return
        team = sess.db.teams[tid]
        mode = self._mode()
        try:
            self.win.set_status(f"Auto-loading {team.name}...")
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
                self.live_squad = self._fetch_from_link_or_auto(tid, team.name, mode)
                if self.live_squad is None:
                    QMessageBox.warning(
                        self,
                        "Auto Load",
                        f"Could not auto-match '{team.name}'. Click 'Manual' next to it to paste its FotMob or Transfermarkt URL.",
                    )
                    return
            self._show_club_plan(tid, team.name, self.live_squad)
        except Exception as exc:
            QMessageBox.critical(self, "Auto Load Error", str(exc))

    def manual_load_club(self, tid: int) -> None:
        sess = self.win.session
        if not sess or tid not in sess.db.teams:
            return
        team = sess.db.teams[tid]
        prev = self._saved_links.get(f"fl:{tid}", {})
        prev_txt = str(prev.get("url") or prev.get("fotmob_id") or "")
        dlg = ManualLinkDialog(self, team.name, prev_txt)
        if dlg.exec() != QDialog.Accepted:
            return
        link = dlg.link_text()
        if not link:
            return
        try:
            if dlg.remember():
                self._save_manual_link(tid, team.name, link)
            self.win.set_status(f"Loading {team.name} from manual link...")
            QApplication.processEvents()
            sq = self._fetch_from_link_or_auto(tid, team.name, self._mode(), manual_link=link)
            if sq is None:
                QMessageBox.warning(self, "Manual Link", "Could not parse a valid FotMob or Transfermarkt link.")
                return
            self.live_squad = sq
            self._show_club_plan(tid, team.name, sq)
            self.fill_teams()
        except Exception as exc:
            QMessageBox.critical(self, "Manual Link Error", str(exc))

    def _show_club_plan(self, tid: int, team_name: str, sq: ds.LiveSquad) -> None:
        self.plan = du.build_daily_plan(self.win.session, tid, sq, **self._level_args(tid))
        self.pitch.set_plan(self.plan)
        self.preview_lbl.setText(
            f"Preview: {team_name} ({tid}) — {len(self.plan.rows)} players from {self.plan.source_name} ({self.plan.formation})"
        )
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
        self.log.setPlainText(
            f"Loaded {len(self.plan.rows)} players for {team_name} ({self.plan.source_name}, {self.plan.formation})."
            + (f"\n{self.plan.level_note}" if self.plan.level_note else "")
            + "".join("\n[WARN] " + w for w in self.plan.warnings)
        )
        self.win.set_status(f"Dry-run ready for {team_name}.")
        if self.cb_instant.isChecked():
            self.apply_update()

    def auto_load_league(self) -> None:
        """Auto-fetch & update all clubs in the currently selected league."""
        sess = self.win.session
        if not sess:
            return
        tids = [tid for tid in self._current_league_tids() if tid in sess.db.teams]
        if not tids:
            return
        lg_lbl = self.league_cb.currentText()
        ans = QMessageBox.question(
            self,
            "Auto Load Whole League",
            f"Auto-fetch and update all {len(tids)} clubs in '{lg_lbl}'?",
        )
        if ans != QMessageBox.Yes:
            return
        self._run_batch(tids)

    def manual_load_league(self) -> None:
        """Open Manual League Links dialog to paste links for clubs in the selected league."""
        sess = self.win.session
        if not sess:
            return
        tids = [tid for tid in self._current_league_tids() if tid in sess.db.teams]
        if not tids:
            return
        clubs = [(tid, sess.db.teams[tid].name) for tid in tids]
        dlg = ManualLeagueLinksDialog(self, self.league_cb.currentText(), clubs, self._saved_links)
        if dlg.exec() != QDialog.Accepted:
            return
        lmap = dlg.links_map()
        if not lmap:
            return
        if dlg.cb_save.isChecked():
            for tid, link in lmap.items():
                self._save_manual_link(tid, sess.db.teams[tid].name, link)
        self._run_batch(list(lmap.keys()), manual_links=lmap)
        self.fill_teams()

    def apply_update(self) -> None:
        if not self.win.session or not self.plan:
            QMessageBox.information(self, "Daily Updater", "Click Auto or Manual on a club first.")
            return
        try:
            lines = du.apply_daily_plan(
                self.win.session,
                self.plan,
                update_existing_stats=self.cb_stats.isChecked(),
                save_now=True,
            )
            lines += ["[WARN] " + w for w in self.plan.warnings]
            self.log.setPlainText("\n".join(lines))
            self.win.set_status(f"Daily update saved for {self.plan.team_name}.")
        except Exception as exc:
            QMessageBox.critical(self, "Apply Error", str(exc))

    def batch_update_checked(self) -> None:
        sess = self.win.session
        if not sess:
            return
        tids = [tid for tid in self._checked_tids if tid in sess.db.teams]
        if not tids:
            QMessageBox.information(self, "Batch Update", "Check 1 or more clubs first, or click Auto next to the league.")
            return
        self._run_batch(tids)

    def _run_batch(self, tids: list[int], manual_links: dict[int, str] | None = None) -> None:
        sess = self.win.session
        if not sess or not tids:
            return
        mode = self._mode()
        ai_map: dict[str, ds.LiveSquad] = {}
        if mode == 2 and not manual_links:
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
            self.win.set_status(f"Daily Updater ({idx}/{len(tids)}): {tname}...")
            QApplication.processEvents()
            try:
                mlink = (manual_links or {}).get(tid, "")
                if mode == 2 and not mlink:
                    sq = ai_map.get(du._norm(tname))
                else:
                    sq = self._fetch_from_link_or_auto(tid, tname, mode, manual_link=mlink)
                if sq is None or not (getattr(sq, "members", None) or getattr(sq, "players", None)):
                    logs.append(f"[SKIP] {tname} ({tid}): no live squad found (use Manual link).")
                    continue
                plan = du.build_daily_plan(sess, tid, sq, claimed_pids=claimed, **self._level_args(tid))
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
                logs.extend(f"[WARN] {tname}: {w}" for w in plan.warnings)
                ok_count += 1
            except Exception as exc:
                logs.append(f"[ERR] {tname} ({tid}): {exc}")

        if ok_count > 0:
            saved = sess.save()
            logs.append(f"Done: {ok_count}/{len(tids)} club(s) updated. Saved {len(saved)} file(s).")
        else:
            logs.append("Done: no clubs were updated.")
        self.log.setPlainText("\n".join(logs))
        self.win.set_status(f"Daily Updater finished ({ok_count}/{len(tids)} clubs updated).")
