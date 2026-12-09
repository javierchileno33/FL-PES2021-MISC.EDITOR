"""Faces tab (Qt) for FL: OTPE — Fox Engine FPK/FTEX browser & Photo-to-Face Maker."""

import os

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from . import facemaker, fpk


def _pil_to_pm(img: Image.Image, ignore_alpha: bool = True) -> QPixmap:
    """Convert PIL Image to QPixmap.

    Fox Engine face_bsm_alp.ftex stores a hair/beard mask in the alpha channel (0 on skin!),
    so previewing face textures as opaque RGB avoids hiding the skin.
    """
    if ignore_alpha:
        rgb = img.convert("RGB")
        q = QImage(rgb.tobytes("raw", "RGB"), rgb.width, rgb.height, rgb.width * 3, QImage.Format_RGB888)
    else:
        rgba = img.convert("RGBA")
        q = QImage(rgba.tobytes("raw", "RGBA"), rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888)
    return QPixmap.fromImage(q.copy())


class FacesTab(QWidget):
    """Browse real faces in FL 2027 (livecpk + 01_smkdb_fa*.cpk) and bake/install custom photo faces."""

    def __init__(self, main_win):
        super().__init__()
        self.win = main_win
        self.face_index: fpk.FaceIndex | None = None
        self.current_pid: int | None = None
        self.current_albedo: Image.Image | None = None
        self.donor_pid: int | None = None

        # Left: searchable player list
        left = QWidget()
        lv = QVBoxLayout(left)
        self.search = QLineEdit(placeholderText="Search player name or ID...")
        self.search.textChanged.connect(self.fill_players)
        self.only_real = QCheckBox("Only players with real face in FL 2027")
        self.only_real.setChecked(True)
        self.only_real.toggled.connect(self.fill_players)
        self.plist = QListWidget()
        self.plist.currentItemChanged.connect(self.on_player_selected)
        lv.addWidget(QLabel("FL 2027 Players"))
        lv.addWidget(self.search)
        lv.addWidget(self.only_real)
        lv.addWidget(self.plist, 1)

        # Right: texture viewer + FPK info + Photo-to-Face Maker
        right = QWidget()
        rv = QVBoxLayout(right)

        top_bar = QHBoxLayout()
        self.tex_cb = QComboBox()
        for lbl, rel in fpk.FACE_TEXTURES:
            self.tex_cb.addItem(lbl, rel)
        self.tex_cb.currentIndexChanged.connect(self.refresh_texture)
        self.cb_alpha = QCheckBox("Apply alpha channel (mask)")
        self.cb_alpha.setChecked(False)
        self.cb_alpha.setToolTip("Fox Engine face_bsm_alp.ftex uses alpha=0 for skin and alpha=255 for hair/beard mask.")
        self.cb_alpha.toggled.connect(self.refresh_texture)
        b_export = QPushButton("Export Texture PNG...")
        b_export.clicked.connect(self.export_texture)
        b_replace = QPushButton("Replace face_bsm_alp from PNG...")
        b_replace.clicked.connect(self.replace_from_png)
        top_bar.addWidget(QLabel("Texture:"))
        top_bar.addWidget(self.tex_cb)
        top_bar.addWidget(self.cb_alpha)
        top_bar.addStretch(1)
        top_bar.addWidget(b_export)
        top_bar.addWidget(b_replace)
        rv.addLayout(top_bar)

        self.preview = QLabel("Select a player to inspect their Fox Engine face texture.")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(420, 420)
        self.preview.setStyleSheet("background:#22252b; color:#ccc; border:1px solid #444;")
        rv.addWidget(self.preview, 1)

        gb_maker = QGroupBox("Photo-to-Face Maker (Fox Engine FTEX + livecpk\\FLOTPE)")
        mv = QVBoxLayout(gb_maker)
        mrow = QHBoxLayout()
        self.cb_skin = QCheckBox("Match skin tone (YCbCr)")
        self.cb_skin.setChecked(True)
        b_photo = QPushButton("Generate Face from Portrait Photo...")
        b_photo.clicked.connect(self.bake_from_photo)
        b_install = QPushButton("Install Face in livecpk\\FLOTPE")
        b_install.setStyleSheet("background:#2e7d32;color:white;font-weight:bold;padding:6px 14px;")
        b_install.clicked.connect(self.install_face)
        mrow.addWidget(self.cb_skin)
        mrow.addWidget(b_photo)
        mrow.addWidget(b_install)
        mv.addLayout(mrow)
        rv.addWidget(gb_maker)

        self.info = QPlainTextEdit(readOnly=True)
        self.info.setMaximumHeight(110)
        rv.addWidget(self.info)

        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([320, 860])

        root = QVBoxLayout(self)
        root.addWidget(sp, 1)

    def on_session_loaded(self) -> None:
        sess = self.win.session
        if not sess:
            return
        self.face_index = fpk.FaceIndex(sess.game_files)
        if not self.face_index.face_ids:
            self.only_real.setChecked(False)
        self.fill_players()

    def fill_players(self) -> None:
        self.plist.clear()
        sess = self.win.session
        if not sess or not self.face_index:
            return
        q = self.search.text().strip().lower()
        only_real = self.only_real.isChecked()
        shown = 0
        for pid, p in sess.db.players.items():
            has_face = pid in self.face_index.face_ids
            if only_real and not has_face:
                continue
            if q and q not in p.name.lower() and q not in str(pid):
                continue
            tag = " [FACE]" if has_face else ""
            it = QListWidgetItem(f"{p.name} ({pid}){tag}")
            it.setData(Qt.UserRole, pid)
            self.plist.addItem(it)
            shown += 1
            if shown >= 500:
                break

    def on_player_selected(self) -> None:
        it = self.plist.currentItem()
        if not it or not self.face_index:
            return
        self.current_pid = int(it.data(Qt.UserRole))
        self.donor_pid = self.current_pid if self.current_pid in self.face_index.face_ids else None
        self.refresh_texture()
        fpk_info = self.face_index.inspect_player_fpk(self.current_pid)
        src = self.face_index.sources.get(self.current_pid, "No real face (uses generic/edit face)")
        lines = [
            f"Player ID: {self.current_pid}  |  Source: {src}",
            f"face.fpk: {'Valid' if fpk_info['valid'] else 'Missing'} ({fpk_info['size']} B)  |  Assets: {', '.join(fpk_info['assets']) or 'none'}",
        ]
        self.info.setPlainText("\n".join(lines))

    def refresh_texture(self) -> None:
        if not self.face_index or self.current_pid is None:
            return
        rel = self.tex_cb.currentData()
        img = self.face_index.read_texture(self.current_pid, rel)
        if img is None:
            self.current_albedo = None
            self.preview.setPixmap(QPixmap())
            self.preview.setText(f"No {self.tex_cb.currentText()} found for player {self.current_pid}.")
            return
        if rel.endswith("face_bsm_alp.ftex"):
            self.current_albedo = img.convert("RGBA")
        ignore_alpha = (not self.cb_alpha.isChecked()) and (not rel.endswith("hair_parts_bsm_alp.ftex"))
        pm = _pil_to_pm(img, ignore_alpha=ignore_alpha).scaled(
            self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self.preview.setPixmap(pm)

    def export_texture(self) -> None:
        if not self.face_index or self.current_pid is None:
            return
        rel = self.tex_cb.currentData()
        img = self.face_index.read_texture(self.current_pid, rel)
        if img is None:
            QMessageBox.information(self, "Export", "No texture available for this player.")
            return
        p, _ = QFileDialog.getSaveFileName(self, "Export Face Texture", f"face_{self.current_pid}.png", "PNG (*.png)")
        if p:
            img.save(p, "PNG")
            self.win.set_status(f"Exported {p}")

    def replace_from_png(self) -> None:
        if self.current_pid is None:
            return
        p, _ = QFileDialog.getOpenFileName(self, "Select Replacement face_bsm_alp PNG", "", "Images (*.png *.jpg *.webp)")
        if not p:
            return
        self.current_albedo = Image.open(p).convert("RGBA")
        pm = _pil_to_pm(self.current_albedo).scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(pm)
        self.win.set_status("Loaded custom face albedo PNG — click 'Install Face in livecpk\\FLOTPE' to apply.")

    def bake_from_photo(self) -> None:
        if not self.face_index or self.current_pid is None:
            return
        p, _ = QFileDialog.getOpenFileName(self, "Select Frontal Portrait Photo", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if not p:
            return
        donor_id = self.donor_pid or (next(iter(self.face_index.face_ids), None))
        if donor_id is None:
            QMessageBox.warning(self, "No donor face", "Could not find a donor face_bsm_alp.ftex in FL 2027.")
            return
        donor_img = self.face_index.read_texture(donor_id)
        if donor_img is None:
            QMessageBox.warning(self, "Donor decode error", f"Failed to decode donor face {donor_id}.")
            return
        self.donor_pid = donor_id
        photo = Image.open(p)
        self.current_albedo = facemaker.bake_face_texture(photo, donor_img, match_skin=self.cb_skin.isChecked())
        pm = _pil_to_pm(self.current_albedo).scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(pm)
        self.win.set_status(f"Baked face texture for player {self.current_pid} (donor {donor_id}). Click Install to apply.")

    def install_face(self) -> None:
        if not self.win.session or not self.face_index or self.current_pid is None or self.current_albedo is None:
            QMessageBox.information(self, "Faces", "Select a player and bake or load a face texture first.")
            return
        try:
            written = facemaker.install_face_livecpk(
                self.win.session,
                self.face_index,
                self.current_pid,
                self.current_albedo,
                donor_player_id=self.donor_pid,
            )
            self.win.set_status(f"Installed {len(written)} face file(s) for player {self.current_pid} into livecpk\\FLOTPE.")
            QMessageBox.information(
                self,
                "Face Installed",
                f"Installed {len(written)} file(s) in:\n{os.path.dirname(written[0])}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Face Install Error", str(exc))
