"""Kits Studio tab (Qt) for FL: OTPE — 2D/3D 2048x2048 FTEX editor, Photo-to-Kit, Blender, Sider config.txt."""

import os

from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core import ftex, kit_preview, kitreg
from ..core.session import APP_DATA_DIR, LIVECPK_ROOT_NAME, ensure_sider_livecpk_root
from . import blender_studio, kit21, kit3d, kitmaker, kitphoto


def _pil_to_pixmap(img: Image.Image) -> QPixmap:
    rgb = img.convert("RGBA")
    data = rgb.tobytes("raw", "RGBA")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 4, QImage.Format_RGBA8888)
    return QPixmap.fromImage(qimg.copy())


class Kit3DCanvas(QLabel):
    """Interactive drag-to-turn 3D kit preview widget."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(420, 480)
        self.setStyleSheet("background:#2c3038; border:1px solid #444;")
        self.yaw = 0.0
        self._last_x = None
        self._model = None
        self._kit: Image.Image | None = None
        self.mode_3d = True

    def set_kit(self, img: Image.Image) -> None:
        self._kit = img.convert("RGBA")
        self.redraw()

    def redraw(self) -> None:
        if self._kit is None:
            return
        if not self.mode_3d:
            preview = kit_preview.render_front_back(self._kit, "en")
            pm = _pil_to_pixmap(preview).scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.setPixmap(pm)
            return
        if self._model is None:
            self._model = kit3d.Model()
        w = max(240, min(520, self.width()))
        h = max(320, min(620, self.height()))
        arr = self._model.render(self._kit, self.yaw, w, h)
        qimg = QImage(arr.data, w, h, w * 3, QImage.Format_RGB888)
        self.setPixmap(QPixmap.fromImage(qimg.copy()))

    def mousePressEvent(self, ev):
        if self.mode_3d and ev.button() == Qt.LeftButton:
            self._last_x = ev.position().x()

    def mouseMoveEvent(self, ev):
        if self.mode_3d and self._last_x is not None:
            dx = ev.position().x() - self._last_x
            self._last_x = ev.position().x()
            self.yaw = (self.yaw + dx * 0.8) % 360.0
            self.redraw()

    def mouseReleaseEvent(self, ev):
        self._last_x = None


class KitsTab(QWidget):
    """Kit Studio for SP Football Life 2027 (Sider Kitserver + CPK FTEX + Blender + Photo-to-Kit)."""

    def __init__(self, main_win):
        super().__init__()
        self.win = main_win
        self.work_dir = os.path.join(APP_DATA_DIR, "kit-work")
        os.makedirs(self.work_dir, exist_ok=True)
        self.work_png = os.path.join(self.work_dir, "active_kit.png")
        self._watch_mtime = 0.0
        self.current_kit: Image.Image = kit21.plain_kit()
        self.current_cfg: dict[str, str] = dict(kitmaker.DEFAULT_CONFIG)

        # Top selector bar
        top = QHBoxLayout()
        self.team_filter = QLineEdit(placeholderText="Filter team...")
        self.team_filter.textChanged.connect(self.fill_teams)
        self.team_cb = QComboBox()
        self.team_cb.setMinimumWidth(260)
        self.team_cb.currentIndexChanged.connect(self._on_team_or_slot_changed)
        self.slot_cb = QComboBox()
        self.slot_cb.addItems(["p1", "p2", "p3", "p4", "g1", "g2"])
        self.slot_cb.currentIndexChanged.connect(self._on_team_or_slot_changed)
        b_load = QPushButton("Load from FL 2027")
        b_load.clicked.connect(self.load_from_game)
        top.addWidget(QLabel("Team:"))
        top.addWidget(self.team_filter)
        top.addWidget(self.team_cb, 1)
        top.addWidget(QLabel("Slot:"))
        top.addWidget(self.slot_cb)
        top.addWidget(b_load)

        # Left: preview + view buttons
        left = QWidget()
        lv = QVBoxLayout(left)
        self.canvas = Kit3DCanvas()
        lv.addWidget(self.canvas, 1)

        view_row = QHBoxLayout()
        self.rb_3d = QRadioButton("3D (drag to turn)")
        self.rb_3d.setChecked(True)
        self.rb_2d = QRadioButton("2D Front/Back")
        self.rb_3d.toggled.connect(self._toggle_view)
        view_row.addWidget(self.rb_3d)
        view_row.addWidget(self.rb_2d)
        for lbl, deg in (("Front", 0.0), ("Back", 180.0), ("Left", 90.0), ("Right", 270.0)):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, d=deg: self._set_yaw(d))
            view_row.addWidget(b)
        lv.addLayout(view_row)

        # Right: actions + Sider config.txt editor
        right = QWidget()
        rv = QVBoxLayout(right)

        gb_tex = QGroupBox("Kit Texture (2048×2048 FTEX)")
        tv = QVBoxLayout(gb_tex)
        r1 = QHBoxLayout()
        b_plain = QPushButton("New Plain Kit...")
        b_plain.clicked.connect(self.new_plain_kit)
        b_png = QPushButton("Import PNG / FTEX...")
        b_png.clicked.connect(self.import_texture)
        r1.addWidget(b_plain)
        r1.addWidget(b_png)
        tv.addLayout(r1)

        r2 = QHBoxLayout()
        b_photo = QPushButton("Generate from Jersey Photo...")
        b_photo.clicked.connect(self.generate_from_photo)
        b_blender = QPushButton("Open in Blender 3D")
        b_blender.clicked.connect(self.open_in_blender)
        r2.addWidget(b_photo)
        r2.addWidget(b_blender)
        tv.addLayout(r2)

        r3 = QHBoxLayout()
        b_export = QPushButton("Export PNG...")
        b_export.clicked.connect(self.export_png)
        b_uv = QPushButton("Save UV Test Kit...")
        b_uv.clicked.connect(self.save_uv_test)
        r3.addWidget(b_export)
        r3.addWidget(b_uv)
        tv.addLayout(r3)
        rv.addWidget(gb_tex)

        gb_cfg = QGroupBox("Sider Kitserver config.txt")
        form = QFormLayout(gb_cfg)
        self.sp_collar = QSpinBox(); self.sp_collar.setRange(1, 130); self.sp_collar.setValue(1)
        self.sp_shirt_model = QComboBox(); self.sp_shirt_model.addItems(["144", "151", "160", "176"])
        self.sp_tight = QComboBox(); self.sp_tight.addItems(["0 (Normal)", "1 (Tight)"])
        self.sp_name_on = QComboBox(); self.sp_name_on.addItems(["0 (On)", "1 (Off)"])
        self.sp_name_y = QSpinBox(); self.sp_name_y.setRange(0, 39); self.sp_name_y.setValue(13)
        self.sp_name_sz = QSpinBox(); self.sp_name_sz.setRange(0, 20); self.sp_name_sz.setValue(9)
        self.sp_num_y = QSpinBox(); self.sp_num_y.setRange(0, 29); self.sp_num_y.setValue(19)
        self.sp_num_sz = QSpinBox(); self.sp_num_sz.setRange(0, 28); self.sp_num_sz.setValue(25)
        self.sp_short_side = QComboBox(); self.sp_short_side.addItems(["0 (Left)", "1 (Right)"])
        form.addRow("Collar (1-130):", self.sp_collar)
        form.addRow("Shirt Model:", self.sp_shirt_model)
        form.addRow("Tight Kit:", self.sp_tight)
        form.addRow("Back Name:", self.sp_name_on)
        form.addRow("Name Y / Size:", self._pair(self.sp_name_y, self.sp_name_sz))
        form.addRow("Back Number Y / Size:", self._pair(self.sp_num_y, self.sp_num_sz))
        form.addRow("Shorts Number Side:", self.sp_short_side)
        rv.addWidget(gb_cfg)

        b_install = QPushButton("INSTALL IN SIDER KITSERVER (FL 2027)")
        b_install.setMinimumHeight(48)
        b_install.setStyleSheet(
            "QPushButton{background:#1565c0;color:white;font-weight:bold;border-radius:6px;padding:8px}"
            "QPushButton:hover{background:#1976d2}"
        )
        b_install.clicked.connect(self.install_in_sider)
        rv.addWidget(b_install)
        b_fix = QPushButton("FIX KITS OF NEW CLUBS (UniformParameter.bin)")
        b_fix.setToolTip(
            "Registers every club with Kitserver kits but no entry in UniformParameter.bin.\n"
            "Without it Sider's kits.lua says 'the team is unlicensed. Disabling kits.'"
        )
        b_fix.clicked.connect(self.fix_new_club_kits)
        rv.addWidget(b_fix)
        rv.addStretch(1)

        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([640, 440])

        root = QVBoxLayout(self)
        root.addLayout(top)
        root.addWidget(sp, 1)

        self.canvas.set_kit(self.current_kit)
        self._timer = QTimer(self)
        self._timer.setInterval(1200)
        self._timer.timeout.connect(self._poll_blender_file)
        self._timer.start()

    @staticmethod
    def _pair(w1, w2):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(w1)
        h.addWidget(w2)
        return box

    def on_session_loaded(self) -> None:
        self.fill_teams()

    def fill_teams(self) -> None:
        self.team_cb.blockSignals(True)
        self.team_cb.clear()
        sess = self.win.session
        if sess:
            q = self.team_filter.text().strip().lower()
            for t in sorted(sess.db.teams.values(), key=lambda x: x.name.lower()):
                if q and q not in t.name.lower() and q not in str(t.team_id):
                    continue
                self.team_cb.addItem(f"{t.name} ({t.team_id})", t.team_id)
        self.team_cb.blockSignals(False)
        if self.team_cb.count() > 0:
            self.load_from_game(silent=True)

    def _on_team_or_slot_changed(self) -> None:
        if self.win.session and self.team_cb.currentData() is not None:
            self.load_from_game(silent=True)

    def _toggle_view(self) -> None:
        self.canvas.mode_3d = self.rb_3d.isChecked()
        self.canvas.redraw()

    def _set_yaw(self, deg: float) -> None:
        self.rb_3d.setChecked(True)
        self.canvas.yaw = deg
        self.canvas.redraw()

    def _apply_cfg_to_ui(self, cfg: dict[str, str]) -> None:
        self.current_cfg = dict(cfg)
        self.sp_collar.setValue(int(cfg.get("Collar", "1") or 1))
        idx = self.sp_shirt_model.findText(str(cfg.get("ShirtModel", "144")))
        if idx >= 0:
            self.sp_shirt_model.setCurrentIndex(idx)
        self.sp_tight.setCurrentIndex(1 if str(cfg.get("TightKit", "0")) == "1" else 0)
        self.sp_name_on.setCurrentIndex(1 if str(cfg.get("Name", "0")) == "1" else 0)
        self.sp_name_y.setValue(int(cfg.get("NameY", "13") or 13))
        self.sp_name_sz.setValue(int(cfg.get("NameSize", "9") or 9))
        self.sp_num_y.setValue(int(cfg.get("BackNumberY", "19") or 19))
        self.sp_num_sz.setValue(int(cfg.get("BackNumberSize", "25") or 25))
        self.sp_short_side.setCurrentIndex(1 if str(cfg.get("ShortsNumberSide", "0")) == "1" else 0)

    def _collect_cfg(self) -> dict[str, str]:
        cfg = dict(self.current_cfg)
        cfg["Collar"] = str(self.sp_collar.value())
        cfg["WinterCollar"] = str(self.sp_collar.value())
        cfg["ShirtModel"] = self.sp_shirt_model.currentText()
        cfg["TightKit"] = str(self.sp_tight.currentIndex())
        cfg["Name"] = str(self.sp_name_on.currentIndex())
        cfg["NameY"] = str(self.sp_name_y.value())
        cfg["NameSize"] = str(self.sp_name_sz.value())
        cfg["BackNumberY"] = str(self.sp_num_y.value())
        cfg["BackNumberSize"] = str(self.sp_num_sz.value())
        cfg["ShortsNumberSide"] = str(self.sp_short_side.currentIndex())
        return cfg

    def load_from_game(self, silent: bool = False) -> None:
        sess = self.win.session
        tid = self.team_cb.currentData()
        if not sess or tid is None:
            return
        slot = self.slot_cb.currentText()
        alt = {
            "p1": ("p1", "1st"),
            "p2": ("p2", "2nd"),
            "p3": ("p3", "3rd"),
            "p4": ("p4", "4th"),
            "g1": ("g1", "gk1st"),
            "g2": ("g2", "gk2nd"),
        }.get(slot, (slot,))
        entries = sess.kits.list_kits(int(tid))
        chosen = next((e for e in entries if e.slot.lower() in alt), None) or (entries[0] if entries else None)
        if chosen is None:
            if not silent:
                QMessageBox.information(self, "Kits", f"No kit found for team {tid} slot {slot}.")
            else:
                self.win.set_status(f"No kit found for team {tid} (slot {slot}).")
            return
        img = sess.kits.load_image(chosen)
        if img is None:
            if not silent:
                QMessageBox.warning(self, "Kits", "Failed to decode kit FTEX texture.")
            return
        self.current_kit = img.convert("RGBA")
        if self.current_kit.size != (2048, 2048):
            self.current_kit = self.current_kit.resize((2048, 2048), Image.LANCZOS)
        self.canvas.set_kit(self.current_kit)
        cfg_p = chosen.config_path or (os.path.join(os.path.dirname(chosen.disk_path), "config.txt") if chosen.disk_path else "")
        if cfg_p and os.path.isfile(cfg_p):
            self._apply_cfg_to_ui(kitmaker.parse_config(cfg_p))
        self.win.set_status(f"Loaded kit {chosen.label} ({chosen.source}: {chosen.where}) for team {tid}.")

    def new_plain_kit(self) -> None:
        c = QColorDialog.getColor(parent=self, title="Choose Shirt Base Colour")
        if not c.isValid():
            return
        self.current_kit = kit21.plain_kit(shirt_rgb=(c.red(), c.green(), c.blue()))
        self.canvas.set_kit(self.current_kit)

    def import_texture(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Import Kit Texture", "", "Images / FTEX (*.png *.jpg *.webp *.ftex)")
        if not p:
            return
        try:
            with open(p, "rb") as fh:
                raw = fh.read()
            img = ftex.to_image(raw) if p.lower().endswith(".ftex") else Image.open(p)
            self.current_kit = img.convert("RGBA").resize((2048, 2048), Image.LANCZOS)
            self.canvas.set_kit(self.current_kit)
            self.win.set_status(f"Imported texture: {os.path.basename(p)}")
        except Exception as exc:
            QMessageBox.critical(self, "Import error", str(exc))

    def generate_from_photo(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Select Jersey Front Photo", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if not p:
            return
        try:
            photo = Image.open(p)
            self.current_kit = kitphoto.generate_kit_from_photo(photo)
            self.canvas.set_kit(self.current_kit)
            self.win.set_status(f"Generated 2048×2048 FL 2027 kit from {os.path.basename(p)}.")
        except Exception as exc:
            QMessageBox.critical(self, "Photo-to-Kit error", str(exc))

    def open_in_blender(self) -> None:
        exe = blender_studio.find_blender()
        if not exe:
            QMessageBox.warning(self, "Blender not found", "Install Blender 4.x/5.x to use the 3D Paint Studio.")
            return
        self.current_kit.save(self.work_png, "PNG")
        self._watch_mtime = os.path.getmtime(self.work_png)
        blender_studio.launch(exe, self.work_png, self.work_dir)
        self.win.set_status("Opened kit in Blender 3D — press 'Save to FL: OTPE' in Blender to reload here.")

    def _poll_blender_file(self) -> None:
        if not os.path.isfile(self.work_png) or not self._watch_mtime:
            return
        try:
            mt = os.path.getmtime(self.work_png)
            if mt > self._watch_mtime + 0.1:
                self._watch_mtime = mt
                self.current_kit = Image.open(self.work_png).convert("RGBA")
                self.canvas.set_kit(self.current_kit)
                self.win.set_status("Reloaded edited kit from Blender.")
        except OSError:
            pass

    def export_png(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Export 2048×2048 Kit PNG", "fl2027_kit.png", "PNG (*.png)")
        if p:
            self.current_kit.save(p, "PNG")
            self.win.set_status(f"Exported {p}")

    def save_uv_test(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Save UV Test Kit", "FLOTPE_UV_test_2048.png", "PNG (*.png)")
        if p:
            kit21.uv_test_kit().save(p, "PNG")
            self.win.set_status(f"Saved UV test kit to {p}")

    def install_in_sider(self) -> None:
        sess = self.win.session
        tid = self.team_cb.currentData()
        if not sess or tid is None:
            QMessageBox.information(self, "Install", "Open FL 2027 and select a team first.")
            return
        if not sess.sider_dir:
            QMessageBox.warning(self, "Sider missing", "SiderAddons folder not found in this Football Life installation.")
            return
        team = sess.db.teams.get(int(tid))
        slot = self.slot_cb.currentText()
        try:
            out = kitmaker.install_kit_to_sider(
                sess.sider_dir,
                int(tid),
                team.name if team else f"team_{tid}",
                slot,
                self.current_kit,
                self._collect_cfg(),
            )
            sess.kits.refresh_sider_map()
            # Register the club in UniformParameter.bin, or kits.lua disables its kits in game.
            kitreg.write_club_kits(sess, int(tid), kitreg.read_sider_slots(sess.kits.sider_map.get(int(tid), "")))
            ensure_sider_livecpk_root(sess.sider_dir, LIVECPK_ROOT_NAME)
            self.win.set_status(f"Installed kit to {out}")
            QMessageBox.information(
                self, "Kit Installed",
                f"Saved FTEX + config.txt to:\n{out}\n\nClub registered in UniformParameter.bin.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Install error", str(exc))

    def fix_new_club_kits(self) -> None:
        sess = self.win.session
        if not sess:
            QMessageBox.information(self, "Fix kits", "Open FL 2027 first.")
            return
        try:
            fixed = kitreg.repair_all(sess)
            if sess.sider_dir:
                ensure_sider_livecpk_root(sess.sider_dir, LIVECPK_ROOT_NAME)
        except Exception as exc:
            QMessageBox.critical(self, "Fix kits", str(exc))
            return
        if fixed:
            names = ", ".join(
                f"{t} {sess.db.teams[t].name}" if t in sess.db.teams else str(t) for t in fixed
            )
            msg = f"Registered {len(fixed)} clubs in UniformParameter.bin:\n{names}"
        else:
            msg = "Every club with Kitserver kits is already registered in UniformParameter.bin."
        self.win.set_status(msg.splitlines()[0])
        QMessageBox.information(self, "Fix kits", msg)
