"""Callnames (the player names the commentator says) for SP Football Life 2027 / PES 2021.

Where they live (doc 07 of FL-PES-2021-CONOCIMIENTO):
- Audio: Data\\dt41_<lang>_all.cpk -> <lang>/sound/acb/10_PLAYER.acb (CRI @UTF cue list) +
  <lang>/sound/awb/10_PLAYER.awb (AFS2, one CRI HCA clip per waveform). Cue names carry the
  callname id: AG_A1_P0_R056314 = plain name of callname 56314 (AG_ = Argentine Spanish).
- Names for the in-game edit list: Data\\dt40_all.cpk -> common/sound/menu/edit/EditPlayerName_<LANG>.bin
  ("SEPD": 0x90-byte header, u32 count at +0x10, then 96-byte rows = 32-byte cue name + 64-byte name).
- Per player: Player.bin record +0x04 (u32). 0 = the player's own id; anything else = that callname id.

Sider livecpk loose files win over the CPKs, like in the game.
"""

import os
import re
import struct
import tempfile
import unicodedata

from .cpk import Cpk, read_utf

LANG_NAMES = {
    "ags": "Argentina (Spanish)", "ara": "Arabic", "bra": "Brazil (Portuguese)", "can": "Cantonese",
    "chl": "Chile (Spanish)", "eng": "English", "fra": "French", "ger": "German", "gre": "Greek",
    "ita": "Italian", "jpn": "Japanese", "kor": "Korean", "man": "Mandarin", "mex": "Mexico (Spanish)",
    "por": "Portuguese", "spa": "Spain (Spanish)",
}
_CUE_ID = re.compile(r"_R(\d{6})(?:_|$)")
_PLAIN = re.compile(r"_P0_R\d{6}$")


