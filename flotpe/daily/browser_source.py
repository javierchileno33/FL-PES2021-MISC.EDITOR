"""Daily Updater source that goes through an embedded real browser (Chromium), to get past bot filters.

The dialog opens a normal browser window with buttons for several sites. The user finds the club (search text is
editable), opens its team page and presses *Use this page*. From then on every page the importer needs (squad,
stats, match lineups) is loaded by that same browser, so sites that block scripts (Transfermarkt's WAF, FotMob)
answer as they would to a person; if a site shows a check, solve it in the window and the load continues.
Imports exist for FotMob and Transfermarkt team pages; the other buttons are for looking things up.
"""

import time
import urllib.parse

from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

from . import daily_sources as ds

SITES = [
    ("FotMob", "https://www.fotmob.com/search?q={q}"),
    ("Transfermarkt", "https://www.transfermarkt.com/schnellsuche/ergebnis/schnellsuche?query={q}"),
    ("Sofascore", "https://www.sofascore.com/search?q={q}"),
    ("BeSoccer", "https://www.google.com/search?q={q}+site%3Abesoccer.com"),
    ("Google", "https://www.google.com/search?q={q}+squad+lineup"),
]
_CHALLENGE = ("awswaf", "just a moment", "captcha", "are you a robot", "access denied")


def link_to_url(link: str) -> str:
    """Saved link / id -> page to open (FotMob team or Transfermarkt club), or ''."""
    link = (link or "").strip()
    tm = ds.parse_tm_url(link)
    if tm:
        return "https://www.transfermarkt.com/%s/startseite/verein/%d" % tm
    fid = ds.parse_fotmob_id(link)
    if fid:
        return "https://www.fotmob.com/teams/%d/overview/team" % fid
    return ""


class BrowserSourceDialog(QDialog):
    def __init__(self, parent, club_name: str, lineup_mode: str, auto_link: str = ""):
        super().__init__(parent)
        from PySide6.QtWebEngineWidgets import QWebEngineView
        self.setWindowTitle(f"Browser source - {club_name}")
        self.resize(1150, 780)
        self.mode = lineup_mode
        self.squad = None
        self.used_url = ""
        self._busy = False
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.q = QLineEdit(club_name)
        self.q.setPlaceholderText("Type the club to search (editable) and press Enter")
        self.q.returnPressed.connect(lambda: self.open_site(0))
        row.addWidget(QLabel("Search:"))
        row.addWidget(self.q, 1)
        for i, (name, _) in enumerate(SITES):
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, i=i: self.open_site(i))
            row.addWidget(b)
        v.addLayout(row)
        row2 = QHBoxLayout()
        self.msg = QLabel("Search the club on FotMob or Transfermarkt, open its TEAM page, then press Use this page.")
        row2.addWidget(self.msg, 1)
        self.b_use = QPushButton("Use this page")
        self.b_use.setStyleSheet("QPushButton{background:#2e7d32;color:white;font-weight:bold;padding:6px 14px}")
        self.b_use.clicked.connect(self.use_page)
        b_cancel = QPushButton("Cancel")
        b_cancel.clicked.connect(self.reject)
        row2.addWidget(self.b_use)
        row2.addWidget(b_cancel)
        v.addLayout(row2)
        self.view = QWebEngineView()
        v.addWidget(self.view, 1)
        url = link_to_url(auto_link)
        if url:
            self.view.setUrl(QUrl(url))
            QTimer.singleShot(300, self.use_page)
        else:
            self.open_site(0)

    def open_site(self, i: int) -> None:
        text = self.q.text().strip() or "football"
        self.view.setUrl(QUrl(SITES[i][1].format(q=urllib.parse.quote(text))))

    # --- page loading used by the importers (blocking, with the UI alive) ---
    def get_html(self, url: str, wait: float = 120.0) -> str:
        loop = QEventLoop()
        self.view.loadFinished.connect(loop.quit)
        QTimer.singleShot(40000, loop.quit)
        self.view.load(QUrl(url))
        loop.exec()
        try:
            self.view.loadFinished.disconnect(loop.quit)
        except (TypeError, RuntimeError):
            pass
        end = time.time() + wait
        html = ""
        while time.time() < end:
            html = self._outer_html()
            low = html[:6000].lower()
            if len(html) > 3000 and not any(c in low for c in _CHALLENGE):
                return html
            self.msg.setText("Waiting for the page (solve the check in the window if one appears)...")
            self._sleep(2000)
        raise RuntimeError("The page never loaded: " + url)

    def _outer_html(self) -> str:
        out = {"v": None}
        loop = QEventLoop()

        def done(res):
            out["v"] = res
            loop.quit()

        self.view.page().runJavaScript("document.documentElement.outerHTML", done)
        QTimer.singleShot(8000, loop.quit)
        loop.exec()
        return out["v"] or ""

    @staticmethod
    def _sleep(ms: int) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def use_page(self) -> None:
        if self._busy:
            return
        url = self.view.url().toString()
        tm = ds.parse_tm_url(url)
        fid = None if tm else ds.parse_fotmob_id(url) if "fotmob." in url else None
        if not tm and not fid:
            QMessageBox.information(
                self, "Browser source",
                "Open a FotMob team page (fotmob.com/teams/...) or a Transfermarkt club page first.",
            )
            return
        self._busy = True
        self.b_use.setEnabled(False)
        ds.HTTP_HOOK = lambda u: self.get_html(u)
        try:
            self.msg.setText("Reading the squad and lineups through the browser...")
            QApplication.processEvents()
            if tm:
                self.squad = ds.fetch_transfermarkt_team(tm[0], tm[1], use_cache=True, lineup_mode=self.mode)
                self.used_url = "tm:%s:%d" % tm
            else:
                self.squad = ds.fetch_fotmob_team(fid, use_cache=True, lineup_mode=self.mode)
                self.used_url = "https://www.fotmob.com/teams/%d/overview/team" % fid
        except Exception as exc:  # noqa: BLE001
            self.squad = None
            QMessageBox.warning(self, "Browser source", f"Could not read that page: {exc}")
            self.b_use.setEnabled(True)
            self._busy = False
            return
        finally:
            ds.HTTP_HOOK = None
        self._busy = False
        self.accept()
