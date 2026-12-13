"""Team minifaces: pick a team, point at a folder of images, install all of its players' minifaces at once."""

import os

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core import miniface
from ..searchable import make_searchable
from .miniface_tab import _pix

COLS = ["Install", "Role", "Id", "#", "Player", "Image", "Match"]
ROLE_BG = {"XI": "#1f4d2b", "Bench": "#4d4a1f", "Reserve": None}


class TeamMinifaceTab(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.rows: list[dict] = []  # {pid, names, path, how}
        self.folder = ""
        v = QVBoxLayout(self)
        info = QLabel(
            "Make the minifaces of a whole team at once. 1) Pick the team. 2) Choose a folder with the player images "
            "(files named <player id>.png, or by player name; sub-folders are searched). 3) Check the list, fix any row "
            "with a double-click (choose another image) and press Install. Backgrounds are removed like in the Minifaces "
            "tab. Everything goes in one batch that 'Undo last batch' reverts (old files are restored)."
        )
        info.setWordWrap(True)
        v.addWidget(info)
        top = QHBoxLayout()
        top.addWidget(QLabel("Team:"))
        self.team = make_searchable(QComboBox())
        self.team.setMinimumWidth(280)
        self.team.currentIndexChanged.connect(self.load_team)
        top.addWidget(self.team)
        b_web = QPushButton("Find missing online")
        b_web.setToolTip("Search Sofifa, then Wikipedia, for a photo of every player without an image and download it.")
        b_web.clicked.connect(self.find_online)
        top.addWidget(b_web)
        b_pick = QPushButton("Pick photos (Google Images)")
        b_pick.setToolTip("Opens a browser on Google Images for each player: click the right photo and it moves to the next one.")
        b_pick.clicked.connect(self.pick_photos)
        top.addWidget(b_pick)
        b_one_pick = QPushButton("Google: selected player")
        b_one_pick.setToolTip("Search Google Images for just the selected row (to redo one that came out wrong).")
        b_one_pick.clicked.connect(lambda: self.pick_photos(True))
        top.addWidget(b_one_pick)
        b_crop = QPushButton("Crop selected...")
        b_crop.setToolTip("Draw the crop square over the face of the selected player; the AI then removes the background.")
        b_crop.clicked.connect(self.crop_selected)
        top.addWidget(b_crop)
        b_prompt = QPushButton("Copy AI prompt")
        b_prompt.setToolTip("Copies a prompt for a chatbot with web search. Its answer is a list '<id> | <image URL>'; "
                            "copy it and press 'Paste AI answer'. No Python, no zip.")
        b_prompt.clicked.connect(self.copy_prompt)
        top.addWidget(b_prompt)
        b_paste = QPushButton("Paste AI answer")
        b_paste.setToolTip("Paste the AI's list '<id> | <image URL>': the program downloads every image itself.")
        b_paste.clicked.connect(self.paste_answer)
        top.addWidget(b_paste)
        b_folder = QPushButton("Choose folder / zip...")
        b_folder.clicked.connect(self.choose_folder)
        top.addWidget(b_folder)
        self.folder_lbl = QLabel("(no folder)")
        top.addWidget(self.folder_lbl, 1)
        v.addLayout(top)
        srow = QHBoxLayout()
        srow.addWidget(QLabel("Search online for:"))
        self.q = QLineEdit()
        self.q.setPlaceholderText("Type a name (fills with the selected player's name; edit it and press Enter)")
        self.q.returnPressed.connect(self.search_one)
        srow.addWidget(self.q, 1)
        b_one = QPushButton("Search for selected row")
        b_one.clicked.connect(self.search_one)
        srow.addWidget(b_one)
        v.addLayout(srow)
        opts = QHBoxLayout()
        self.cut = QCheckBox("Remove background")
        self.cut.setChecked(True)
        opts.addWidget(self.cut)
        opts.addWidget(QLabel("Tolerance:"))
        self.tol = QSlider(Qt.Horizontal)
        self.tol.setRange(5, 120)
        self.tol.setValue(40)
        self.tol.setMaximumWidth(200)
        self.tol.valueChanged.connect(lambda *_: self.preview())
        opts.addWidget(self.tol)
        opts.addStretch(1)
        v.addLayout(opts)

        mid = QHBoxLayout()
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(4, 200)
        self.table.setColumnWidth(5, 260)
        self.table.currentCellChanged.connect(lambda *_: self.preview())
        self.table.cellDoubleClicked.connect(self.pick_image)
        mid.addWidget(self.table, 3)
        self.pv = QLabel()
        self.pv.setFixedSize(256, 256)
        self.pv.setAlignment(Qt.AlignCenter)
        self.pv.setStyleSheet("border:1px solid #666")
        mid.addWidget(self.pv, 0, Qt.AlignTop)
        v.addLayout(mid, 1)

        btns = QHBoxLayout()
        b_inst = QPushButton("Install team minifaces")
        b_inst.clicked.connect(self.install)
        b_undo = QPushButton("Undo last batch")
        b_undo.clicked.connect(self.undo)
        btns.addWidget(b_inst)
        btns.addWidget(b_undo)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        btns.addWidget(self.bar, 1)
        v.addLayout(btns)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(120)
        v.addWidget(self.log)

    # --- session
    def on_session_loaded(self) -> None:
        s = self.main.session
        self.team.blockSignals(True)
        self.team.clear()
        if s:
            for tid in sorted(s.db.teams, key=lambda t: s.db.teams[t].name.lower()):
                if s.db.team_squads.get(tid):
                    self.team.addItem(f"{s.db.teams[tid].name}  [{tid}]", tid)
        self.team.blockSignals(False)
        self.load_team()

    def _livecpk(self) -> str | None:
        s = self.main.session
        if not s:
            QMessageBox.information(self, "Team minifaces", "Load the game folder first.")
            return None
        return s.output_livecpk_dir

    def load_team(self, *_a) -> None:
        s = self.main.session
        self.rows = []
        tid = self.team.currentData()
        if s and tid is not None:
            for idx, a in enumerate(sorted(s.db.team_squads.get(tid, []), key=lambda a: a.order)):
                p = s.db.players.get(a.player_id)
                if not p:
                    continue
                self.rows.append({"role": "XI" if idx < 11 else "Bench" if idx < 22 else "Reserve", "pid": a.player_id, "num": a.shirt_num, "names": [p.name, p.shirt_name, *p.names],
                                  "name": p.name, "path": "", "how": "", "crop": None})
        self.match()

    def crop_selected(self) -> None:
        row = self.table.currentRow()
        if not (0 <= row < len(self.rows)) or not self.rows[row]["path"]:
            self.main.set_status("Select a player that has an image first.")
            return
        from .cropper import CropDialog
        r = self.rows[row]
        dlg = CropDialog(self, r["path"], r["name"], r.get("crop"))
        if dlg.exec():
            r["crop"] = dlg.result_box()
            self.preview()

    def pick_photos(self, one: bool = False) -> None:
        lc = self._livecpk()
        if not lc or not self.rows:
            return
        row = self.table.currentRow()
        if one and not (0 <= row < len(self.rows)):
            self.main.set_status("Select a player row first.")
            return
        try:
            from .picker import PickerDialog
            dlg = PickerDialog(self, self.team.currentText().split("  [")[0], self.rows, os.path.join(lc, "_miniface_web"),
                                only=self.rows[row] if one else None)
        except ImportError as exc:
            QMessageBox.warning(self, "Browser", f"The embedded browser is not available: {exc}")
            return
        dlg.exec()
        self.fill()
        if one:
            self.table.selectRow(row)
        self.log.setPlainText(f"Picked {dlg.taken} photo(s). Check each row before installing.")

    def copy_prompt(self) -> None:
        from PySide6.QtWidgets import QApplication
        if not self.rows:
            self.main.set_status("Load the game and pick a team first.")
            return
        s = self.main.session
        plist = []
        for r in self.rows:
            p = s.db.players.get(r["pid"])
            plist.append((r["pid"], r["name"], r["num"], (p.pos_str if p else "") + " " + r["role"]))
        text = miniface.build_ai_prompt(self.team.currentText().split("  [")[0], plist)
        QApplication.clipboard().setText(text)
        self.log.setPlainText("Prompt copied. Paste it into a chatbot WITH web search, copy its answer (lines '<id> | <url>') "
                              "and press 'Paste AI answer'.")
        self.main.set_status("AI prompt copied to the clipboard.")

    def paste_answer(self) -> None:
        """Take the chatbot's `<id> | <url>` list from the clipboard and download the images."""
        from PySide6.QtWidgets import QApplication

        from ..core import webfaces
        lc = self._livecpk()
        if not lc or not self.rows:
            return
        urls = miniface.parse_url_list(QApplication.clipboard().text())
        by_id = {r["pid"]: r for r in self.rows}
        todo = [(pid, u) for pid, u in urls.items() if pid in by_id]
        if not todo:
            QMessageBox.information(self, "Paste AI answer", "Copy the AI's answer first (lines like '63462 | https://...png'), then press this button.")
            return
        cache = os.path.join(lc, "_miniface_web")
        os.makedirs(cache, exist_ok=True)
        self.bar.setVisible(True)
        self.bar.setRange(0, len(todo))
        ok, bad = 0, []
        for i, (pid, u) in enumerate(todo):
            self.main.set_status(f"Downloading {i + 1}/{len(todo)}: {by_id[pid]['name']}...")
            try:
                data = webfaces._get(u, 30)
                Image.open(__import__("io").BytesIO(data)).verify()  # really an image?
                path = os.path.join(cache, f"{pid}_ai{os.path.splitext(u.split('?')[0])[1].lower() or '.png'}")
                with open(path, "wb") as fh:
                    fh.write(data)
                by_id[pid]["path"], by_id[pid]["how"] = path, "web"
                ok += 1
            except Exception as exc:  # noqa: BLE001
                bad.append(f"{by_id[pid]['name']} ({pid}): {type(exc).__name__}")
            self.bar.setValue(i + 1)
            QApplication.processEvents()
        self.bar.setVisible(False)
        self.fill()
        self.log.setPlainText(f"Downloaded {ok} of {len(todo)} images from the AI's list. Check each row before installing.\n"
                              + "\n".join("FAILED " + b for b in bad))

    def choose_folder(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Player images")
        box.setText("Load images from a folder or from a .zip file?")
        b_dir = box.addButton("Folder", QMessageBox.AcceptRole)
        b_zip = box.addButton("Zip file", QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        clicked = box.clickedButton()
        d = ""
        if clicked is b_zip:
            z, _ = QFileDialog.getOpenFileName(self, "Zip with the player images", self.folder, "Zip (*.zip)")
            if z:
                lc = self._livecpk()
                if not lc:
                    return
                try:
                    d = miniface.extract_zip(z, os.path.join(lc, "_miniface_zip", os.path.splitext(os.path.basename(z))[0]))
                except Exception as exc:  # noqa: BLE001
                    QMessageBox.warning(self, "Zip", str(exc))
                    return
        elif clicked is b_dir:
            d = QFileDialog.getExistingDirectory(self, "Folder with the team's player images", self.folder)
        if d:
            self.folder = d
            self.folder_lbl.setText(d)
            self.match()

    def match(self) -> None:
        if self.folder:
            files = miniface.scan_folder(self.folder)
            res = miniface.match_team_images([(r["pid"], r["names"]) for r in self.rows], files)
            for r in self.rows:
                r["path"], r["how"] = res.get(r["pid"], ("", ""))
                r["crop"] = None
        else:
            for r in self.rows:
                r["path"], r["how"] = "", ""
        self.fill()

    def fill(self) -> None:
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Checked if r["path"] else Qt.Unchecked)
            vals = [None, r["role"], str(r["pid"]), str(r["num"]), r["name"], os.path.basename(r["path"]) or "-",
                    {"id": "by id", "name": "by name", "manual": "manual", "web": "online"}.get(r["how"], "no image")]
            self.table.setItem(i, 0, chk)
            for c in range(1, len(COLS)):
                self.table.setItem(i, c, QTableWidgetItem(vals[c]))
            bg = ROLE_BG.get(r["role"])
            if bg:
                from PySide6.QtGui import QBrush, QColor
                for c in range(len(COLS)):
                    self.table.item(i, c).setBackground(QBrush(QColor(bg)))
        n = sum(1 for r in self.rows if r["path"])
        self.main.set_status(f"{n} of {len(self.rows)} players have an image.")
        self.preview()

    def find_online(self) -> None:
        lc = self._livecpk()
        if not lc or not self.rows:
            return
        from PySide6.QtWidgets import QApplication

        from ..core import webfaces
        todo = [r for r in self.rows if not r["path"]]
        if not todo:
            self.log.setPlainText("Every player already has an image.")
            return
        cache = os.path.join(lc, "_miniface_web")
        self.bar.setVisible(True)
        self.bar.setRange(0, len(todo))
        found, notes = 0, []
        for i, r in enumerate(todo):
            self.main.set_status(f"Searching online {i + 1}/{len(todo)}: {r['name']}...")
            path, msg = webfaces.download(r["name"], r["pid"], cache)
            if path:
                r["path"], r["how"] = path, "web"
                found += 1
            else:
                notes.append(f"{r['name']}: {msg}")
            self.bar.setValue(i + 1)
            QApplication.processEvents()
        self.bar.setVisible(False)
        self.fill()
        self.log.setPlainText(
            f"Found {found} of {len(todo)} photos online (Sofifa / Wikipedia). Check each row in the preview "
            "before installing: untick the ones that look wrong.\n" + "\n".join(notes))

    def pick_image(self, row: int, _col: int) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Image for " + self.rows[row]["name"], self.folder,
                                           "Images (*.png *.jpg *.jpeg *.webp)")
        if f:
            self.rows[row]["path"], self.rows[row]["how"], self.rows[row]["crop"] = f, "manual", None
            self.fill()
            self.table.selectRow(row)

    def search_one(self) -> None:
        """Search online with the TYPED name and put the result on the selected row."""
        row = self.table.currentRow()
        lc = self._livecpk()
        text = self.q.text().strip()
        if not lc or row < 0 or row >= len(self.rows) or not text:
            self.main.set_status("Select a player row and type a name to search.")
            return
        from ..core import webfaces
        r = self.rows[row]
        self.main.set_status(f"Searching online: {text}...")
        # cache key includes the typed text so a corrected name never reuses an old wrong photo
        path, msg = webfaces.download(text, f"{r['pid']}_{abs(hash(text)) % 10**6}", os.path.join(lc, "_miniface_web"))
        if path:
            r["path"], r["how"] = path, "web"
            self.fill()
            self.table.selectRow(row)
        self.main.set_status(f"{text}: {msg}")

    def preview(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self.rows):
            self.q.setText(self.rows[row]["name"])
        row = self.table.currentRow()
        if row < 0 or row >= len(self.rows) or not self.rows[row]["path"]:
            self.pv.clear()
            return
        try:
            self.pv.setPixmap(_pix(miniface.process_png(self.rows[row]["path"], self.tol.value(), self.cut.isChecked(),
                                                          self.rows[row].get("crop"))))
        except Exception as exc:  # noqa: BLE001
            self.pv.setText(str(exc))

    # --- actions
    def install(self) -> None:
        lc = self._livecpk()
        if not lc:
            return
        jobs = [(r["pid"], r["path"], r.get("crop")) for i, r in enumerate(self.rows)
                if r["path"] and self.table.item(i, 0).checkState() == Qt.Checked]
        if not jobs:
            QMessageBox.information(self, "Team minifaces", "No players with an image are ticked.")
            return
        self.bar.setVisible(True)
        self.bar.setRange(0, len(jobs))

        def prog(i, n):
            self.bar.setValue(i)
            self.main.set_status(f"Minifaces {i}/{n}...")

        done, failed, _b = miniface.install_batch(lc, jobs, self.tol.value(), self.cut.isChecked(), prog)
        self.bar.setVisible(False)
        names = {r["pid"]: r["name"] for r in self.rows}
        missing = [r["name"] for r in self.rows if not r["path"]]
        lines = [f"Installed {len(done)} of {len(jobs)} minifaces."]
        lines += [f"FAILED {names.get(p, p)} ({p}): {e}" for p, _f, e in failed]
        if missing:
            lines.append("No image for: " + ", ".join(missing))
        lines.append("Restart the game to see them. 'Undo last batch' reverts this run.")
        self.log.setPlainText("\n".join(lines))
        self.main.set_status(lines[0])

    def undo(self) -> None:
        lc = self._livecpk()
        if not lc:
            return
        n, batch = miniface.undo_batch(lc)
        msg = f"Undone {n} minifaces (batch {batch or 'single'})." if n else "Nothing to undo."
        self.log.setPlainText(msg)
        self.main.set_status(msg)
