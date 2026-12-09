"""FL: OTPE main window — Off The Pitch Editor for SP Football Life 2027 (and future PES 2021)."""

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, __version__
from .commentary.commentary_tab import CommentaryTab
from .core.session import (
    FLSession,
    detect_fl2027_dir,
    detect_fl2027_edit,
    detect_fl_key,
    load_settings,
    save_settings,
)
from .daily.daily_tab import DailyTab
from .faces.faces_tab import FacesTab
from .kits.kits_tab import KitsTab
from .stealer.stealer_tab import StealerTab


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__} — SP Football Life 2027")
        icon_p = os.path.join(os.path.dirname(__file__), "icon.png")
        if os.path.isfile(icon_p):
            self.setWindowIcon(QIcon(icon_p))

        self.settings = load_settings()
        self.session: FLSession | None = None

        top = QGridLayout()
        self.game_field = QLineEdit(readOnly=True, placeholderText="SP Football Life 2027 folder (e.g. D:\\SP Football Life 2027)")
        self.edit_field = QLineEdit(readOnly=True, placeholderText="Optional EDIT00000000 (Documents\\SPGAME\\Football Life\\2027\\save)")
        b_game = QPushButton("Browse FL...")
        b_edit = QPushButton("Open EDIT...")
        b_reload = QPushButton("Load / Reload")
        b_save = QPushButton("Save All")
        b_game.clicked.connect(self.choose_game_dir)
        b_edit.clicked.connect(self.choose_edit_file)
        b_reload.clicked.connect(self.reload_session)
        b_save.clicked.connect(self.save_session)

        top.addWidget(QLabel("Football Life 2027 folder"), 0, 0)
        top.addWidget(self.game_field, 0, 1)
        top.addWidget(b_game, 0, 2)
        top.addWidget(b_reload, 0, 3)
        top.addWidget(QLabel("Option File (EDIT00000000)"), 1, 0)
        top.addWidget(self.edit_field, 1, 1)
        top.addWidget(b_edit, 1, 2)
        top.addWidget(b_save, 1, 3)

        self.status = QLabel("Select your SP Football Life 2027 folder to begin.")
        self.status.setWordWrap(True)

        self.stealer_tab = StealerTab(self)
        self.kits_tab = KitsTab(self)
        self.faces_tab = FacesTab(self)
        self.daily_tab = DailyTab(self)
        self.commentary_tab = CommentaryTab(self)

        tabs = QTabWidget()
        tabs.addTab(self.stealer_tab, "Stealer")
        tabs.addTab(self.kits_tab, "Kits")
        tabs.addTab(self.faces_tab, "Faces")
        tabs.addTab(self.daily_tab, "Daily Updater")
        tabs.addTab(self.commentary_tab, "Commentary")

        root = QWidget()
        v = QVBoxLayout(root)
        v.addLayout(top)
        v.addWidget(tabs, 1)
        v.addWidget(self.status)
        self.setCentralWidget(root)
        self.resize(1320, 800)

        gdir = self.settings.get("game_dir") or detect_fl2027_dir()
        epath = self.settings.get("edit_path") or detect_fl2027_edit()
        if gdir:
            self.game_field.setText(gdir)
        if epath:
            self.edit_field.setText(epath)
        if gdir and os.path.isdir(gdir):
            self.reload_session()

    def set_status(self, msg: str) -> None:
        self.status.setText(msg)
        QApplication.processEvents()

    def choose_game_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select SP Football Life 2027 Folder", self.game_field.text())
        if d:
            self.game_field.setText(d)
            self.settings["game_dir"] = d
            save_settings(self.settings)
            self.reload_session()

    def choose_edit_file(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Select EDIT00000000", self.edit_field.text(), "EDIT00000000 (*)")
        if f:
            self.edit_field.setText(f)
            self.settings["edit_path"] = f
            save_settings(self.settings)
            self.reload_session()

    def reload_session(self) -> None:
        gdir = self.game_field.text().strip()
        epath = self.edit_field.text().strip()
        if not gdir or not os.path.isdir(gdir):
            return
        kpath = detect_fl_key(gdir, epath)
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            self.set_status(f"Loading SP Football Life 2027 from {gdir}...")
            self.session = FLSession(gdir, edit_path=epath, key_path=kpath)
            for tab in (self.stealer_tab, self.kits_tab, self.faces_tab, self.daily_tab, self.commentary_tab):
                tab.on_session_loaded()
            ef_txt = "EDIT00000000 loaded" if self.session.edit_file else "pesdb only (no EDIT00000000)"
            self.set_status(
                f"Loaded FL 2027: {len(self.session.db.teams)} teams, {len(self.session.db.players)} players ({ef_txt})."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Load Error", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def save_session(self) -> None:
        if not self.session:
            return
        if not self.session.is_dirty:
            self.set_status("No unsaved database changes.")
            return
        try:
            saved = self.session.save()
            self.set_status(f"Saved {len(saved)} file(s) to livecpk\\FLOTPE / EDIT00000000.")
        except Exception as exc:
            QMessageBox.critical(self, "Save Error", str(exc))


def main() -> None:
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())
