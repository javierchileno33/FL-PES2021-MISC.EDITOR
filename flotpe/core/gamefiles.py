"""Virtual filesystem for PES 2021 / Football Life: Sider livecpk + download CPKs + Data CPKs."""

import json
import os
import re

from . import cpk

CREST_DIR = "common/render/symbol/flag/"
COMP_LOGO_DIR = "common/render/symbol/emblemLc/"
CREST_PATTERNS = (
    "e_%06d_r_l.png",
    "e_%06d_r_ll.png",
    "e_%06d_r.png",
    "e_%06d_r_w_l.png",
    "e_%06d_r_w.png",
    "e_%06d_f_l.png",
    "e_%06d_f.png",
)
COMP_LOGO_PATTERNS = (
    "emb_%04d_l.png",
    "emb_%04d_ll.png",
    "emb_%04d_w_l.png",
    "emb_%04d_w_ll.png",
    "emb_%04d_b_l.png",
    "emb_%04d_b_ll.png",
)
FLAG_PATTERNS = ("flag_%03d_l.png", "flag_%03d.png", "flag_%03d_ll.png")

_KEEP_PREFIXES = (
    "common/etc/pesdb/",
    "common/render/symbol/flag/",
    "common/render/symbol/emblemLc/",
    "common/character0/model/character/uniform/",
    "Asset/model/character/uniform/",
    "Asset/model/character/face/real/",
)