def norm(s: str) -> str:
    """Upper-case, no accents, single spaces: 'Endō' -> 'ENDO'."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^A-Z0-9 ]+", " ", s.upper()).strip().replace("  ", " ")


def get_callname(player) -> int:
    raw = player.raw
    return struct.unpack_from("<I", raw, 4)[0] if len(raw) >= 8 else 0


def set_callname(player, cid: int) -> None:
    if len(player.raw) >= 8:
        struct.pack_into("<I", player.raw, 4, int(cid) & 0xFFFFFFFF)


def effective_id(player) -> int:
    return get_callname(player) or player.id


def parse_sepd(data: bytes) -> list[tuple[int, str, str]]:
    """EditPlayerName_<LANG>.bin -> [(callname id, name, cue name)]."""
    if data[:4] != b"SEPD":
        raise ValueError("not a SEPD name list")
    n = struct.unpack_from("<I", data, 0x10)[0]
    out = []
    for i in range(n):
        o = 0x90 + 96 * i
        if o + 96 > len(data):
            break
        cue = data[o:o + 32].split(b"\0")[0].decode("ascii", "replace")
        name = data[o + 32:o + 96].split(b"\0")[0].decode("utf-8", "replace")
        m = _CUE_ID.search(cue)
        if m:
            out.append((int(m.group(1)), name, cue))
    return out


class _Src:
    """A file either loose (livecpk) or inside a CPK: read(start, length)."""

    def __init__(self, path: str, base: int, size: int, where: str):
        self.path, self.base, self.size, self.where = path, base, size, where

    def read(self, start: int = 0, length: int | None = None) -> bytes:
        with open(self.path, "rb") as fh:
            fh.seek(self.base + start)
            return fh.read(self.size - start if length is None else length)


class Commentary:
    """One commentary language: cues per callname id, edit-list names, audio extraction."""

    def __init__(self, lang: str, acb: _Src, awb: _Src | None, names: list[tuple[int, str, str]]):
        self.lang = lang
        self.acb_src, self.awb_src = acb, awb
        root = read_utf(acb.read())[0]
        cue_names = read_utf(root["CueNameTable"])
        cues = read_utf(root["CueTable"])
        waves = read_utf(root["WaveformTable"])
        self.cues: dict[int, list[tuple[str, int]]] = {}  # id -> [(cue name, awb track)]
        for row in cue_names:
            m = _CUE_ID.search(row["CueName"])
            if not m:
                continue
            ci = row["CueIndex"]
            track = -1
            if 0 <= ci < len(cues) and cues[ci].get("ReferenceType") == 1:
                wi = cues[ci].get("ReferenceIndex", -1)
                if 0 <= wi < len(waves):
                    track = waves[wi].get("StreamAwbId", -1)
            self.cues.setdefault(int(m.group(1)), []).append((row["CueName"], track))
        self._afs2 = None
        hdr = root.get("StreamAwbAfs2Header") or b""
        if hdr[:4] == b"@UTF":
            try:
                hdr = read_utf(hdr)[0].get("Header") or b""
            except Exception:
                hdr = b""
        if hdr[:4] == b"AFS2":
            self._afs2 = self._parse_afs2(hdr)
        self.names = names
        self.name_of: dict[int, str] = {}
        for cid, nm, _cue in names:
            self.name_of.setdefault(cid, nm)

    @staticmethod
    def _parse_afs2(h: bytes):
        _m, _v, osz, isz, _r, cnt, align = struct.unpack_from("<4sBBBBII", h, 0)
        ids = [int.from_bytes(h[16 + isz * i:16 + isz * (i + 1)], "little") for i in range(cnt)]
        p = 16 + isz * cnt
        offs = [int.from_bytes(h[p + osz * i:p + osz * (i + 1)], "little") for i in range(cnt + 1)]
        return {"ids": {t: i for i, t in enumerate(ids)}, "offs": offs, "align": align or 1}

    def has_audio(self, cid: int) -> bool:
        return cid in self.cues

    def cue_count(self, cid: int) -> int:
        return len(self.cues.get(cid, ()))

    def hca(self, cid: int) -> bytes | None:
        """HCA clip of the plain name (P0) for callname `cid`, or its first cue."""
        lst = self.cues.get(cid) or []
        if not lst or not self.awb_src:
            return None
        lst = sorted(lst, key=lambda c: (not _PLAIN.search(c[0]), c[0]))
        afs = self._afs2
        if afs is None:
            h = self.awb_src.read(0, 16)
            cnt = struct.unpack_from("<I", h, 8)[0]
            osz, isz = h[5], h[6]
            afs = self._afs2 = self._parse_afs2(self.awb_src.read(0, 16 + (isz + osz) * cnt + osz))
        for _name, track in lst:
            i = afs["ids"].get(track)
            if i is None:
                continue
            a = afs["align"]
            start = (afs["offs"][i] + a - 1) // a * a
            data = self.awb_src.read(start, afs["offs"][i + 1] - start)
            if data[:3] == b"HCA" or data[:3] == bytes(x | 0x80 for x in b"HCA"):
                return data
        return None

    def wav(self, cid: int) -> bytes | None:
        clip = self.hca(cid)
        if clip is None:
            return None
        import cridecoder  # optional dependency: decodes CRI HCA

        return cridecoder.decode_hca_bytes(clip)


def _livecpk_file(roots: list[str], inner: str) -> str | None:
    for r in roots:
        p = os.path.join(r, *inner.split("/"))
        if os.path.isfile(p):
            return p
    return None


def _cpk_file(path: str, inner: str, cache: dict) -> _Src | None:
    if not os.path.isfile(path):
        return None
    arc = cache.get(path)
    if arc is None:
        arc = cache[path] = Cpk(path)
    if inner not in arc.files:
        return None
    off, size, ext = arc.files[inner]
    if size != ext:  # compressed: read whole and keep in a temp file
        data = arc.read(inner)
        tmp = os.path.join(tempfile.gettempdir(), "ezmisc_" + inner.replace("/", "_"))
        with open(tmp, "wb") as fh:
            fh.write(data)
        return _Src(tmp, 0, len(data), os.path.basename(path))
    return _Src(path, off, size, os.path.basename(path))


def find_languages(game_dir: str, roots: list[str] | None = None) -> list[str]:
    data = os.path.join(game_dir, "Data")
    out = set()
    if os.path.isdir(data):
        for n in os.listdir(data):
            m = re.fullmatch(r"dt41_([a-z]{3})_all\.cpk", n, re.I)
            if m:
                out.add(m.group(1).lower())
    for r in roots or []:
        for lang in LANG_NAMES:
            if os.path.isfile(os.path.join(r, lang, "sound", "acb", "10_PLAYER.acb")):
                out.add(lang)
    return sorted(out, key=lambda x: (x != "ags", x))


def load(game_dir: str, lang: str, roots: list[str] | None = None) -> Commentary:
    roots = roots or []
    cache: dict = {}
    data = os.path.join(game_dir, "Data")
    acb_in = f"{lang}/sound/acb/10_PLAYER.acb"
    awb_in = f"{lang}/sound/awb/10_PLAYER.awb"
    names_in = f"common/sound/menu/edit/EditPlayerName_{lang.upper()}.bin"
    cpk_path = os.path.join(data, f"dt41_{lang}_all.cpk")

    def src(inner: str, cpks: list[str]) -> _Src | None:
        p = _livecpk_file(roots, inner)
        if p:
            return _Src(p, 0, os.path.getsize(p), "livecpk")
        for c in cpks:
            s = _cpk_file(c, inner, cache)
            if s:
                return s
        return None

    acb = src(acb_in, [cpk_path])
    if acb is None:
        raise FileNotFoundError(f"{acb_in} not found (Data\\dt41_{lang}_all.cpk)")
    awb = src(awb_in, [cpk_path])
    names: list = []
    ns = src(names_in, [os.path.join(data, "dt40_all.cpk")])
    if ns:
        try:
            names = parse_sepd(ns.read())
        except ValueError:
            names = []
    return Commentary(lang, acb, awb, names)


def play_wav(wav: bytes) -> str:
    """Play WAV bytes without blocking (Windows); returns the temp file path."""
    p = os.path.join(tempfile.gettempdir(), "ezmisc_callname.wav")
    try:
        import winsound

        winsound.PlaySound(None, 0)
        with open(p, "wb") as fh:
            fh.write(wav)
        winsound.PlaySound(p, winsound.SND_FILENAME | winsound.SND_ASYNC)
    except ImportError:
        with open(p, "wb") as fh:
            fh.write(wav)
    return p


def surname_keys(player) -> list[str]:
    """Names to look for in the callname list: shirt name, then last word(s) of the full name."""
    keys = []
    for s in (player.shirt_name, player.name):
        n = norm(s)
        if not n:
            continue
        keys.append(n)
        parts = n.split()
        if len(parts) > 1:
            keys.append(parts[-1])
            keys.append(" ".join(parts[-2:]))
    seen, out = set(), []
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def build_index(com: Commentary, players) -> dict[str, list[int]]:
    """Normalised name -> callname ids that have audio (edit list first, then players with their own audio)."""
    idx: dict[str, list[int]] = {}
    for cid, nm, _cue in com.names:
        if com.has_audio(cid):
            idx.setdefault(norm(nm), []).append(cid)
    for cid in com.cues:
        p = players.get(cid) if hasattr(players, "get") else None
        if p is None:
            continue
        for k in surname_keys(p)[:1]:
            lst = idx.setdefault(k, [])
            if cid not in lst:
                lst.append(cid)
    return idx


def suggest(player, index: dict[str, list[int]]) -> int | None:
    for k in surname_keys(player):
        ids = index.get(k)
        if ids:
            return ids[0]
    return None
