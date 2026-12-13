"""Find a player's photo online (Wikipedia / Wikimedia Commons) for the team minifaces.

Uses only the public MediaWiki API: search "<name> footballer" on Wikipedia (English, then Spanish),
accept the first hit whose intro says it is a footballer, and download that page's lead image.
Photos on Wikipedia are free-licence files (credit: Wikimedia Commons authors) but many players have
no photo and some photos are full-body or busy, so every result is shown for review before install.
"""

import json
import os
import re
import unicodedata
import urllib.parse
import urllib.request

UA = "EZ-MISC-EDITOR/0.1 (football game modding tool)"
LANGS = (("en", "footballer"), ("es", "futbolista"))
FOOT_WORDS = ("footballer", "football player", "soccer", "futbolista", "goalkeeper", "striker", "midfielder",
              "defender", "portero", "delantero", "centrocampista", "defensa")


def _fold(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "")
    return re.sub(r"\W+", " ", "".join(c for c in t if not unicodedata.combining(c))).lower().strip()


def _get(url: str, timeout: int = 12) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - https only, fixed hosts
        return r.read()


def _api(lang: str, params: dict) -> dict:
    q = urllib.parse.urlencode({**params, "format": "json", "formatversion": "2"})
    return json.loads(_get(f"https://{lang}.wikipedia.org/w/api.php?{q}"))


def find_image_url(name: str, fetch=_api) -> tuple[str, str] | None:
    """Return (image_url, page_title) for a footballer's lead image, or None."""
    for lang, word in LANGS:
        try:
            data = fetch(lang, {
                "action": "query", "generator": "search", "gsrsearch": f"{name} {word}", "gsrlimit": "4",
                "prop": "pageimages|extracts", "piprop": "original", "exintro": "1", "explaintext": "1",
                "exchars": "300", "redirects": "1",
            })
        except Exception:  # noqa: BLE001 - offline / blocked: try the next language
            continue
        pages = sorted(data.get("query", {}).get("pages", []), key=lambda p: p.get("index", 99))
        key = _fold(name).split()
        for p in pages:
            title = _fold(p.get("title", ""))
            intro = (p.get("extract") or "").lower()
            src = (p.get("original") or {}).get("source", "")
            if not src or not src.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                continue
            if any(w in intro for w in FOOT_WORDS) and key and key[-1] in title:
                return src, p.get("title", "")
    return None


SOFIFA_VERSIONS = ("26", "25", "24", "23")


def sofifa_image_url(name: str, get=_get) -> tuple[str, str] | None:
    """Best effort: sofifa.com keyword search -> first player id -> cdn.sofifa.net portrait (transparent PNG).

    Sofifa may answer 403 to automated clients (Cloudflare); then this returns None and the caller moves on.
    """
    try:
        q = urllib.parse.urlencode({"keyword": name})
        html = get(f"https://sofifa.com/players?{q}").decode("utf-8", "ignore")
    except Exception:  # noqa: BLE001
        return None
    m = re.search(r'href="/player/(\d+)/([^/"]*)/', html)
    if not m:
        return None
    pid = m.group(1).zfill(6)
    for ver in SOFIFA_VERSIONS:
        url = f"https://cdn.sofifa.net/players/{pid[:3]}/{pid[3:]}/{ver}_240.png"
        try:
            get(url, 15)
            return url, f"sofifa {m.group(2)}"
        except Exception:  # noqa: BLE001
            continue
    return None


def download(name: str, pid: int, cache_dir: str, find=None, get=_get) -> tuple[str | None, str]:
    """Download the photo for one player into cache_dir/<pid>.<ext>. Returns (path or None, message)."""
    os.makedirs(cache_dir, exist_ok=True)
    for ext in (".jpg", ".png", ".jpeg", ".webp"):
        cached = os.path.join(cache_dir, f"{pid}{ext}")
        if os.path.isfile(cached):
            return cached, "cached"
    # Sofifa first (transparent portraits that suit the minifaces), Wikipedia as the fallback
    hit = find(name) if find else (sofifa_image_url(name) or find_image_url(name))
    if not hit:
        return None, "no photo found"
    url, title = hit
    try:
        data = get(url, 30)
    except Exception as exc:  # noqa: BLE001
        return None, f"download failed: {exc}"
    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower() or ".jpg"
    path = os.path.join(cache_dir, f"{pid}{ext}")
    with open(path, "wb") as fh:
        fh.write(data)
    return path, title if title.startswith("sofifa") else f"Wikipedia: {title}"
