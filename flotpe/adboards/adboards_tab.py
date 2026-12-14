"""Adboards tab: browse/preview LED adboards (in-memory via PyAV), create & inject custom adboards, and assign them."""

from __future__ import annotations

import os

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSlider,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core import adboards as ab
from ..core.session import sider_dir_for
from ..searchable import make_searchable

COMP_COLS = ["Competition", "comp_id", "Adboard", "Status"]
TEAM_COLS = ["Club (home)", "team_id", "Adboard", "Status"]
PAT_COLS = ["Pattern", "Source", "Used by"]
ALL_LEAGUES = -1


def _pil_to_pixmap(img: Image.Image) -> QPixmap:
    rgb = img.convert("RGB")
    w, h = rgb.size
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, w, h, w * 3, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


class CustomAdboardDialog(QDialog):
    """Create a custom LED adboard (.usm + XML + model + collision) from images or video."""

    def __init__(self, parent, patterns: list[str], default_base: str = "p_global"):
        super().__init__(parent)
        self.setWindowTitle("Create & Inject Custom Adboard")
        self.resize(520, 420)
        self.image_paths: list[str] = []
        self.video_path: str = ""

        v = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit("fl_custom_01")
        self.name_edit.setPlaceholderText("e.g. fl_chile_2027 (letters, digits, _ or -)")
        form.addRow("Pattern name:", self.name_edit)

        self.base_combo = make_searchable(QComboBox())
        for p in patterns:
            self.base_combo.addItem(p)
        idx = self.base_combo.findText(default_base)
        if idx >= 0:
            self.base_combo.setCurrentIndex(idx)
        form.addRow("Base pattern (model & size):", self.base_combo)
        v.addLayout(form)

        # Source mode: Images vs Video
        mode_row = QHBoxLayout()
        self.rb_imgs = QRadioButton("Images (PNG / JPG / WEBP — static or animated loop)")
        self.rb_vid = QRadioButton("Video (MP4 / WEBM / AVI / MOV)")
        self.rb_imgs.setChecked(True)
        self.rb_imgs.toggled.connect(self._toggle_mode)
        mode_row.addWidget(self.rb_imgs)
        mode_row.addWidget(self.rb_vid)
        v.addLayout(mode_row)

        # Images controls
        self.imgs_box = QWidget()
        iv = QVBoxLayout(self.imgs_box)
        iv.setContentsMargins(0, 0, 0, 0)
        self.img_list = QListWidget()
        iv.addWidget(self.img_list, 1)
        ib = QHBoxLayout()
        b_add = QPushButton("Add images...")
        b_add.clicked.connect(self._add_images)
        b_rm = QPushButton("Remove selected")
        b_rm.clicked.connect(self._rm_image)
        ib.addWidget(b_add)
        ib.addWidget(b_rm)
        ib.addStretch(1)
        ib.addWidget(QLabel("Seconds per image:"))
        self.sec_spin = QDoubleSpinBox()
        self.sec_spin.setRange(0.5, 30.0)
        self.sec_spin.setValue(4.0)
        self.sec_spin.setSingleStep(0.5)
        ib.addWidget(self.sec_spin)
        iv.addLayout(ib)
        v.addWidget(self.imgs_box, 1)

        # Video controls
        self.vid_box = QWidget()
        vv = QHBoxLayout(self.vid_box)
        vv.setContentsMargins(0, 0, 0, 0)
        self.vid_edit = QLineEdit(readOnly=True, placeholderText="Select a video file (.mp4, .webm, .avi, .mov)...")
        b_vid = QPushButton("Browse video...")
        b_vid.clicked.connect(self._pick_video)
        vv.addWidget(self.vid_edit, 1)
        vv.addWidget(b_vid)
        v.addWidget(self.vid_box)

        hint = QLabel(
            "Tip: Export a frame PNG from the preview of your base pattern (e.g. p_global = 1024×96) "
            "to match its exact aspect ratio before designing your custom strip."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#8b95a5")
        v.addWidget(hint)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("Create && Inject")
        btns.accepted.connect(self._validate_and_accept)
        btns.rejected.connect(self.reject)
        v.addWidget(btns)

        self._toggle_mode()

    def _toggle_mode(self) -> None:
        imgs = self.rb_imgs.isChecked()
        self.imgs_box.setVisible(imgs)
        self.vid_box.setVisible(not imgs)

    def _add_images(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Select adboard image(s)", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        for f in files:
            self.image_paths.append(f)
            self.img_list.addItem(os.path.basename(f))

    def _rm_image(self) -> None:
        r = self.img_list.currentRow()
        if 0 <= r < len(self.image_paths):
            self.image_paths.pop(r)
            self.img_list.takeItem(r)

    def _pick_video(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "Select adboard video", "", "Videos (*.mp4 *.webm *.avi *.mov *.mkv)"
        )
        if f:
            self.video_path = f
            self.vid_edit.setText(f)

    def _validate_and_accept(self) -> None:
        name = self.name_edit.text().strip()
        if not name or name.lower() == "config" or not ab._SAFE_PAT_RE.match(name):
            QMessageBox.warning(self, "Custom Adboard", "Enter a valid pattern name (letters, digits, '_' or '-').")
            return
        if self.rb_imgs.isChecked() and not self.image_paths:
            QMessageBox.warning(self, "Custom Adboard", "Add at least one image.")
            return
        if self.rb_vid.isChecked() and not self.video_path:
            QMessageBox.warning(self, "Custom Adboard", "Select a video file.")
            return
        self.accept()


class AdboardsTab(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.data: ab.AdboardData | None = None
        self.dirty = False
        self.target_ids: list[int] = []
        self.pat_names: list[str] = []
        self._preview_pat: str = ""
        self._preview_frames: list[tuple[int, Image.Image]] = []
        self._preview_info: tuple[int, int, int] = (0, 0, 0)
        self._preview_cache: dict[str, tuple[list[tuple[int, Image.Image]], tuple[int, int, int]]] = {}

        v = QVBoxLayout(self)
        info = QLabel(
            "Browse and preview LED adboards (bill patterns) from Data\\dt90_x64.cpk and Sider livecpk packs, "
            "create & inject custom adboards from PNG/JPG/video, and assign them to any competition (comp_id) "
            "or club (home team). Saved to livecpk\\FLOTPE\\common\\bg\\model\\bg\\bill\\config\\config.xml."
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
        self.ttable.setColumnWidth(0, 250)
        self.ttable.setColumnWidth(1, 70)
        self.ttable.setColumnWidth(2, 190)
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

        # Right side: available patterns + instant multi-frame preview + custom creator
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.pq = QLineEdit()
        self.pq.setPlaceholderText("Filter patterns (e.g. premier, libertadores, global, custom)...")
        self.pq.textChanged.connect(self.fill_patterns)
        self.pq.returnPressed.connect(self.assign_selected)
        rv.addWidget(self.pq)

        self.ptable = self._table(PAT_COLS)
        self.ptable.setColumnWidth(0, 200)
        self.ptable.setColumnWidth(1, 65)
        self.ptable.currentCellChanged.connect(lambda r, *_: self._pattern_selected(r))
        self.ptable.cellDoubleClicked.connect(lambda *_: self.assign_selected())
        rv.addWidget(self.ptable, 1)

        # Preview area
        self.preview_meta = QLabel("Select a pattern above to inspect its in-game LED video frames.")
        self.preview_meta.setStyleSheet("font-weight:bold; color:#cbd5e1")
        rv.addWidget(self.preview_meta)

        self.preview_lbl = QLabel("No preview loaded")
        self.preview_lbl.setAlignment(Qt.AlignCenter)
        self.preview_lbl.setMinimumHeight(96)
        self.preview_lbl.setMaximumHeight(130)
        self.preview_lbl.setStyleSheet("QLabel{background:#12141a;color:#9aa3b2;border:1px solid #2b303b;border-radius:4px;padding:4px}")
        rv.addWidget(self.preview_lbl)

        pctrl = QHBoxLayout()
        self.b_prev_f = QPushButton("◀")
        self.b_prev_f.setFixedWidth(30)
        self.b_prev_f.clicked.connect(lambda: self._step_frame(-1))
        self.frame_slider = QSlider(Qt.Horizontal)
        self.frame_slider.setRange(0, 0)
        self.frame_slider.valueChanged.connect(self._show_frame)
        self.b_next_f = QPushButton("▶")
        self.b_next_f.setFixedWidth(30)
        self.b_next_f.clicked.connect(lambda: self._step_frame(1))
        self.b_export_png = QPushButton("Export PNG template")
        self.b_export_png.setToolTip("Save the current frame at exact native resolution to design your own custom adboard.")
        self.b_export_png.clicked.connect(self.export_frame_png)
        pctrl.addWidget(self.b_prev_f)
        pctrl.addWidget(self.frame_slider, 1)
        pctrl.addWidget(self.b_next_f)
        pctrl.addWidget(self.b_export_png)
        rv.addLayout(pctrl)

        rb = QHBoxLayout()
        self.b_assign = QPushButton("← Assign to selected")
        self.b_assign.clicked.connect(self.assign_selected)
        self.b_custom = QPushButton("+ Create custom adboard...")
        self.b_custom.setToolTip("Build a new .usm adboard from PNG/JPG images or video and inject it into livecpk\\FLOTPE.")
        self.b_custom.clicked.connect(self.create_custom)
        self.count_lbl = QLabel("")
        rb.addWidget(self.b_assign)
        rb.addWidget(self.b_custom)
        rb.addWidget(self.count_lbl, 1)
        rv.addLayout(rb)
        split.addWidget(right)
        split.setSizes([660, 560])
        v.addWidget(split, 1)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(85)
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
        self._preview_cache.clear()
        self._preview_frames = []
        self._preview_pat = ""
        self.log.clear()
        if not s:
            self.data = None
            self.fill_targets()
            self.fill_patterns()
            return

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

        self._reload_adboard_data()

    def _reload_adboard_data(self) -> None:
        s = self.main.session
        if not s:
            return
        sider = sider_dir_for(s.game_dir)
        try:
            self.data = ab.load_adboards(s.game_dir, sider)
            n_game = sum(1 for p in self.data.patterns.values() if p.source == "game")
            n_pack = sum(1 for p in self.data.patterns.values() if p.source == "pack")
            n_cust = sum(1 for p in self.data.patterns.values() if p.source in ("custom", "kitlab"))
            self._log(
                f"Loaded {len(self.data.patterns)} adboard patterns "
                f"(game: {n_game}, pack: {n_pack}, custom/KitLab: {n_cust}) · base config: {self.data.config_source or 'not found'}."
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
            return "(custom / unused in base)"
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
                display = f"{label} ({comp.code})" if comp.code and comp.code != label else label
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
                    status, shown = "Modified (FLOTPE)", eff
                elif is_gen:
                    status, shown = "Competition default (FLOTPE)", "(competition's adboard)"
                elif eff:
                    status, shown = "Base club rule", eff
                else:
                    status, shown = "Uses competition's adboard", "(competition's adboard)"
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
        self.ptable.blockSignals(True)
        self.ptable.setRowCount(0)
        self.pat_names = []
        if not self.data:
            self.count_lbl.setText("")
            self.ptable.blockSignals(False)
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
        self.ptable.blockSignals(False)

    def _selected_target(self) -> int | None:
        r = self.ttable.currentRow()
        return self.target_ids[r] if 0 <= r < len(self.target_ids) else None

    def _selected_pattern(self) -> str | None:
        r = self.ptable.currentRow()
        return self.pat_names[r] if 0 <= r < len(self.pat_names) else None

    def _pattern_selected(self, row: int) -> None:
        if not (0 <= row < len(self.pat_names)):
            return
        pat = self.pat_names[row]
        if pat == self._preview_pat:
            return
        self._load_preview(pat)

    def _load_preview(self, pat: str) -> None:
        s = self.main.session
        if not s:
            return
        self._preview_pat = pat
        if pat in self._preview_cache:
            self._preview_frames, self._preview_info = self._preview_cache[pat]
        else:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                sider = sider_dir_for(s.game_dir)
                frames, info = ab.decode_preview_frames(s.game_dir, sider, pat, max_frames=30)
                self._preview_cache[pat] = (frames, info)
                self._preview_frames, self._preview_info = frames, info
            except Exception as exc:
                self._preview_frames = []
                self._preview_info = (0, 0, 0)
                self.preview_meta.setText(f"{pat} — preview unavailable")
                self.preview_lbl.setPixmap(QPixmap())
                self.preview_lbl.setText(str(exc))
                self.frame_slider.setRange(0, 0)
                return
            finally:
                QApplication.restoreOverrideCursor()

        self.frame_slider.blockSignals(True)
        self.frame_slider.setRange(0, max(0, len(self._preview_frames) - 1))
        self.frame_slider.setValue(0)
        self.frame_slider.blockSignals(False)
        self._show_frame(0)

    def _step_frame(self, delta: int) -> None:
        if not self._preview_frames:
            return
        nxt = (self.frame_slider.value() + delta) % len(self._preview_frames)
        self.frame_slider.setValue(nxt)

    def _show_frame(self, idx: int) -> None:
        if not (0 <= idx < len(self._preview_frames)):
            return
        w, h, total = self._preview_info
        fi, img = self._preview_frames[idx]
        total_secs = total / 30.0 if total else 0.0
        at_secs = fi / 30.0
        self.preview_meta.setText(
            f"{self._preview_pat} · {w}×{h} px · {total} frames (~{total_secs:.0f}s) · sample {idx + 1}/{len(self._preview_frames)} (at {at_secs:.0f}s)"
        )
        pm = _pil_to_pixmap(img)
        avail_w = max(320, self.preview_lbl.width() - 10)
        avail_h = max(72, self.preview_lbl.height() - 10)
        self.preview_lbl.setPixmap(pm.scaled(avail_w, avail_h, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._preview_frames:
            self._show_frame(self.frame_slider.value())

    def export_frame_png(self) -> None:
        if not self._preview_frames:
            QMessageBox.information(self, "Export PNG", "Select a pattern with a loaded preview first.")
            return
        idx = self.frame_slider.value()
        _fi, img = self._preview_frames[idx]
        default_name = f"{self._preview_pat}_{img.size[0]}x{img.size[1]}.png"
        path, _ = QFileDialog.getSaveFileName(self, "Save adboard PNG template", default_name, "PNG Image (*.png)")
        if path:
            img.save(path, format="PNG")
            self._log(f"Exported template PNG ({img.size[0]}×{img.size[1]}) to {path}")

    def create_custom(self) -> None:
        s = self.main.session
        if not s or not self.data or not self.data.patterns:
            QMessageBox.information(self, "Custom Adboard", "Load a game folder first.")
            return
        default_base = self._selected_pattern() or ("p_global" if "p_global" in self.data.patterns else next(iter(self.data.patterns)))
        dlg = CustomAdboardDialog(self, list(self.data.patterns.keys()), default_base=default_base)
        if dlg.exec() != QDialog.Accepted:
            return

        name = dlg.name_edit.text().strip()
        base = dlg.base_combo.currentText().strip()
        sider = sider_dir_for(s.game_dir)

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ht = ab._read_pattern_movie_head_tail(s.game_dir, sider, base, max_head=2 << 20)
            if not ht:
                raise FileNotFoundError(f"Could not read base pattern '{base}' video.")
            w, h, _ = ab.usm_info(ht[0])

            if dlg.rb_imgs.isChecked():
                secs = float(dlg.sec_spin.value())
                slides = [(Image.open(p), secs) for p in dlg.image_paths]
                m1v = ab.encode_images_to_m1v(slides, w, h)
            else:
                m1v = ab.encode_video_to_m1v(dlg.video_path, w, h)

            out_dir = ab.create_custom_adboard(s.game_dir, sider, name, base, m1v, w, h)
            self._preview_cache.pop(name, None)
            self._log(f"Created & injected custom adboard '{name}' ({w}×{h}, base={base}) in {out_dir}")

            # Refresh patterns while preserving unsaved assignment edits
            saved_own_c = dict(self.data.own_comps)
            saved_own_t = dict(self.data.own_teams)
            saved_gen = set(self.data.generic_teams)
            self._reload_adboard_data()
            if self.data:
                self.data.own_comps.update(saved_own_c)
                self.data.own_teams.update(saved_own_t)
                self.data.generic_teams.update(saved_gen)
                self.fill_targets()

            if name in self.pat_names:
                row = self.pat_names.index(name)
                self.ptable.selectRow(row)
                self._load_preview(name)
            QMessageBox.information(
                self,
                "Custom Adboard Created",
                f"Custom adboard '{name}' ({w}×{h}) was injected into livecpk\\FLOTPE.\n\n"
                "Now select a competition or club on the left and click '← Assign to selected' + 'Save adboards'.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Custom Adboard Error", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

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