def parse_sider_roots(sider_dir: str) -> list[str]:
    """Return active `cpk.root` directories from sider.ini in priority order."""
    if not sider_dir:
        return []
    ini = os.path.join(sider_dir, "sider.ini")
    if not os.path.isfile(ini):
        return []
    roots = []
    try:
        with open(ini, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                s = line.strip()
                if not s or s.startswith(";"):
                    continue
                if s.lower().startswith("cpk.root"):
                    parts = s.split("=", 1)
                    if len(parts) < 2:
                        continue
                    val = parts[1].strip().strip('"')
                    p = val if os.path.isabs(val) else os.path.normpath(os.path.join(sider_dir, val))
                    if os.path.isdir(p) and p not in roots:
                        roots.append(p)
    except OSError:
        pass
    return roots


def list_cpk_archives(game_dir: str) -> list[str]:
    """Return game .cpk paths in lookup priority order (download/data_s* newest first, then Data)."""
    out = []
    if not game_dir or not os.path.isdir(game_dir):
        return out
    dl = os.path.join(game_dir, "download")
    if os.path.isdir(dl):
        names = [n for n in os.listdir(dl) if n.lower().endswith(".cpk")]
        data_s = sorted((n for n in names if n.lower().startswith("data_s")), reverse=True)
        others = sorted((n for n in names if n not in data_s), reverse=True)
        out.extend(os.path.join(dl, n) for n in data_s + others)
    data = os.path.join(game_dir, "Data")
    if os.path.isdir(data):
        out.extend(
            os.path.join(data, n)
            for n in sorted(os.listdir(data), reverse=True)
            if n.lower().endswith(".cpk")
        )
    return out


class GameFiles:
    """Resolves game files just like Sider + Fox Engine (livecpk loose files first, then CPKs)."""

    def __init__(self, game_dir: str, sider_dir: str = "", cache_dir: str | None = None):
        self.game_dir = game_dir
        self.sider_dir = sider_dir
        self.roots = parse_sider_roots(sider_dir)
        self.cache_dir = cache_dir
        self.cpks: list[cpk.Cpk] = []
        self.errors: list[str] = []
        self._index: dict[str, cpk.Cpk] = {}
        self._crest_cache: dict[int, bytes | None] = {}
        self._comp_logo_cache: dict[int, bytes | None] = {}

        for path in list_cpk_archives(game_dir):
            try:
                arc = self._open_cpk(path)
            except (OSError, ValueError, KeyError) as exc:
                self.errors.append(f"{os.path.basename(path)}: {exc}")
                continue
            self.cpks.append(arc)
            for name in arc.files:
                self._index.setdefault(name, arc)

    def _open_cpk(self, path: str) -> cpk.Cpk:
        st = os.stat(path)
        key = f"{os.path.basename(path)}|{st.st_size}|{int(st.st_mtime)}|v4"
        cf = None
        if self.cache_dir:
            os.makedirs(self.cache_dir, exist_ok=True)
            safe = re.sub(r"[^\w.-]", "_", os.path.basename(path))
            cf = os.path.join(self.cache_dir, safe + ".json")
            try:
                with open(cf, encoding="utf-8") as fh:
                    j = json.load(fh)
                if j.get("key") == key:
                    arc = cpk.Cpk.__new__(cpk.Cpk)
                    arc.path = path
                    arc.files = {k: tuple(v) for k, v in j["files"].items()}
                    return arc
            except (OSError, ValueError, KeyError):
                pass
        arc = cpk.Cpk(path)
        if cf:
            keep = {k: v for k, v in arc.files.items() if k.startswith(_KEEP_PREFIXES)}
            try:
                with open(cf, "w", encoding="utf-8") as fh:
                    json.dump({"key": key, "files": keep}, fh)
            except OSError:
                pass
        return arc

    def read(self, inner: str) -> bytes | None:
        inner = inner.lstrip("/").replace("\\", "/")
        for root in self.roots:
            p = os.path.join(root, *inner.split("/"))
            if os.path.isfile(p):
                with open(p, "rb") as fh:
                    return fh.read()
        arc = self._index.get(inner)
        return arc.read(inner) if arc else None

    def where(self, inner: str) -> str | None:
        inner = inner.lstrip("/").replace("\\", "/")
        for root in self.roots:
            p = os.path.join(root, *inner.split("/"))
            if os.path.isfile(p):
                return f"livecpk/{os.path.basename(root)}"
        arc = self._index.get(inner)
        return os.path.basename(arc.path) if arc else None

    def names(self, prefix: str) -> set[str]:
        prefix = prefix.lstrip("/").replace("\\", "/")
        out = {k for k in self._index if k.startswith(prefix)}
        for root in self.roots:
            d = os.path.join(root, *prefix.rstrip("/").split("/"))
            if os.path.isdir(d):
                try:
                    for n in os.listdir(d):
                        out.add(prefix + n)
                except OSError:
                    pass
        return out

    def crest_disk_path(self, team_id: int) -> str | None:
        """Return the loose file path in Sider livecpk for team_id's crest, if any."""
        for root in self.roots:
            for pat in CREST_PATTERNS:
                rel = CREST_DIR + (pat % team_id)
                p = os.path.join(root, *rel.split("/"))
                if os.path.isfile(p):
                    return p
        return None

    def read_crest(self, team_id: int) -> bytes | None:
        if team_id in self._crest_cache:
            return self._crest_cache[team_id]
        for pat in CREST_PATTERNS:
            rel = CREST_DIR + (pat % team_id)
            data = self.read(rel)
            if data:
                self._crest_cache[team_id] = data
                return data
        self._crest_cache[team_id] = None
        return None

    def invalidate_crest(self, team_id: int) -> None:
        self._crest_cache.pop(team_id, None)

    def comp_logo_disk_path(self, comp_id: int) -> str | None:
        for root in self.roots:
            for pat in COMP_LOGO_PATTERNS:
                rel = COMP_LOGO_DIR + (pat % comp_id)
                p = os.path.join(root, *rel.split("/"))
                if os.path.isfile(p):
                    return p
        return None

    def read_comp_logo(self, comp_id: int) -> bytes | None:
        if comp_id in self._comp_logo_cache:
            return self._comp_logo_cache[comp_id]
        for pat in COMP_LOGO_PATTERNS:
            rel = COMP_LOGO_DIR + (pat % comp_id)
            data = self.read(rel)
            if data:
                self._comp_logo_cache[comp_id] = data
                return data
        self._comp_logo_cache[comp_id] = None
        return None

    def where_comp_logo(self, comp_id: int) -> str | None:
        for pat in COMP_LOGO_PATTERNS:
            rel = COMP_LOGO_DIR + (pat % comp_id)
            w = self.where(rel)
            if w:
                return f"{w} ({pat % comp_id})"
        return None

    def where_crest(self, team_id: int) -> str | None:
        for pat in CREST_PATTERNS:
            rel = CREST_DIR + (pat % team_id)
            w = self.where(rel)
            if w:
                return f"{w} ({pat % team_id})"
        return None

    def invalidate_comp_logo(self, comp_id: int) -> None:
        self._comp_logo_cache.pop(comp_id, None)

    def read_flag(self, country_id: int) -> bytes | None:
        for pat in FLAG_PATTERNS:
            rel = CREST_DIR + (pat % country_id)
            data = self.read(rel)
            if data:
                return data
        return None
