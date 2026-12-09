"""Stealer engine: steal squads, emblems, and kits from WEPES (.ted/.png) or another FL/PES 2021 into FL 2027."""

from dataclasses import dataclass, field
import io
import os
import re
import unicodedata
import zipfile

from PIL import Image

from ..core import backup, ftex
from ..core.gamefiles import COMP_LOGO_DIR, COMP_LOGO_PATTERNS, CREST_PATTERNS, GameFiles
from ..core.kits import KitsManager, _MAP_PLAIN_RE, _MAP_QUOTED_RE
from ..core.pesdb import (
    ABIL_BITS,
    POS_BITS,
    POS_NAMES,
    SKILL_BITS,
    AssignmentRecord,
    PesDatabase,
    PlayerRecord,
)
from ..core.session import FLSession, LIVECPK_ROOT_NAME, ensure_sider_livecpk_root
from ..core.wepes import WepesDatabase, WepesFiles, has_teds


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _surname(s: str) -> str:
    parts = _norm(s).split()
    return parts[-1] if parts else ""


@dataclass
class SourcePlayer:
    pid: int
    name: str
    shirt_name: str
    pos: int
    age: int
    height: int
    weight: int
    nation: int
    foot: int
    weak_use: int
    weak_acc: int
    form: int
    injury: int
    style: int
    pos_ratings: list[int]
    abilities: list[int]
    skills: list[int]
    shirt_num: int = 0
    ovr: int = 65


@dataclass
class SourceTeam:
    tid: int
    name: str
    short_name: str
    league: str
    players: list[SourcePlayer] = field(default_factory=list)


class ZipWorldAdapter:
    """Read-only virtual GameFiles over an FL Mod Studio World Pack .zip (e.g. GigaPack-1.0.zip)."""

    def __init__(self, zip_path: str):
        self.zip_path = zip_path
        self.zf = zipfile.ZipFile(zip_path, "r")
        self._names = set(self.zf.namelist())
        self._lower_map: dict[str, str] = {n.lower(): n for n in self._names}

        # Detect livecpk world root (prefix before common/etc/pesdb/Team.bin)
        self.world_prefix = ""
        for n in self._names:
            if n.lower().endswith("common/etc/pesdb/team.bin"):
                self.world_prefix = n[: -len("common/etc/pesdb/Team.bin")]
                break
        if not self.world_prefix:
            raise ValueError("No common/etc/pesdb/Team.bin found inside this .zip pack.")

        # Detect kit-server / kits map.txt inside the zip
        self.kit_root = ""
        self.kit_map: dict[int, str] = {}
        for cand in ("SiderAddons/content/kit-server/map.txt", "SiderAddons/content/kits/map.txt"):
            actual = self._lower_map.get(cand.lower())
            if actual:
                self.kit_root = actual[: -len("map.txt")]
                raw_txt = self.zf.read(actual).decode("utf-8", errors="replace")
                for line in raw_txt.splitlines():
                    s = line.strip()
                    if not s or s.startswith("#") or s.startswith(";"):
                        continue
                    m = _MAP_QUOTED_RE.match(s) or _MAP_PLAIN_RE.match(s)
                    if not m:
                        continue
                    tid = int(m.group(1))
                    rel = m.group(2).strip().strip('"').replace("\\", "/").strip("/")
                    if rel:
                        self.kit_map[tid] = self.kit_root + rel + "/"
                break

        # Pre-index all files inside kit_root by folder prefix for O(1) lookup (FTEX + config.txt)
        self._kit_files_by_dir: dict[str, list[str]] = {}
        if self.kit_root:
            kr_low = self.kit_root.lower()
            for n in self._names:
                nl = n.lower()
                if nl.startswith(kr_low) and not n.endswith("/"):
                    parent = n.rsplit("/", 1)[0] + "/"
                    self._kit_files_by_dir.setdefault(parent.lower(), []).append(n)

    def read(self, inner: str) -> bytes | None:
        rel = (self.world_prefix + inner.lstrip("/").replace("\\", "/")).lower()
        actual = self._lower_map.get(rel)
        return self.zf.read(actual) if actual else None

    def read_crest(self, tid: int) -> bytes | None:
        for pat in CREST_PATTERNS:
            data = self.read("common/render/symbol/flag/" + (pat % tid))
            if data:
                return data
        return None

    def read_comp_logo(self, cid: int) -> bytes | None:
        for pat in COMP_LOGO_PATTERNS:
            data = self.read(COMP_LOGO_DIR + (pat % cid))
            if data:
                return data
        return None

    def get_league_logo(self, league_name: str) -> Image.Image | None:
        cid = self.league_comp_ids.get(league_name)
        if cid is None:
            return None
        data = None
        if self._zip_world is not None:
            data = self._zip_world.read_comp_logo(cid)
        elif self._gf is not None:
            data = self._gf.read_comp_logo(cid)
        if data:
            try:
                return Image.open(io.BytesIO(data)).convert("RGBA")
            except Exception:
                return None
        return None

    def get_raw_kit_files(self, tid: int) -> dict[str, dict[str, bytes]]:
        """Return raw lossless kit files per slot: {slot: {filename: raw_bytes}} (preserves BC7/DXT5, mips, fonts, config.txt)."""
        out: dict[str, dict[str, bytes]] = {}
        base_dir = self.kit_map.get(tid)
        if not base_dir:
            return out
        for slot in ("p1", "p2", "p3", "p4", "g1", "g2"):
            sdir = (base_dir + slot + "/").lower()
            files = self._kit_files_by_dir.get(sdir, [])
            if not files:
                continue
            slot_files: dict[str, bytes] = {}
            for f in sorted(files):
                fn = f.rsplit("/", 1)[-1]
                if fn.lower().endswith((".ftex", ".txt", ".ini")):
                    slot_files[fn] = self.zf.read(f)
            if slot_files:
                out[slot] = slot_files
        return out

    def get_kits(self, tid: int) -> dict[str, Image.Image]:
        out: dict[str, Image.Image] = {}
        base_dir = self.kit_map.get(tid)
        if not base_dir:
            return out
        for slot in ("p1", "p2", "p3", "p4", "g1", "g2"):
            sdir = (base_dir + slot + "/").lower()
            files = self._kit_files_by_dir.get(sdir, [])
            tex_cand = None
            for f in sorted(files):
                fn = f.rsplit("/", 1)[-1].lower()
                if not fn.endswith(".ftex"):
                    continue
                if any(s in fn for s in ("_back", "_chest", "_leg", "_name", "_srm", "_nrm", "_mask")):
                    continue
                tex_cand = f
                break
            if tex_cand:
                try:
                    out[slot] = ftex.to_image(self.zf.read(tex_cand)).convert("RGBA")
                except Exception:
                    pass
        return out


