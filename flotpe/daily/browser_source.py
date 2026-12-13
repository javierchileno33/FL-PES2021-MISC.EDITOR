"""Daily Updater source that goes through an embedded real browser (Chromium), to get past bot filters.

The dialog opens a normal browser window with buttons for several sites. The user finds the club (search text is
editable), opens its team page and presses *Use this page*. From then on every page the importer needs (squad,
stats, match lineups) is loaded by that same browser, so sites that block scripts (Transfermarkt's WAF, FotMob)
answer as they would to a person; if a site shows a check, solve it in the window and the load continues.
Imports exist for Sofascore (main), Transfermarkt (backup) and FotMob team pages; the other buttons are for looking things up.
"""

import time
import urllib.parse

from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

import json

from . import daily_sources as ds
from . import sofascore as sf

SITES = [
    ("Sofascore", "https://www.sofascore.com/search?q={q}"),
    ("Transfermarkt", "https://www.transfermarkt.com/schnellsuche/ergebnis/schnellsuche?query={q}"),
    ("FotMob", "https://www.fotmob.com/search?q={q}"),
    ("BeSoccer", "https://www.google.com/search?q={q}+site%3Abesoccer.com"),
    ("Google", "https://www.google.com/search?q={q}+squad+lineup"),
]
_CHALLENGE = ("awswaf", "just a moment", "captcha", "are you a robot", "access denied")


def link_to_url(link: str) -> str:
    """Saved link / id -> page to open (FotMob team or Transfermarkt club), or ''."""
    link = (link or "").strip()
    sid = sf.parse_sofa_url(link)
    if sid:
        return "https://www.sofascore.com/team/football/team/%d" % sid
    tm = ds.parse_tm_url(link)
    if tm:
        return "https://www.transfermarkt.com/%s/startseite/verein/%d" % tm
    fid = ds.parse_fotmob_id(link)
    if fid:
        return "https://www.fotmob.com/teams/%d/overview/team" % fid
    return ""


