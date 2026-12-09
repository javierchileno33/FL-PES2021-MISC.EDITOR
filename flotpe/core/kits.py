"""Kits reader & editor for FL 2027 / PES 2021 (Sider content/kits + game CPK/livecpk realUni)."""

import os
import re
from dataclasses import dataclass

from PIL import Image

from . import backup, ftex, uniparam
from .gamefiles import GameFiles

TEAM_UNI_DIR = "common/character0/model/character/uniform/team/"
TEX_DIR = "Asset/model/character/uniform/texture/#windx11/"
KIT_KINDS = (
    ("1st", "Home (1st)"),
    ("2nd", "Away (2nd)"),
    ("3rd", "Third (3rd)"),
    ("4th", "Fourth (4th)"),
    ("GK1st", "Goalkeeper 1"),
    ("GK2nd", "Goalkeeper 2"),
)


@dataclass
class KitEntry:
    team_id: int
    label: str
    source: str  # "sider" or "game"
    tex_name: str  # inner texture name (without .ftex) or filename
    inner_tex_path: str  # for "game": Asset/.../<name>.ftex
    disk_path: str = ""  # for "sider": full path to texture file on disk
    config_path: str = ""  # for "sider": config.txt if present
    where: str = ""

    @property
    def slot(self) -> str:
        """Normalized kit slot code ('p1', 'p2', 'p3', 'p4', 'g1', 'g2', etc.)."""
        lbl = (self.label or "").strip().lower()
        if lbl.startswith("sider:"):
            return lbl.split(":", 1)[1].strip()
        mapping = {
            "home (1st)": "p1",
            "away (2nd)": "p2",
            "third (3rd)": "p3",
            "fourth (4th)": "p4",
            "goalkeeper 1": "g1",
            "goalkeeper 2": "g2",
        }
        if lbl in mapping:
            return mapping[lbl]
        for k in ("p1", "p2", "p3", "p4", "g1", "g2"):
            if k in lbl:
                return k
        return lbl or "p1"


_MAP_QUOTED_RE = re.compile(r'^\s*(\d+)\s*,\s*"([^"]+)"')
_MAP_PLAIN_RE = re.compile(r"^\s*(\d+)\s*,\s*([^#;]+)")