class StealSource:
    """Unified read-only source wrapper for WEPES (.ted/.png), FL/PES21 folder, unpacked pesdb, or World Pack .zip."""

    def __init__(self, kind: str, path: str):
        self.kind = kind  # "wepes" | "game" | "tables" | "zip_world"
        self.path = path
        self.teams: dict[int, SourceTeam] = {}
        self.leagues: list[str] = []
        self.league_comp_ids: dict[str, int] = {}
        self._wepes_files: WepesFiles | None = None
        self._gf: GameFiles | None = None
        self._kits: KitsManager | None = None
        self._zip_world: ZipWorldAdapter | None = None
        self._load()

    def _load(self) -> None:
        if self.kind == "wepes":
            wdb = WepesDatabase(self.path)
            self._wepes_files = WepesFiles(wdb)
            for tid, t in wdb.teams.items():
                plist = []
                for idx, (pid, num) in enumerate(wdb.squads.get(tid, [])):
                    p = wdb.players.get(pid)
                    if p is None:
                        continue
                    plist.append(SourcePlayer(
                        pid=p.id,
                        name=p.name,
                        shirt_name=p.shirt or p.name[:16].upper(),
                        pos=int(p.pos),
                        age=int(p.age),
                        height=int(p.height),
                        weight=int(p.weight),
                        nation=int(p.nation),
                        foot=int(p.foot),
                        weak_use=int(p.weak_use),
                        weak_acc=int(p.weak_acc),
                        form=int(p.form),
                        injury=int(p.injury),
                        style=int(p.style),
                        pos_ratings=[int(x) for x in p.pos_ratings],
                        abilities=[int(x) for x in p.abilities],
                        skills=[int(x) for x in p.skills],
                        shirt_num=int(num or (idx + 1)),
                        ovr=int(sum(sorted(p.abilities, reverse=True)[:8]) // 8) if p.abilities else 65,
                    ))
                self.teams[tid] = SourceTeam(
                    tid=tid,
                    name=t.name,
                    short_name=(t.name[:3].upper() if t.name else "CLB"),
                    league="WEPES Option File",
                    players=plist,
                )
        else:
            if self.kind == "zip_world":
                self._zip_world = ZipWorldAdapter(self.path)
                db = PesDatabase(self._zip_world)
            elif self.kind == "game":
                sider = os.path.join(self.path, "SiderAddons")
                self._gf = GameFiles(self.path, sider if os.path.isdir(sider) else "")
                db = PesDatabase(self._gf)
                self._kits = KitsManager(self._gf, sider_dir=sider if os.path.isdir(sider) else "")
            else:
                db = PesDatabase(self.path)
            # Map team -> primary league name & comp_id
            team_league: dict[int, str] = {}
            for cid, comp in db.competitions.items():
                if comp.is_league or comp.is_national_group:
                    lname = comp.display_name("en")
                    self.league_comp_ids.setdefault(lname, cid)
                    for tid in db.comp_teams.get(cid, []):
                        team_league.setdefault(tid, lname)
            for tid, t in db.teams.items():
                squad = db.order_squad_best_eleven(tid)
                plist = []
                for idx, a in enumerate(squad):
                    p = db.players.get(a.player_id)
                    if p is None:
                        continue
                    plist.append(SourcePlayer(
                        pid=p.player_id,
                        name=p.name,
                        shirt_name=p.shirt_name or p.name[:16].upper(),
                        pos=p.reg_pos,
                        age=p.age,
                        height=p.height,
                        weight=p.weight,
                        nation=p.nation,
                        foot=p.foot,
                        weak_use=p.weak_use,
                        weak_acc=p.weak_acc,
                        form=p.form,
                        injury=p.injury,
                        style=p.style,
                        pos_ratings=list(p.pos_ratings),
                        abilities=list(p.abilities),
                        skills=list(p.skills),
                        shirt_num=a.shirt_num or (idx + 1),
                        ovr=p.overall(),
                    ))
                self.teams[tid] = SourceTeam(
                    tid=tid,
                    name=t.name,
                    short_name=t.short_name,
                    league=team_league.get(tid, "Other Teams"),
                    players=plist,
                )
        self.leagues = sorted({t.league for t in self.teams.values()})

    def get_emblem(self, tid: int) -> Image.Image | None:
        if self._wepes_files is not None:
            return self._wepes_files.wepes_emblem(tid)
        if self._zip_world is not None:
            data = self._zip_world.read_crest(tid)
            if data:
                try:
                    return Image.open(io.BytesIO(data)).convert("RGBA")
                except Exception:
                    return None
        if self._gf is not None:
            data = self._gf.read_crest(tid)
            if data:
                try:
                    return ftex.load_any_image(data)
                except Exception:
                    return None
        return None

    def get_league_logo(self, league_name: str) -> Image.Image | None:
        cid = self.league_comp_ids.get(league_name)
        if cid is None:
            return None
        data = None
        if self._zip_world is not None:
            data = self._zip_world.read_comp_logo(cid)
        elif self._gf is not None:
            data = self._gf.read_comp_logo(cid)
        if data:
            try:
                return Image.open(io.BytesIO(data)).convert("RGBA")
            except Exception:
                return None
        return None

    def get_raw_kit_files(self, tid: int) -> dict[str, dict[str, bytes]]:
        if self._zip_world is not None:
            return self._zip_world.get_raw_kit_files(tid)
        return {}

    def get_kits(self, tid: int) -> dict[str, Image.Image]:
        """Return dict mapping slot ('p1','p2','p3','g1') -> PIL Image (RGBA)."""
        out: dict[str, Image.Image] = {}
        if self._zip_world is not None:
            return self._zip_world.get_kits(tid)
        if self._wepes_files is not None:
            w_kits = self._wepes_files.wepes_kits(tid)
            slot_map = {"1st": "p1", "2nd": "p2", "3rd": "p3", "GK1st": "g1", "GK2nd": "g2"}
            for kind, tex_path in w_kits.items():
                slot = slot_map.get(kind)
                if slot and tex_path:
                    img = self._wepes_files.wepes_texture(tex_path)
                    if img is not None:
                        out[slot] = img.convert("RGBA")
        elif self._kits is not None:
            for entry in self._kits.list_kits(tid):
                slot = entry.slot.lower()
                if slot in ("1st", "p1"):
                    slot = "p1"
                elif slot in ("2nd", "p2"):
                    slot = "p2"
                elif slot in ("3rd", "p3"):
                    slot = "p3"
                elif slot in ("gk1st", "g1"):
                    slot = "g1"
                else:
                    continue
                if slot not in out:
                    img = self._kits.load_image(entry)
                    if img is not None:
                        out[slot] = img.convert("RGBA")
        return out


@dataclass
class PlanRow:
    slot: int
    role: str
    src_player: SourcePlayer
    shirt_num: int
    target_pid: int | None
    action: str  # "keep" | "reuse" | "new"
    target_name: str = ""


@dataclass
class StealPlan:
    src_team: SourceTeam
    dst_tid: int
    dst_name: str
    rows: list[PlanRow] = field(default_factory=list)


def _index_target_players(db: PesDatabase) -> tuple[dict[str, list[int]], dict[str, list[int]], list[int]]:
    by_full: dict[str, list[int]] = {}
    by_sur: dict[str, list[int]] = {}
    assigned: set[int] = set()
    for squad in db.team_squads.values():
        for a in squad:
            assigned.add(a.player_id)
    for pid, p in db.players.items():
        fn = _norm(p.name)
        if fn:
            by_full.setdefault(fn, []).append(pid)
        sn = _surname(p.name)
        if sn:
            by_sur.setdefault(sn, []).append(pid)
    free_agents = [
        pid for pid, p in db.players.items()
        if pid not in assigned and pid > 100
    ]
    free_agents.sort(key=lambda pid: db.players[pid].overall())
    return by_full, by_sur, free_agents


def build_plan(
    src_team: SourceTeam,
    session: FLSession,
    dst_tid: int,
    keep_existing: bool = True,
    claimed_pids: set[int] | None = None,
) -> StealPlan:
    db = session.db
    dst_team = db.teams[dst_tid]
    by_full, by_sur, free_agents = _index_target_players(db)
    used: set[int] = set(claimed_pids or ())

    # Prefer matching players already in the destination squad first
    dst_squad_pids = {a.player_id for a in db.team_squads.get(dst_tid, [])}
    free_idx = 0

    def _pick_free() -> int | None:
        nonlocal free_idx
        while free_idx < len(free_agents):
            cand = free_agents[free_idx]
            free_idx += 1
            if cand not in used:
                used.add(cand)
                return cand
        return None

    def _match_existing(sp: SourcePlayer) -> int | None:
        if not keep_existing:
            return None
        cands = list(by_full.get(_norm(sp.name), []))
        if not cands:
            sn = _surname(sp.name)
            for pid in by_sur.get(sn, []):
                p = db.players[pid]
                if abs(p.age - sp.age) <= 3 and (p.nation == sp.nation or sp.nation == 0):
                    cands.append(pid)
        best_pid = None
        best_score = -1
        for pid in cands:
            if pid in used:
                continue
            p = db.players[pid]
            score = 0
            if _norm(p.name) == _norm(sp.name):
                score += 100
            if pid in dst_squad_pids:
                score += 40
            if p.nation == sp.nation:
                score += 20
            if p.reg_pos == sp.pos:
                score += 15
            if abs(p.age - sp.age) <= 2:
                score += 10
            if score > best_score:
                best_score = score
                best_pid = pid
        if best_pid is not None:
            used.add(best_pid)
        return best_pid

    formation = session.team_formation(dst_tid, 0)
    roles = [POS_NAMES[s.role] if 0 <= s.role < len(POS_NAMES) else "CMF" for s in formation]
    plan = StealPlan(src_team=src_team, dst_tid=dst_tid, dst_name=dst_team.name)

    used_nums: set[int] = set()
    for i, sp in enumerate(src_team.players[:40]):
        num = sp.shirt_num if (1 <= sp.shirt_num <= 99 and sp.shirt_num not in used_nums) else 0
        if not num:
            for cand_n in range(1, 100):
                if cand_n not in used_nums:
                    num = cand_n
                    break
        used_nums.add(num)

        mpid = _match_existing(sp)
        if mpid is not None:
            action = "keep"
            tname = f"{db.players[mpid].name} (ID {mpid})"
        else:
            mpid = _pick_free()
            action = "reuse" if mpid is not None else "new"
            tname = f"Free agent ID {mpid}" if mpid is not None else "New player record"

        role_lbl = roles[i] if i < len(roles) else (POS_NAMES[sp.pos] if 0 <= sp.pos < len(POS_NAMES) else "SUB")
        plan.rows.append(PlanRow(
            slot=i + 1,
            role=role_lbl,
            src_player=sp,
            shirt_num=num,
            target_pid=mpid,
            action=action,
            target_name=tname,
        ))
    return plan


def _apply_source_stats(prec: PlayerRecord, sp: SourcePlayer) -> None:
    prec.name = sp.name
    prec.shirt_name = sp.shirt_name or sp.name[:16].upper()
    prec.reg_pos = max(0, min(12, sp.pos))
    prec.age = max(15, min(60, sp.age))
    prec.height = max(145, min(215, sp.height))
    prec.weight = max(45, min(125, sp.weight))
    if sp.nation:
        prec.nation = sp.nation
    prec.foot = sp.foot & 1
    prec.weak_use = max(0, min(3, sp.weak_use))
    prec.weak_acc = max(0, min(3, sp.weak_acc))
    prec.form = max(0, min(7, sp.form))
    prec.injury = max(0, min(2, sp.injury))
    prec.style = max(0, min(31, sp.style))
    if len(sp.pos_ratings) == len(POS_BITS):
        prec.pos_ratings = [max(0, min(2, x)) for x in sp.pos_ratings]
    if len(sp.abilities) == len(ABIL_BITS):
        prec.abilities = [max(40, min(99, x)) for x in sp.abilities]
    if len(sp.skills) == len(SKILL_BITS):
        prec.skills = [1 if x else 0 for x in sp.skills]


def _ascii_safe(name: str, fallback: str = "team") -> str:
    """Convert team name to pure ASCII safe folder name (Windows LuaJIT kits.lua uses ANSI, not UTF-8)."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", s).strip("_")
    return s or fallback


def _write_kit_orders(team_dir: str) -> None:
    """Write order.ini and gk_order.ini required by Sider kits.lua (juce/zlac Kitserver)."""
    subs = [d for d in os.listdir(team_dir) if os.path.isdir(os.path.join(team_dir, d))]
    p_slots = sorted([d for d in subs if d.lower().startswith("p")])
    g_slots = sorted([d for d in subs if d.lower().startswith("g")])
    if p_slots:
        with open(os.path.join(team_dir, "order.ini"), "w", encoding="ascii") as fh:
            fh.write("\n".join(p_slots) + "\n")
    if g_slots:
        with open(os.path.join(team_dir, "gk_order.ini"), "w", encoding="ascii") as fh:
            fh.write("\n".join(g_slots) + "\n")


def _write_realuni_livecpk(
    session: FLSession,
    dst_tid: int,
    slot_tex_files: dict[str, dict[str, bytes]],
    template_tid: int = 101,
) -> list[str]:
    """Write native Fox Engine realUni.bin + Asset/.../*.ftex in livecpk\\FLOTPE so kits work in Edit Mode too."""
    written: list[str] = []
    slot_to_kind = {"p1": "1st", "p2": "2nd", "p3": "3rd", "p4": "4th", "g1": "GK1st", "g2": "GK2nd"}
    uni_dir = os.path.join(
        session.output_livecpk_dir, "common", "character0", "model", "character", "uniform", "team", str(dst_tid)
    )
    tex_dir = os.path.join(
        session.output_livecpk_dir, "Asset", "model", "character", "uniform", "texture", "#windx11"
    )
    os.makedirs(uni_dir, exist_ok=True)
    os.makedirs(tex_dir, exist_ok=True)

    # Read a 120-byte licensed template realUni.bin (e.g. Arsenal 101)
    tmpl_p1 = session.game_files.read(
        f"common/character0/model/character/uniform/team/{template_tid}/{template_tid}_DEF_1st_realUni.bin"
    )
    tmpl_g1 = session.game_files.read(
        f"common/character0/model/character/uniform/team/{template_tid}/{template_tid}_DEF_GK1st_realUni.bin"
    ) or tmpl_p1

    for slot, files in slot_tex_files.items():
        kind = slot_to_kind.get(slot.lower())
        if not kind:
            continue
        # Find main kit texture + optional _back/_chest/_leg/_name
        main_blob = back_blob = chest_blob = leg_blob = name_blob = None
        for fn, blob in files.items():
            fl = fn.lower()
            if not fl.endswith(".ftex"):
                continue
            if "_back" in fl:
                back_blob = blob
            elif "_chest" in fl:
                chest_blob = blob
            elif "_leg" in fl:
                leg_blob = blob
            elif "_name" in fl:
                name_blob = blob
            elif not any(x in fl for x in ("_srm", "_nrm", "_mask")):
                main_blob = blob
        if not main_blob:
            continue

        # Texture stem max 15 ASCII chars (16 B field with NUL)
        stem = f"u{dst_tid:05d}{slot.lower()}"[:10]
        def _put_tex(suf: str, blob: bytes | None) -> str:
            if not blob:
                return ""
            tname = f"{stem}{suf}"[:15]
            dst_t = os.path.join(tex_dir, f"{tname}.ftex")
            with open(dst_t, "wb") as fh:
                fh.write(blob)
            written.append(dst_t)
            return tname

        t_main = _put_tex("", main_blob)
        t_back = _put_tex("_b", back_blob)
        t_chest = _put_tex("_c", chest_blob)
        t_leg = _put_tex("_l", leg_blob)
        t_name = _put_tex("_n", name_blob)

        tmpl = tmpl_g1 if kind.startswith("GK") else tmpl_p1
        if tmpl and len(tmpl) >= 120:
            buf = bytearray(tmpl[:120])
            for off, txt in ((40, t_main), (56, t_back), (72, t_chest), (88, t_leg), (104, t_name)):
                if txt:
                    enc = txt.encode("ascii")[:15]
                    buf[off : off + 16] = enc + b"\x00" * (16 - len(enc))
            dst_u = os.path.join(uni_dir, f"{dst_tid}_DEF_{kind}_realUni.bin")
            with open(dst_u, "wb") as fh:
                fh.write(buf)
            written.append(dst_u)
    return written


def install_league_logo_livecpk(session: FLSession, dst_cid: int, logo_img: Image.Image) -> list[str]:
    """Install all 6 mandatory competition logo variants into SiderAddons\\livecpk\\FLOTPE\\...\\emblemLc\\."""
    logo_dir = os.path.join(session.output_livecpk_dir, "common", "render", "symbol", "emblemLc")
    os.makedirs(logo_dir, exist_ok=True)
    rgba = logo_img.convert("RGBA")
    written = []
    for suffix, size in (
        (f"emb_{dst_cid:04d}_l.png", (256, 256)),
        (f"emb_{dst_cid:04d}_ll.png", (512, 512)),
        (f"emb_{dst_cid:04d}_w_l.png", (256, 256)),
        (f"emb_{dst_cid:04d}_w_ll.png", (512, 512)),
        (f"emb_{dst_cid:04d}_b_l.png", (256, 256)),
        (f"emb_{dst_cid:04d}_b_ll.png", (512, 512)),
    ):
        dst = os.path.join(logo_dir, suffix)
        rgba.resize(size, Image.LANCZOS).save(dst, "PNG")
        written.append(dst)
    session.game_files.invalidate_comp_logo(dst_cid)
    if session.sider_dir:
        ensure_sider_livecpk_root(session.sider_dir, LIVECPK_ROOT_NAME)
    return written


def install_emblem_livecpk(session: FLSession, dst_tid: int, emblem_img: Image.Image) -> list[str]:
    """Install all 3 mandatory team crest sizes (_r_ll 512, _r_l 256, _r 128) into livecpk\\FLOTPE."""
    flag_dir = os.path.join(session.output_livecpk_dir, "common", "render", "symbol", "flag")
    os.makedirs(flag_dir, exist_ok=True)
    rgba = emblem_img.convert("RGBA")
    written = []
    for suffix, size in (
        (f"e_{dst_tid:06d}_r_ll.png", (512, 512)),
        (f"e_{dst_tid:06d}_r_l.png", (256, 256)),
        (f"e_{dst_tid:06d}_r.png", (128, 128)),
    ):
        dst = os.path.join(flag_dir, suffix)
        rgba.resize(size, Image.LANCZOS).save(dst, "PNG")
        written.append(dst)
    session.game_files.invalidate_crest(dst_tid)
    if session.sider_dir:
        ensure_sider_livecpk_root(session.sider_dir, LIVECPK_ROOT_NAME)
    return written


def install_raw_kits_sider(
    session: FLSession,
    dst_tid: int,
    team_name: str,
    raw_slots: dict[str, dict[str, bytes]],
) -> list[str]:
    """Install lossless raw FTEX + fonts + config.txt + order.ini/gk_order.ini + livecpk realUni.bin."""
    if not raw_slots:
        return []
    written = []
    if session.sider_dir:
        safe_team = _ascii_safe(team_name, f"team_{dst_tid}")
        rel_team = os.path.join("FLOTPE", f"{dst_tid}_{safe_team}")
        kits_root = os.path.join(session.sider_dir, "content", "kits")
        team_dir = os.path.join(kits_root, rel_team)
        os.makedirs(team_dir, exist_ok=True)

        for slot, files in raw_slots.items():
            slot_dir = os.path.join(team_dir, slot)
            os.makedirs(slot_dir, exist_ok=True)
            for fn, blob in files.items():
                dst = os.path.join(slot_dir, fn)
                with open(dst, "wb") as fh:
                    fh.write(blob)
                written.append(dst)
        _write_kit_orders(team_dir)

        map_path = os.path.join(kits_root, "map.txt")
        if os.path.isfile(map_path):
            backup.make_backup(map_path)
            with open(map_path, encoding="utf-8-sig", errors="replace") as fh:
                lines = fh.readlines()
        else:
            lines = []
        new_lines = []
        for line in lines:
            s = line.strip()
            if s and not s.startswith("#") and not s.startswith(";"):
                first = s.split(",", 1)[0].strip()
                if first.isdigit() and int(first) == dst_tid:
                    new_lines.append("# [FL:OTPE replaced] " + line)
                    continue
            new_lines.append(line)
        new_lines.append(f'{dst_tid}, "{rel_team}"\n')
        with open(map_path, "w", encoding="utf-8") as fh:
            fh.writelines(new_lines)
        session.kits.refresh_sider_map()

    # Also write native livecpk realUni.bin + FTEX textures so kits render in Edit Mode & without Kitserver
    written.extend(_write_realuni_livecpk(session, dst_tid, raw_slots))
    if session.sider_dir:
        ensure_sider_livecpk_root(session.sider_dir, LIVECPK_ROOT_NAME)
    return written


def install_kits_sider(session: FLSession, dst_tid: int, team_name: str, kits_map: dict[str, Image.Image]) -> list[str]:
    """Install 2048x2048 FTEX kits into SiderAddons\\content\\kits\\FLOTPE\\<tid>_<ascii> + order.ini + realUni.bin."""
    if not kits_map:
        return []
    raw_slots: dict[str, dict[str, bytes]] = {}
    for slot, img in kits_map.items():
        tex_name = f"u{dst_tid}{slot}"
        kit_rgba = img.convert("RGBA")
        if kit_rgba.size != (2048, 2048):
            kit_rgba = kit_rgba.resize((2048, 2048), Image.LANCZOS)
        cfg_txt = (
            f"ShortSleevesModel=1\nShirtModel=144\nCollar=1\nTightKit=0\n"
            f"Name=0\nNameShape=0\nNameY=13\nNameSize=9\n"
            f"BackNumberY=19\nBackNumberSize=25\n"
            f"KitFile={tex_name}\n"
        ).encode("utf-8")
        raw_slots[slot] = {f"{tex_name}.ftex": ftex.from_image(kit_rgba), "config.txt": cfg_txt}
    return install_raw_kits_sider(session, dst_tid, team_name, raw_slots)


def apply_plan(
    plan: StealPlan,
    source: StealSource,
    session: FLSession,
    update_existing_stats: bool = True,
    rename_team: bool = False,
    steal_emblem: bool = True,
    steal_kits: bool = True,
    save_now: bool = True,
) -> list[str]:
    """Apply a StealPlan to the active FLSession and optionally save immediately."""
    db = session.db
    dst_tid = plan.dst_tid
    dst_team = db.teams[dst_tid]
    log: list[str] = []

    if rename_team and plan.src_team.name:
        dst_team.name = plan.src_team.name
        if plan.src_team.short_name:
            dst_team.short_name = plan.src_team.short_name[:3].upper()
        session.mark_team_modified(dst_tid)
        log.append(f"Renamed team {dst_tid} -> {dst_team.name}")

    next_row_id = max((a.row_id for a in db.assignments), default=100000) + 1
    next_pid = max(db.players.keys(), default=200000) + 1
    template_raw = next(iter(db.players.values())).raw if db.players else bytes(312)

    new_squad: list[AssignmentRecord] = []
    kept = reused = created = 0

    for idx, row in enumerate(plan.rows):
        pid = row.target_pid
        if pid is None:
            pid = next_pid
            next_pid += 1
            raw = bytearray(template_raw)
            prec = PlayerRecord.from_bytes(bytes(raw))
            prec.player_id = pid
            db.players[pid] = prec
            _apply_source_stats(prec, row.src_player)
            session.mark_player_modified(pid)
            created += 1
        else:
            prec = db.players[pid]
            if row.action == "reuse" or update_existing_stats:
                _apply_source_stats(prec, row.src_player)
                session.mark_player_modified(pid)
            if row.action == "keep":
                kept += 1
            else:
                reused += 1

        # Remove player from any previous club (never touch national teams id < 100)
        for other_tid, other_sq in list(db.team_squads.items()):
            if other_tid == dst_tid or other_tid < 100:
                continue
            filtered = [a for a in other_sq if a.player_id != pid]
            if len(filtered) != len(other_sq):
                db.team_squads[other_tid] = filtered
                session.mark_squad_modified(other_tid)

        pack = ((idx & 63) << 10) | ((row.shirt_num - 1) & 1023)
        new_squad.append(AssignmentRecord(
            row_id=next_row_id,
            player_id=pid,
            team_id=dst_tid,
            pack=pack,
        ))
        next_row_id += 1

    db.team_squads[dst_tid] = new_squad
    # Rebuild flat assignments list for PesDatabase.save_tables()
    db.assignments = [a for sq in db.team_squads.values() for a in sq]
    session.mark_squad_modified(dst_tid)
    log.append(f"Squad applied ({len(new_squad)} players: {kept} kept, {reused} reused, {created} new).")

    if steal_emblem:
        emb = source.get_emblem(plan.src_team.tid)
        if emb is not None:
            files = install_emblem_livecpk(session, dst_tid, emb)
            log.append(f"Emblem installed ({len(files)} PNGs in livecpk\\FLOTPE).")
        else:
            log.append("Emblem not found in source.")

    if steal_kits:
        raw_kits = source.get_raw_kit_files(plan.src_team.tid)
        if raw_kits:
            files = install_raw_kits_sider(session, dst_tid, dst_team.name, raw_kits)
            log.append(f"Kits installed losslessly ({len(files)} file(s) in Sider content\\kits\\FLOTPE).")
        else:
            kmap = source.get_kits(plan.src_team.tid)
            if kmap:
                files = install_kits_sider(session, dst_tid, dst_team.name, kmap)
                log.append(f"Kits installed ({len(files)} FTEX in Sider content\\kits\\FLOTPE).")
            else:
                log.append("Kits not found in source.")

    if save_now:
        saved = session.save()
        log.append(f"Saved {len(saved)} file(s).")
    return log


CREATE_NEW_TEAM = -1
CREATE_NEW_LEAGUE = -1


def steal_whole_league(
    source: StealSource,
    session: FLSession,
    league_name: str,
    target_comp_id: int,
    mappings: list[tuple[SourceTeam, int]],
    *,
    new_league_name: str = "",
    rename_league: bool = True,
    steal_league_logo: bool = True,
    custom_league_logo: Image.Image | None = None,
    keep_existing: bool = True,
    update_existing_stats: bool = True,
    rename_teams: bool = True,
    steal_emblems: bool = True,
    steal_kits: bool = True,
    save_now: bool = True,
) -> list[str]:
    """Replace an existing FL 2027 league (or create a brand-new league) with a source league."""
    db = session.db
    logs: list[str] = []
    final_name = (new_league_name or league_name).strip()

    # 1. Create or rename target FL 2027 league
    template_tid = next(iter(db.teams.keys()))
    if target_comp_id == CREATE_NEW_LEAGUE:
        template_cid = next((cid for cid, c in db.competitions.items() if c.is_league and db.comp_teams.get(cid)), 17)
        new_comp = db.create_new_league(
            name=final_name,
            template_comp_id=template_cid,
            initial_team_ids=[],
        )
        dst_cid = new_comp.id
        logs.append(f"Created new FL 2027 league '{final_name}' (ID {dst_cid}).")
    else:
        dst_cid = target_comp_id
        if rename_league and final_name:
            db.rename_competition(dst_cid, final_name)
            logs.append(f"Renamed FL 2027 league ID {dst_cid} -> '{final_name}'.")
        comp_tids = db.comp_teams.get(dst_cid, [])
        if comp_tids:
            template_tid = comp_tids[0]

    # 2. League logo
    if steal_league_logo:
        logo = custom_league_logo or source.get_league_logo(league_name)
        if logo is not None:
            lfiles = install_league_logo_livecpk(session, dst_cid, logo)
            logs.append(f"League logo installed ({len(lfiles)} PNGs in livecpk\\FLOTPE\\...\\emblemLc).")
        else:
            logs.append("League logo not found in source (skipped).")

    # 3. Steal each mapped club (creating new clubs if mapped to CREATE_NEW_TEAM or creating a new league)
    claimed: set[int] = set()
    for st, mapped_tid in mappings:
        if target_comp_id == CREATE_NEW_LEAGUE or mapped_tid == CREATE_NEW_TEAM:
            new_t = db.create_new_team(
                source_tid=template_tid,
                name=st.name,
                short_name=(st.short_name or st.name[:3]).upper(),
                target_comp_id=dst_cid,
            )
            dst_tid = new_t.id
            session.mark_team_modified(dst_tid)
            logs.append(f"Created club '{st.name}' (ID {dst_tid}) in league {dst_cid}.")
        else:
            dst_tid = mapped_tid
            if dst_cid > 0 and dst_tid not in db.comp_teams.get(dst_cid, []):
                db.add_team_to_comp(dst_tid, dst_cid, remove_from_other_league=True)

        plan = build_plan(st, session, dst_tid, keep_existing=keep_existing, claimed_pids=claimed)
        for row in plan.rows:
            if row.target_pid is not None:
                claimed.add(row.target_pid)
        res = apply_plan(
            plan,
            source,
            session,
            update_existing_stats=update_existing_stats,
            rename_team=rename_teams,
            steal_emblem=steal_emblems,
            steal_kits=steal_kits,
            save_now=False,
        )
        logs.append(f"=== {st.name} -> {dst_tid} ===")
        logs.extend(res)

    if save_now:
        saved = session.save()
        logs.append(f"Whole league complete. Saved {len(saved)} file(s).")
    return logs


def detect_source_kind(folder: str) -> str:
    if has_teds(folder):
        return "wepes"
    if os.path.isfile(os.path.join(folder, "Team.bin")) and os.path.isfile(os.path.join(folder, "Player.bin")):
        return "tables"
    return "game"