class BrowserSourceDialog(QDialog):
    def __init__(self, parent, club_name: str, lineup_mode: str, auto_link: str = "",
                 sofa_id: int = 0, tm_link: str = "", auto_search: bool = False, first_site: int = 0):
        super().__init__(parent)
        from PySide6.QtWebEngineWidgets import QWebEngineView
        self.setWindowTitle(f"Browser source - {club_name}")
        self.resize(1150, 780)
        self.mode = lineup_mode
        self.club = club_name
        self.sofa_id, self.tm_link = int(sofa_id or 0), tm_link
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
        if auto_search:
            self.view.setUrl(QUrl("https://www.sofascore.com/"))
            QTimer.singleShot(600, self.run_auto)
        elif url:
            self.view.setUrl(QUrl(url))
            QTimer.singleShot(300, self.use_page)
        else:
            self.open_site(first_site)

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

    # --- Sofascore API through the page (its API answers the browser, not scripts) ---
    def get_json(self, url: str) -> str:
        """Sofascore API call made by the page. If the in-page request is refused, open the API address itself in the
        window (the browser shows the JSON) and read it from there; a check shown there can be solved by the user."""
        try:
            return self._fetch_in_page(url)
        except Exception:  # noqa: BLE001
            return self._read_json_page(url)

    def _fetch_in_page(self, url: str) -> str:
        host = self.view.url().host()
        if not host.endswith("sofascore.com"):
            loop = QEventLoop()
            self.view.loadFinished.connect(loop.quit)
            QTimer.singleShot(30000, loop.quit)
            self.view.load(QUrl("https://www.sofascore.com/"))
            loop.exec()
            try:
                self.view.loadFinished.disconnect(loop.quit)
            except (TypeError, RuntimeError):
                pass
            self._sleep(1500)
        js = (
            "window.__sfr=null;fetch(%s,{credentials:'include'}).then(function(r){return r.status==200?r.text():'ERR:'+r.status})"
            ".then(function(t){window.__sfr=t}).catch(function(e){window.__sfr='ERR:'+e});" % json.dumps(url)
        )
        self.view.page().runJavaScript(js)
        end = time.time() + 40
        while time.time() < end:
            self._sleep(300)
            v = self._eval("window.__sfr")
            if v:
                if str(v).startswith("ERR:"):
                    raise RuntimeError("Sofascore: " + str(v))
                return v
        raise RuntimeError("Sofascore did not answer: " + url)

    def _read_json_page(self, url: str, wait: float = 120.0) -> str:
        self.msg.setText("Reading the data from the page itself (solve the check in the window if one appears)...")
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
        while time.time() < end:
            txt = (self._eval("document.body ? document.body.innerText : ''") or "").strip()
            if txt[:1] in ("{", "["):
                return txt
            self._sleep(2000)
        raise RuntimeError("Sofascore page gave no data: " + url)

    def _eval(self, js: str):
        out = {"v": None}
        loop = QEventLoop()

        def done(res):
            out["v"] = res
            loop.quit()

        self.view.page().runJavaScript(js, done)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        return out["v"]

    def _hook(self, u: str) -> str:
        return self.get_json(u) if "api.sofascore.com" in u else self.get_html(u)

    def run_auto(self) -> None:
        """Sofascore first (saved id, else search by club name), Transfermarkt as the backup."""
        if self._busy:
            return
        self._busy = True
        self.b_use.setEnabled(False)
        ds.HTTP_HOOK = self._hook
        errors = []
        try:
            sid = self.sofa_id
            if not sid:
                self.msg.setText(f"Searching {self.club} on Sofascore...")
                QApplication.processEvents()
                try:
                    sid = sf.best_match(self.club, sf.search_sofascore_team(self.club)) or 0
                    if not sid:
                        errors.append("no matching team in the search (" + sf.LAST_SEARCH_INFO + ")")
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"search: {exc}")
            if sid:
                try:
                    self.msg.setText("Reading Sofascore (squad, ratings, lineups)...")
                    QApplication.processEvents()
                    self.squad = sf.fetch_sofascore_team(sid, use_cache=True, lineup_mode=self.mode)
                    self.used_url = "sofa:%d" % sid
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"squad: {exc}")
                    self.squad = None
            if self.squad is None:
                tm = ds.parse_tm_url(self.tm_link)
                if tm:
                    self.msg.setText("Sofascore failed; trying Transfermarkt (backup)...")
                    QApplication.processEvents()
                    try:
                        self.squad = ds.fetch_transfermarkt_team(tm[0], tm[1], use_cache=True, lineup_mode=self.mode)
                        if len(self.squad.members) < 14:
                            raise ValueError("only %d players in the Transfermarkt squad" % len(self.squad.members))
                        self.used_url = "tm:%s:%d" % tm
                        self.squad.source += " [Sofascore failed: " + "; ".join(errors)[:200] + "]"
                    except Exception as exc:  # noqa: BLE001
                        self.squad = None
                        errors.append(f"Transfermarkt: {exc}")
        finally:
            ds.HTTP_HOOK = None
            self._busy = False
            self.b_use.setEnabled(True)
        if self.squad is not None:
            self.accept()
            return
        self.msg.setText(
            "Sofascore could not be read automatically (" + "; ".join(errors)[:300]
            + "). MANUAL: search the club in this window (Sofascore, Transfermarkt or FotMob), open its team page and "
            "press Use this page; the data is then taken from the browser."
        )
        self.open_site(0)

    def use_page(self) -> None:
        if self._busy:
            return
        url = self.view.url().toString()
        sid = sf.parse_sofa_url(url)
        tm = ds.parse_tm_url(url)
        fid = None if (tm or sid) else ds.parse_fotmob_id(url) if "fotmob." in url else None
        if not tm and not fid and not sid:
            QMessageBox.information(
                self, "Browser source",
                "Open a Sofascore team page, a Transfermarkt club page or a FotMob team page first.",
            )
            return
        self._busy = True
        self.b_use.setEnabled(False)
        ds.HTTP_HOOK = self._hook
        try:
            self.msg.setText("Reading the squad and lineups through the browser...")
            QApplication.processEvents()
            if sid:
                self.squad = sf.fetch_sofascore_team(sid, use_cache=True, lineup_mode=self.mode)
                self.used_url = "sofa:%d" % sid
            elif tm:
                self.squad = ds.fetch_transfermarkt_team(tm[0], tm[1], use_cache=True, lineup_mode=self.mode)
                if len(self.squad.members) < 14:
                    raise ValueError("only %d players were read from that page" % len(self.squad.members))
                self.used_url = "tm:%s:%d" % tm
            else:
                self.squad = ds.fetch_fotmob_team(fid, use_cache=True, lineup_mode=self.mode)
                if len(self.squad.members) < 14:
                    raise ValueError("only %d players were read from that page" % len(self.squad.members))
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
