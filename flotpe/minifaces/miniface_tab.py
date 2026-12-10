"""Minifaces tab: load PNGs, cut the background, preview, install as 128x128 DXT5 minifaces (with undo)."""

import os
import re

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..core import miniface


def _pix(img: Image.Image, size: int = 256, bg=(255, 0, 255, 255)) -> QPixmap:
    base = Image.new("RGBA", img.size, bg)
    base.alpha_composite(img.convert("RGBA"))
    base = base.resize((size, size), Image.NEAREST if img.size[0] < size else Image.LANCZOS)
    data = base.tobytes("raw", "RGBA")
    return QPixmap.fromImage(QImage(data, size, size, QImage.Format_RGBA8888).copy())


class MinifaceTab(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.files: dict[str, str] = {}  # path -> player id text
        v = QVBoxLayout(self)
        info = QLabel(
            "Load PNG photos/renders of players. The background is removed (kept if the PNG is already transparent), "
            "the face is centred and saved as a 128x128 DXT5 miniface in SiderAddons\\livecpk\\FLOTPE\\common\\render\\symbol\\player\\<id>.dds. "
            "Name each file with the player id (e.g. 63462.png) or type the id on the right. Installs can be undone."
        )
        info.setWordWrap(True)
        v.addWidget(info)

        row = QHBoxLayout()
        left = QVBoxLayout()
        b_add = QPushButton("Add PNGs...")
        b_add.clicked.connect(self.add_files)
        b_rm = QPushButton("Remove selected")
        b_rm.clicked.connect(self.remove_selected)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(lambda *_: self.refresh())
        left.addWidget(b_add)
        left.addWidget(self.list, 1)
        left.addWidget(b_rm)
        row.addLayout(left, 1)

        right = QVBoxLayout()
        idrow = QHBoxLayout()
        idrow.addWidget(QLabel("Player id:"))
        self.id_edit = QLineEdit()
        self.id_edit.setMaximumWidth(120)
        self.id_edit.editingFinished.connect(self.set_id)
        self.name_lbl = QLabel("")
        idrow.addWidget(self.id_edit)
        idrow.addWidget(self.name_lbl, 1)
        right.addLayout(idrow)
        self.cut = QCheckBox("Remove background")
        self.cut.setChecked(True)
        self.cut.stateChanged.connect(lambda *_: self.refresh())
        right.addWidget(self.cut)
        trow = QHBoxLayout()
        trow.addWidget(QLabel("Tolerance:"))
        self.tol = QSlider(Qt.Horizontal)
        self.tol.setRange(5, 120)
        self.tol.setValue(40)
        self.tol.valueChanged.connect(lambda *_: self.refresh())
        trow.addWidget(self.tol, 1)
        right.addLayout(trow)
        prow = QHBoxLayout()
        self.before = QLabel()
        self.after = QLabel()
        for lab in (self.before, self.after):
            lab.setFixedSize(256, 256)
            lab.setAlignment(Qt.AlignCenter)
            lab.setStyleSheet("border:1px solid #666")
            prow.addWidget(lab)
        right.addLayout(prow)
        right.addWidget(QLabel("Left: original. Right: result (magenta = transparent)."))
        btns = QHBoxLayout()
        b_inst = QPushButton("Install selected")
        b_inst.clicked.connect(lambda: self.install(False))
        b_all = QPushButton("Install all")
        b_all.clicked.connect(lambda: self.install(True))
        b_undo = QPushButton("Undo last install")
        b_undo.clicked.connect(self.undo)
        for b in (b_inst, b_all, b_undo):
            btns.addWidget(b)
        right.addLayout(btns)
        right.addStretch(1)
        row.addLayout(right, 2)
        v.addLayout(row, 1)

    # --- helpers
    def on_session_loaded(self) -> None:
        pass

    def _livecpk(self) -> str | None:
        s = self.main.session
        if not s:
            QMessageBox.information(self, "Minifaces", "Load the game folder first.")
            return None
        return s.output_livecpk_dir

    def add_files(self) -> None:
        fs, _ = QFileDialog.getOpenFileNames(self, "PNG minifaces", "", "Images (*.png *.jpg *.jpeg *.webp)")
        for f in fs:
            if f in self.files:
                continue
            m = re.match(r"^(\d{1,7})", os.path.splitext(os.path.basename(f))[0])
            self.files[f] = m.group(1) if m else ""
            it = QListWidgetItem()
            it.setData(Qt.UserRole, f)
            self.list.addItem(it)
            self._label(it)
        if self.list.count() and not self.list.currentItem():
            self.list.setCurrentRow(0)

    def _label(self, it: QListWidgetItem) -> None:
        f = it.data(Qt.UserRole)
        it.setText(f"[{self.files[f] or '?'}] {os.path.basename(f)}")

    def remove_selected(self) -> None:
        it = self.list.currentItem()
        if it:
            self.files.pop(it.data(Qt.UserRole), None)
            self.list.takeItem(self.list.row(it))

    def set_id(self) -> None:
        it = self.list.currentItem()
        if it:
            self.files[it.data(Qt.UserRole)] = re.sub(r"\D", "", self.id_edit.text())
            self._label(it)
            self.refresh()

    def _player_name(self, pid: str) -> str:
        s = self.main.session
        try:
            p = s.db.players.get(int(pid)) if s and pid else None
            return " ".join(p.names[:1]) if p else ""
        except Exception:
            return ""

    def _result(self, path: str) -> Image.Image:
        return miniface.process_png(path, self.tol.value(), self.cut.isChecked())

    def refresh(self) -> None:
        it = self.list.currentItem()
        if not it:
            self.before.clear()
            self.after.clear()
            return
        f = it.data(Qt.UserRole)
        pid = self.files.get(f, "")
        self.id_edit.setText(pid)
        self.name_lbl.setText(self._player_name(pid))
        try:
            self.before.setPixmap(_pix(Image.open(f).convert("RGBA").resize((256, 256)), bg=(60, 60, 60, 255)))
            self.after.setPixmap(_pix(self._result(f)))
        except Exception as exc:
            self.after.setText(str(exc))

    def install(self, everything: bool) -> None:
        lc = self._livecpk()
        if not lc:
            return
        items = [self.list.item(i) for i in range(self.list.count())] if everything else [self.list.currentItem()]
        done, skipped = [], []
        for it in items:
            if not it:
                continue
            f = it.data(Qt.UserRole)
            pid = self.files.get(f, "")
            if not pid:
                skipped.append(os.path.basename(f))
                continue
            miniface.install(lc, int(pid), miniface.make_dds(self._result(f)))
            done.append(pid)
        msg = f"Installed {len(done)} miniface(s)." + (f" No player id for: {', '.join(skipped)}." if skipped else "")
        self.main.set_status(msg + " Restart the game to see them.")

    def undo(self) -> None:
        lc = self._livecpk()
        if not lc:
            return
        r = miniface.undo_last(lc)
        self.main.set_status(f"Undone: {r}" if r else "Nothing to undo.")