def _parse_kits_map(sider_dir: str) -> dict[int, str]:
    """Parse SiderAddons/content/kits/map.txt (and kit-server/map.txt) -> {team_id: team_kit_dir}."""
    out: dict[int, str] = {}
    if not sider_dir:
        return out
    for sub in ("kits", "kit-server"):
        kits_root = os.path.join(sider_dir, "content", sub)
        map_file = os.path.join(kits_root, "map.txt")
        if not os.path.isfile(map_file):
            continue
        try:
            with open(map_file, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    s = line.strip()
                    if not s or s.startswith("#") or s.startswith(";"):
                        continue
                    m = _MAP_QUOTED_RE.match(s) or _MAP_PLAIN_RE.match(s)
                    if not m:
                        continue
                    tid = int(m.group(1))
                    rel = m.group(2).strip().strip('"')
                    if not rel:
                        continue
                    folder = rel if os.path.isabs(rel) else os.path.normpath(os.path.join(kits_root, rel))
                    if os.path.isdir(folder):
                        out[tid] = folder
        except OSError:
            pass
    return out


class KitsManager:
    """Finds, previews, exports, and replaces kits for any team."""

    def __init__(self, game_files: GameFiles, sider_dir: str = "", output_livecpk_dir: str = ""):
        self.game_files = game_files
        self.sider_dir = sider_dir
        self.output_livecpk_dir = output_livecpk_dir
        self.sider_map = _parse_kits_map(sider_dir)

    def refresh_sider_map(self) -> None:
        self.sider_map = _parse_kits_map(self.sider_dir)

    def list_kits(self, team_id: int) -> list[KitEntry]:
        entries: list[KitEntry] = []

        # 1. Sider content/kits (if team is mapped) — outfield kits (p1, p2...) before GK (g1...)
        sider_folder = self.sider_map.get(team_id)
        if sider_folder and os.path.isdir(sider_folder):
            def _kit_sort_key(name: str) -> tuple[int, str]:
                low = name.lower()
                if low.startswith("p"):
                    return (0, low)
                if low.startswith("g"):
                    return (1, low)
                return (2, low)

            for sub in sorted(os.listdir(sider_folder), key=_kit_sort_key):
                sub_path = os.path.join(sider_folder, sub)
                if not os.path.isdir(sub_path):
                    continue
                tex_file = self._find_kit_texture_in_dir(sub_path)
                if tex_file:
                    cfg = os.path.join(sub_path, "config.txt")
                    entries.append(
                        KitEntry(
                            team_id=team_id,
                            label=f"Sider: {sub}",
                            source="sider",
                            tex_name=os.path.basename(tex_file),
                            inner_tex_path="",
                            disk_path=tex_file,
                            config_path=cfg if os.path.isfile(cfg) else "",
                            where=f"content/kits/{os.path.basename(sider_folder)}/{sub}",
                        )
                    )

        # 2. Game base (livecpk + CPK realUni.bin)
        # The engine names kit definitions after kit_key(team_id), not the raw id
        # (e.g. 71582 -> 6046/6046_ACL_1st_realUni.bin).
        num, stem = uniparam.kit_key(team_id)
        prefixes = [f"{TEAM_UNI_DIR}{num}/"]
        if num != team_id:
            prefixes.append(f"{TEAM_UNI_DIR}{team_id}/")  # legacy OTPE <= 0.0.12 layout
        uni_files = set()
        for pre in prefixes:
            uni_files |= self.game_files.names(pre)
        seen_tex = set()
        for kind_code, kind_label in KIT_KINDS:
            candidates = (
                f"{prefixes[0]}{stem}{kind_code}_realUni.bin",
                f"{prefixes[0]}{stem}{kind_code}.bin",
                f"{prefixes[-1]}{team_id}_DEF_{kind_code}_realUni.bin",
                f"{prefixes[-1]}{team_id}_ACL_{kind_code}_realUni.bin",
            )
            for cand in candidates:
                if cand not in uni_files:
                    continue
                raw = self.game_files.read(cand)
                if not raw or len(raw) < 56:
                    continue
                tex_name = raw[40:56].split(b"\0", 1)[0].decode("ascii", errors="ignore").strip()
                if not tex_name or tex_name in seen_tex:
                    continue
                inner_tex = TEX_DIR + tex_name + ".ftex"
                where = self.game_files.where(inner_tex)
                if where:
                    seen_tex.add(tex_name)
                    entries.append(
                        KitEntry(
                            team_id=team_id,
                            label=kind_label,
                            source="game",
                            tex_name=tex_name,
                            inner_tex_path=inner_tex,
                            where=where,
                        )
                    )
                    break

        return entries

    @staticmethod
    def _find_kit_texture_in_dir(folder: str) -> str | None:
        files = os.listdir(folder)
        # Prefer shirt/kit texture files (u0xxxp1.ftex, kit.ftex, etc.) over _back/_chest/_leg/_name/_srm
        skip_suffixes = ("_back", "_chest", "_leg", "_name", "_srm", "_nrm", "_mask")
        for ext in (".ftex", ".dds", ".png"):
            for fn in sorted(files):
                low = fn.lower()
                if not low.endswith(ext):
                    continue
                stem = os.path.splitext(low)[0]
                if any(stem.endswith(s) for s in skip_suffixes):
                    continue
                return os.path.join(folder, fn)
        return None

    def load_image(self, entry: KitEntry) -> Image.Image:
        if entry.source == "sider" and entry.disk_path:
            with open(entry.disk_path, "rb") as fh:
                return ftex.load_any_image(fh.read())
        data = self.game_files.read(entry.inner_tex_path)
        if not data:
            raise FileNotFoundError(f"Kit texture not found: {entry.inner_tex_path}")
        return ftex.load_any_image(data)

    def export_png(self, entry: KitEntry, dst_png: str) -> str:
        img = self.load_image(entry)
        os.makedirs(os.path.dirname(os.path.abspath(dst_png)), exist_ok=True)
        img.save(dst_png, "PNG")
        return dst_png

    def replace_texture_from_png(
        self, entry: KitEntry, src_png: str, backup_root: str | None = None
    ) -> str:
        """Replace kit texture safely with backup. Writes FTEX to livecpk (game kits) or Sider folder."""
        img = Image.open(src_png).convert("RGBA")
        if entry.source == "sider" and entry.disk_path:
            backup.make_backup(entry.disk_path, backup_root)
            if entry.disk_path.lower().endswith(".ftex"):
                with open(entry.disk_path, "wb") as fh:
                    fh.write(ftex.from_image(img))
            else:
                img.save(entry.disk_path)
            return entry.disk_path

        if not self.output_livecpk_dir:
            raise ValueError("No output livecpk folder configured")
        dst = os.path.join(self.output_livecpk_dir, *entry.inner_tex_path.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        backup.make_backup(dst, backup_root)
        with open(dst, "wb") as fh:
            fh.write(ftex.from_image(img))
        return dst
