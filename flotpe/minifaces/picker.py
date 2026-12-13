"""Image picker: an embedded browser opens Google Images for each player; one click on the right photo takes it.

For every player of the team the dialog searches "<name> <team>" in Google Images. The user clicks the
photo that works: a small script in the page waits for Google's large preview, grabs its address (or, as a
fallback, the thumbnail itself), the program downloads it into the cache, assigns it to the player and goes
on to the next one. "Skip" leaves the player without image. The search text is editable at any time.
"""

import base64
import os
import urllib.parse

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from ..core import webfaces

# Runs in the page: on a click on a result, wait for the big preview and publish its URL through the title.
_JS = r"""
(function(){
  if (window.__flpick) return; window.__flpick = true;
  function big(){
    var best=null, area=0;
    document.querySelectorAll('img').forEach(function(i){
      var s=i.currentSrc||i.src||''; if(!/^https?:/.test(s)) return;
      if (/gstatic\.com|google\.com\/images|encrypted-tbn/.test(s)) return;
      var a=(i.naturalWidth||0)*(i.naturalHeight||0);
      if(a>area && i.naturalWidth>150){area=a;best=s;}
    });
    return best;
  }
  document.addEventListener('click', function(e){
    var t=e.target.closest('img'); if(!t) return;
    var thumb=t.currentSrc||t.src||'';
    setTimeout(function(){
      var u=big()||thumb;
      if(u) document.title='FLPICK:'+u+'#'+Date.now();
    }, 1100);
  }, true);
})();
"""


class PickerDialog(QDialog):
    def __init__(self, parent, team_name: str, rows: list[dict], cache_dir: str, only: dict | None = None):
        super().__init__(parent)
        from PySide6.QtWebEngineWidgets import QWebEngineView
        self.setWindowTitle("Pick photos - Google Images")
        self.resize(1100, 760)
        self.rows, self.cache, self.team = rows, cache_dir, team_name
        self.todo = [only] if only else ([r for r in rows if not r["path"]] or list(rows))
        self.i = -1
        self.taken = 0
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.lbl = QLabel()
        self.lbl.setStyleSheet("font-weight:bold")
        top.addWidget(self.lbl, 1)
        v.addLayout(top)
        srow = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setPlaceholderText("Type what to search (editable) and press Enter")
        self.q.returnPressed.connect(self.search)
        b_go = QPushButton("Search")
        b_go.clicked.connect(self.search)
        b_skip = QPushButton("Skip player")
        b_skip.clicked.connect(self.next_player)
        b_done = QPushButton("Finish")
        b_done.clicked.connect(self.accept)
        self.crop_each = QCheckBox("Crop each photo")
        self.crop_each.setChecked(True)
        self.crop_each.setToolTip("After you click a photo, drag the crop square over the face before moving on.")
        srow.addWidget(self.crop_each)
        for w in (self.q, b_go, b_skip, b_done):
            srow.addWidget(w, 1 if w is self.q else 0)
        v.addLayout(srow)
        self.msg = QLabel("Click the photo that works (the larger preview is taken automatically).")
        v.addWidget(self.msg)
        self.view = QWebEngineView()
        self.view.loadFinished.connect(lambda *_: self.view.page().runJavaScript(_JS))
        self.view.titleChanged.connect(self.on_title)
        v.addWidget(self.view, 1)
        self._last = ""
        self.next_player()

    def search(self) -> None:
        text = self.q.text().strip()
        if text:
            self.view.setUrl(QUrl("https://www.google.com/search?tbm=isch&q=" + urllib.parse.quote(text)))

    def next_player(self) -> None:
        self.i += 1
        if self.i >= len(self.todo):
            self.lbl.setText(f"Done: {self.taken} photo(s) taken.")
            self.accept()
            return
        r = self.todo[self.i]
        self.lbl.setText(f"Player {self.i + 1} of {len(self.todo)}: {r['name']}  (id {r['pid']})")
        self.q.setText(f"{r['name']} {self.team}")
        self.search()

    def on_title(self, title: str) -> None:
        if not title.startswith("FLPICK:") or title == self._last:
            return
        self._last = title
        url = title[len("FLPICK:"):].rsplit("#", 1)[0]
        r = self.todo[self.i]
        self.msg.setText("Downloading...")
        try:
            path = self._save(url, r["pid"])
        except Exception as exc:  # noqa: BLE001
            self.msg.setText(f"Could not take that one ({type(exc).__name__}); click another photo.")
            return
        r["path"], r["how"], r["crop"] = path, "web", None
        if self.crop_each.isChecked():
            from .cropper import CropDialog
            dlg = CropDialog(self, path, r["name"])
            if dlg.exec():
                r["crop"] = dlg.result_box()
        self.taken += 1
        QTimer.singleShot(150, self.next_player)

    def _save(self, url: str, pid: int) -> str:
        os.makedirs(self.cache, exist_ok=True)
        if url.startswith("data:"):
            head, b64 = url.split(",", 1)
            data = base64.b64decode(b64)
        else:
            data = webfaces._get(url, 30)
        from io import BytesIO

        from PIL import Image
        img = Image.open(BytesIO(data))
        img.verify()
        ext = ".png" if data[:4] == b"\x89PNG" else ".jpg"
        path = os.path.join(self.cache, f"{pid}_pick{ext}")
        with open(path, "wb") as fh:
            fh.write(data)
        return path
