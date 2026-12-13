"""Unified FLSession: auto-detects SP Football Life 2027, loads GameFiles + PesDatabase + EDIT00000000, saves safely."""

import json
import os
import struct

from . import backup, leagueflags
from .editfile import EditFile
from .gamefiles import GameFiles
from .kits import KitsManager
from .pesdb import PesDatabase

APP_DATA_DIR = os.path.join(
    os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config"),
    "FLOTPE",
)
SETTINGS_PATH = os.path.join(APP_DATA_DIR, "settings.json")
CACHE_DIR = os.path.join(APP_DATA_DIR, "cache")
BACKUP_DIR = os.path.join(APP_DATA_DIR, "backups")
LIVECPK_ROOT_NAME = "FLOTPE"


def load_settings() -> dict:
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    try:
        os.makedirs(APP_DATA_DIR, exist_ok=True)
        with open(SETTINGS_PATH, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
    except OSError:
        pass


def detect_fl2027_dir() -> str:
    candidates = [
        r"D:\SP Football Life 2027",
        r"C:\Program Files (x86)\SP Football Life 2027",
        r"C:\SP Football Life 2027",
        r"E:\SP Football Life 2027",
    ]
    for p in candidates:
        if os.path.isdir(p) and (
            os.path.isfile(os.path.join(p, "FL_2027.exe"))
            or os.path.isdir(os.path.join(p, "Data"))
        ):
            return p
    return ""


def is_pes2021_dir(path: str) -> bool:
    """Plain eFootball PES 2021: Sider (when installed) sits next to PES2021.exe, there is no SiderAddons."""
    return bool(path) and os.path.isfile(os.path.join(path, "PES2021.exe"))


def sider_dir_for(game_dir: str) -> str:
    """Sider folder of an install: the game folder for PES 2021, SiderAddons for Football Life ('' if none)."""
    if not game_dir:
        return ""
    if is_pes2021_dir(game_dir):
        return game_dir
    p = os.path.join(game_dir, "SiderAddons")
    return p if os.path.isdir(p) else ""


def detect_pes2021_dir() -> str:
    roots = []
    for base in (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"):
        roots.append(base)
    for drive in "CDEFG":
        roots += [f"{drive}:\\SteamLibrary", f"{drive}:\\Steam"]
    for r in roots:
        p = os.path.join(r, "steamapps", "common", "eFootball PES 2021")
        if is_pes2021_dir(p):
            return p
    return ""


def detect_pes2021_edit() -> str:
    base = os.path.join(os.path.expanduser("~"), "Documents", "KONAMI", "eFootball PES 2021 SEASON UPDATE")
    found = []
    if os.path.isdir(base):
        for entry in os.listdir(base):
            f = os.path.join(base, entry, "save", "EDIT00000000")
            if os.path.isfile(f):
                found.append(f)
    found.sort(key=lambda x: os.stat(x).st_mtime, reverse=True)
    return found[0] if found else ""


def detect_fl2027_edit() -> str:
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, "Documents", "SPGAME", "Football Life", "2027", "save", "EDIT00000000"),
        os.path.join(home, "Documents", "KONAMI", "SP Football Life 2027", "save", "EDIT00000000"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return ""


def detect_fl_key(game_dir: str = "", edit_path: str = "") -> str:
    candidates = []
    if edit_path:
        candidates.append(os.path.join(os.path.dirname(edit_path), "fl_key.bin"))
    if game_dir:
        candidates.append(os.path.join(game_dir, "fl_key.bin"))
    candidates.extend([
        os.path.join(APP_DATA_DIR, "fl_key.bin"),
        os.path.join(os.environ.get("APPDATA", ""), "PES21EditorAIo", "fl_key.bin"),
        os.path.join(os.environ.get("APPDATA", ""), "PES6Stealer", "fl_key.bin"),
    ])
    for p in candidates:
        if p and os.path.isfile(p):
            return p
    return ""


def ensure_sider_livecpk_root(sider_dir: str, folder_name: str = LIVECPK_ROOT_NAME, backup_root: str | None = BACKUP_DIR) -> bool:
    """Ensure `cpk.root = ".\\livecpk\\<folder_name>"` is the FIRST active cpk.root in sider.ini."""
    if not sider_dir:
        return False
    ini_path = os.path.join(sider_dir, "sider.ini")
    if not os.path.isfile(ini_path):
        return False
    target_line = f'cpk.root = ".\\livecpk\\{folder_name}"'
    with open(ini_path, encoding="utf-8", errors="replace") as fh:
        lines = fh.readlines()

    first_cpk_idx = None
    our_idx = None
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith(";"):
            continue
        if s.lower().startswith("cpk.root"):
            if first_cpk_idx is None:
                first_cpk_idx = i
            if folder_name.lower() in s.lower():
                our_idx = i

    # Already first active cpk.root -> nothing to change
    if our_idx is not None and our_idx == first_cpk_idx:
        return False

    backup.make_backup(ini_path, backup_root)
    # Remove any existing lower-priority occurrence of our root
    if our_idx is not None:
        lines = [
            line for line in lines
            if not (
                not line.strip().startswith(";")
                and line.strip().lower().startswith("cpk.root")
                and folder_name.lower() in line.lower()
            )
        ]

    insert_idx = None
    for i, line in enumerate(lines):
        if not line.strip().startswith(";") and line.strip().lower().startswith("cpk.root"):
            insert_idx = i
            break
    if insert_idx is None:
        for i, line in enumerate(lines):
            if line.strip().lower().startswith("livecpk.enabled"):
                insert_idx = i + 1
                break
    if insert_idx is None:
        lines.append("\n" + target_line + "\n")
    else:
        lines.insert(insert_idx, target_line + "\n")
    with open(ini_path, "w", encoding="utf-8") as fh:
        fh.writelines(lines)
    return True


def get_player_callname_id(player_rec) -> int:
    """Read 32-bit commentary/callname ID at offset +0x04 of Player.bin record (0 = use player_id)."""
    if len(player_rec.raw) < 8:
        return 0
    return struct.unpack_from("<I", player_rec.raw, 4)[0]


def set_player_callname_id(player_rec, callname_id: int) -> None:
    """Write 32-bit commentary/callname ID at offset +0x04 of Player.bin record."""
    if len(player_rec.raw) >= 8:
        struct.pack_into("<I", player_rec.raw, 4, int(callname_id) & 0xFFFFFFFF)


class FLSession:
    """Holds the active Football Life 2027 virtual FS, database, EDIT00000000 overlay, and kits manager."""

    def __init__(self, game_dir: str, edit_path: str = "", key_path: str = "",
                 sider_dir: str = "", output_livecpk_dir: str = "", cache_dir: str = CACHE_DIR):
        self.game_dir = game_dir
        self.sider_dir = sider_dir or sider_dir_for(game_dir)
        self.output_livecpk_dir = output_livecpk_dir or (
            os.path.join(self.sider_dir, "livecpk", LIVECPK_ROOT_NAME)
            if self.sider_dir
            else os.path.join(game_dir, "livecpk", LIVECPK_ROOT_NAME)
            if is_pes2021_dir(game_dir)
            else os.path.join(game_dir, "SiderAddons", "livecpk", LIVECPK_ROOT_NAME)
        )
        self.edit_path = edit_path
        self.key_path = key_path or detect_fl_key(game_dir, edit_path)

        toc_cache = os.path.join(cache_dir, "toc_fl2027") if cache_dir else None
        self.game_files = GameFiles(game_dir, self.sider_dir, cache_dir=toc_cache)
        self.db = PesDatabase(self.game_files)

        self.edit_file: EditFile | None = None
        self.edit_error: str = ""
        self._try_load_edit_overlay()
        try:
            leagueflags.load_overrides(self.db, self.sider_dir)
        except Exception:
            pass

        self.kits = KitsManager(
            self.game_files,
            sider_dir=self.sider_dir,
            output_livecpk_dir=self.output_livecpk_dir,
        )
        self.modified_players: set[int] = set()
        self.modified_teams: set[int] = set()
        self.modified_squads: set[int] = set()
        self.modified_tactics: set[tuple[int, int]] = set()

    def _try_load_edit_overlay(self) -> None:
        ef_path = self.edit_path
        kf_path = self.key_path
        if not ef_path or not os.path.isfile(ef_path) or not kf_path or not os.path.isfile(kf_path):
            # No EDIT00000000: the game fields PlayerAssignment `order` 0..10 as the Starting XI,
            # so keep squads in that order (what the game uses), not a computed best XI.
            return
        try:
            with open(kf_path, "rb") as fh:
                key_blob = fh.read()
            ef = EditFile(ef_path, key_blob)
            self.edit_file = ef
            for pid, prec in ef.players.items():
                if pid in self.db.players:
                    self.db.players[pid] = prec
            for tid, (tname, tshort) in ef.teams.items():
                if tid in self.db.teams and tname:
                    self.db.teams[tid].name = tname
                    if tshort:
                        self.db.teams[tid].short_name = tshort
            for tid in list(self.db.team_squads.keys()):
                ordered = ef.ordered_squad(tid)
                if not ordered:
                    continue
                by_pid = {a.player_id: a for a in self.db.team_squads[tid]}
                new_squad = []
                seen = set()
                for pid, num in ordered:
                    a = by_pid.get(pid)
                    if a is not None and pid not in seen:
                        if num:
                            a.shirt_num = num
                        new_squad.append(a)
                        seen.add(pid)
                for a in self.db.team_squads[tid]:
                    if a.player_id not in seen:
                        new_squad.append(a)
                for idx, a in enumerate(new_squad):
                    a.order = idx
                self.db.team_squads[tid] = new_squad
        except Exception as exc:
            self.edit_error = str(exc)
            self.edit_file = None
            # EDIT00000000 unreadable: keep PlayerAssignment `order`, which is what the game uses then.

    def team_formation(self, team_id: int, variant: int = 0):
        if self.edit_file is not None and team_id in self.edit_file.gp_formations:
            vlist = self.edit_file.gp_formations[team_id]
            if vlist and len(vlist[variant % len(vlist)]) == 11:
                return vlist[variant % len(vlist)]
        return self.db.team_formation(team_id, variant)

    @property
    def is_dirty(self) -> bool:
        return bool(
            self.db.dirty_tables
            or self.modified_players
            or self.modified_teams
            or self.modified_squads
            or self.modified_tactics
        )

    def mark_player_modified(self, player_id: int) -> None:
        self.db.mark_player_dirty(player_id)
        self.modified_players.add(player_id)

    def mark_team_modified(self, team_id: int) -> None:
        self.db.mark_team_dirty(team_id)
        self.modified_teams.add(team_id)

    def mark_squad_modified(self, team_id: int) -> None:
        self.db.dirty_tables.add("PlayerAssignment")
        self.modified_squads.add(team_id)

    def update_formation(self, team_id: int, variant: int, slots) -> None:
        self.db.set_team_formation(team_id, variant, slots)
        if self.edit_file is not None and team_id in self.edit_file.gp_formations:
            self.edit_file.put_gameplan_formation(team_id, variant, slots)
        self.modified_tactics.add((team_id, variant % 3))

    def save(self, save_livecpk: bool = True, save_edit: bool = True,
             backup_root: str | None = BACKUP_DIR) -> list[str]:
        """Save all pending database & EDIT00000000 changes safely with backups."""
        saved: list[str] = []

        if save_livecpk and self.db.dirty_tables:
            out_pesdb = os.path.join(self.output_livecpk_dir, "common", "etc", "pesdb")
            os.makedirs(out_pesdb, exist_ok=True)
            tables = set(self.db.dirty_tables) | self.db.stale_tables(self.output_livecpk_dir)
            for name in sorted(tables):
                fname = name if name.endswith(".bin") else f"{name}.bin"
                dst = os.path.join(out_pesdb, fname)
                if os.path.isfile(dst):
                    backup.make_backup(dst, backup_root)
            written = self.db.write_livecpk(self.output_livecpk_dir, tables)
            saved.extend(written)
            if self.sider_dir:
                ensure_sider_livecpk_root(self.sider_dir, LIVECPK_ROOT_NAME, backup_root)
                try:
                    flags = leagueflags.install(self.db, self.sider_dir, backup_root=backup_root)
                    if flags:
                        saved.append(flags)
                except Exception:
                    pass

        if save_edit and self.edit_file is not None and (
            self.modified_players or self.modified_teams or self.modified_squads or self.modified_tactics
        ):
            for pid in self.modified_players:
                prec = self.db.players.get(pid)
                if prec is not None:
                    self.edit_file.put_player(prec)
            for tid in self.modified_teams:
                trec = self.db.teams.get(tid)
                if trec is not None:
                    self.edit_file.put_team_name(tid, trec.name, trec.short_name)
            for tid in self.modified_squads:
                squad = self.db.team_squads.get(tid, [])
                if squad:
                    self.edit_file.put_squad(tid, [(a.player_id, a.shirt_num) for a in squad])
            if self.edit_path and os.path.isfile(self.edit_path):
                backup.make_backup(self.edit_path, backup_root)
            self.edit_file.save(self.edit_path)
            saved.append(self.edit_path)

        self.db.dirty_tables.clear()
        self.modified_players.clear()
        self.modified_teams.clear()
        self.modified_squads.clear()
        self.modified_tactics.clear()
        return saved
