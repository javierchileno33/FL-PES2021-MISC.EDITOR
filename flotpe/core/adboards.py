"""Adboards (LED boards / 'bill') discovery, config.xml parsing and safe livecpk merging.

Reads available adboard patterns from Sider `cpk.root` folders and `Data/dt90_x64.cpk`,
parses `common/bg/model/bg/bill/config/config.xml` (which uses `//` comments and
`<condition ... />` lines), and writes user overrides to
`SiderAddons/livecpk/FLOTPE/common/bg/model/bg/bill/config/config.xml` without touching
the game's CPKs or any installed adboard pack.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import re
import shutil
import struct
import subprocess
import tempfile

from . import backup
from .cpk import Cpk
from .session import BACKUP_DIR, LIVECPK_ROOT_NAME, ensure_sider_livecpk_root

BILL_REL = "common/bg/model/bg/bill"
CONFIG_REL = f"{BILL_REL}/config/config.xml"
BEGIN_MARK = "// FLOTPE begin"
END_MARK = "// FLOTPE end"
INHERITED_BEGIN = "// FLOTPE inherited begin"
INHERITED_END = "// FLOTPE inherited end"
GENERIC_PREFIX = "// FLOTPE generic:"

_COND_RE = re.compile(r"<condition\s[^>]*?/>")
_ATTR_RE = re.compile(r'(\w+)="([^"]*)"')
_MOVIE_RE = re.compile(r'<movie\s+path="([^"]*)"')
_SAFE_PAT_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")


@dataclass(frozen=True)
class AbCond:
    compeid: int
    hometeamid: int
    pattern: str


@dataclass
class AbPattern:
    name: str
    source: str  # "game" | "pack" | "kitlab"
    root: str = ""  # filesystem livecpk root, or "" if inside dt90_x64.cpk
    conds: list[AbCond] = field(default_factory=list)


@dataclass
class AdboardData:
    patterns: dict[str, AbPattern]
    base_config: str
    base_comps: dict[int, str]
    base_teams: dict[int, str]
    own_comps: dict[int, str]
    own_teams: dict[int, str]
    generic_teams: set[int]
    config_source: str  # label of where base_config came from

    def effective_comp(self, comp_id: int) -> str:
        return self.own_comps.get(comp_id) or self.base_comps.get(comp_id, "")

    def effective_team(self, team_id: int) -> str:
        if team_id in self.own_teams:
            return self.own_teams[team_id]
        if team_id in self.generic_teams:
            return ""
        return self.base_teams.get(team_id, "")


def read_sider_roots(sider_dir: str) -> list[str]:
    """Return active `cpk.root` directories from `sider.ini`, in priority order."""
    if not sider_dir:
        return []
    ini = os.path.join(sider_dir, "sider.ini")
    if not os.path.isfile(ini):
        return []
    roots: list[str] = []
    seen: set[str] = set()
    try:
        with open(ini, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                s = line.strip()
                if not s or s.startswith(";"):
                    continue
                if not s.lower().startswith("cpk.root"):
                    continue
                if "=" not in s:
                    continue
                val = s.split("=", 1)[1].strip()
                if ";" in val:
                    val = val.split(";", 1)[0].strip()
                val = val.strip('"').strip("'")
                if not val:
                    continue
                p = val if os.path.isabs(val) else os.path.normpath(os.path.join(sider_dir, val))
                key = os.path.normcase(p)
                if key not in seen and os.path.isdir(p):
                    seen.add(key)
                    roots.append(p)
    except OSError:
        pass
    return roots


def parse_config(xml_text: str) -> list[AbCond]:
    """Parse `<condition ... />` entries in file order, ignoring `//` and `###` comment lines."""
    out: list[AbCond] = []
    for line in xml_text.splitlines():
        s = line.lstrip()
        if s.startswith("//") or s.startswith("###"):
            continue
        for m in _COND_RE.finditer(s):
            attrs = dict(_ATTR_RE.findall(m.group(0)))
            pat = attrs.get("pattern")
            if not pat:
                continue
            try:
                cid = int(attrs.get("compeid", "-1"))
            except ValueError:
                cid = -1
            try:
                tid = int(attrs.get("hometeamid", "-1"))
            except ValueError:
                tid = -1
            out.append(AbCond(compeid=cid, hometeamid=tid, pattern=pat))
    return out


def strip_own_blocks(xml_text: str) -> str:
    """Remove any previous `// FLOTPE begin` ... `// FLOTPE end` blocks."""
    out: list[str] = []
    inside = False
    for line in xml_text.splitlines(keepends=True):
        s = line.strip()
        if s == BEGIN_MARK:
            inside = True
            continue
        if s == END_MARK:
            inside = False
            continue
        if not inside:
            out.append(line)
    return "".join(out)


def parse_own_block(xml_text: str) -> tuple[dict[int, str], dict[int, str], set[int]]:
    """Read our own overrides (comps, teams, generic_teams) from the first FLOTPE block."""
    comps: dict[int, str] = {}
    teams: dict[int, str] = {}
    generic: set[int] = set()
    inside = False
    inherited = False
    for line in xml_text.splitlines():
        s = line.strip()
        if s == BEGIN_MARK:
            inside = True
            continue
        if s == END_MARK:
            break
        if not inside:
            continue
        if s == INHERITED_BEGIN:
            inherited = True
            continue
        if s == INHERITED_END:
            inherited = False
            continue
        if inherited:
            continue
        if s.startswith(GENERIC_PREFIX):
            raw = s[len(GENERIC_PREFIX):].strip()
            for tok in raw.split(","):
                tok = tok.strip()
                if tok.isdigit():
                    generic.add(int(tok))
            continue
        for c in parse_config(line):
            if c.hometeamid >= 0:
                teams[c.hometeamid] = c.pattern
            elif c.compeid >= 0:
                comps[c.compeid] = c.pattern
    return comps, teams, generic


def _cond_line(c: AbCond) -> str:
    excl = 0 if c.hometeamid >= 0 else -1
    return (
        f'  <condition stid="-1" compeid="{c.compeid}" hometeamid="{c.hometeamid}" '
        f'teamexclusion="{excl}" language="-1" region="-1" title="-1" pattern="{c.pattern}" />'
    )


def merge_config(base_xml: str, rules: list[AbCond], generic_teams: set[int] | None = None) -> str:
    """Insert our rules both first and last inside `<bill>...</bill>`, keeping club > comp priority."""
    generic = set(generic_teams or ())
    clean_base = strip_own_blocks(base_xml)

    # Filter out base rules for clubs explicitly reset back to their competition's adboard
    filtered_lines: list[str] = []
    base_club_lines: list[str] = []
    ours_teams = {r.hometeamid for r in rules if r.hometeamid >= 0}
    for line in clean_base.splitlines(keepends=True):
        conds = parse_config(line)
        club_id = conds[0].hometeamid if conds and conds[0].hometeamid >= 0 else None
        if club_id is not None and club_id in generic:
            continue
        filtered_lines.append(line)
        if club_id is not None and club_id not in ours_teams:
            base_club_lines.append(line.rstrip("\r\n"))

    base = "".join(filtered_lines)
    clubs = [_cond_line(r) for r in rules if r.hometeamid >= 0]
    comps = [_cond_line(r) for r in rules if r.hometeamid < 0]

    # When we override a competition, preserve existing base club rules on the club side
    clubs_top = list(clubs)
    clubs_bot = list(clubs)
    if comps and base_club_lines:
        inherited_wrap = [INHERITED_BEGIN, *base_club_lines, INHERITED_END]
        clubs_top.extend(inherited_wrap)
        clubs_bot.extend(inherited_wrap)

    gen_line = [f"{GENERIC_PREFIX} {','.join(str(t) for t in sorted(generic))}"] if generic else []

    def make_block(first: list[str], second: list[str], include_gen: bool) -> str:
        parts = [BEGIN_MARK]
        if include_gen:
            parts.extend(gen_line)
        parts.extend(first)
        parts.extend(second)
        parts.append(END_MARK)
        return "\r\n".join(parts)

    open_idx = base.find("<bill>")
    close_idx = base.rfind("</bill>")
    if open_idx < 0 or close_idx < 0 or close_idx < open_idx:
        raise ValueError("config.xml is missing <bill>...</bill>")
    open_end = open_idx + len("<bill>")
    mid = base[open_end:close_idx].rstrip()
    top_block = make_block(clubs_top, comps, include_gen=True)
    bot_block = make_block(comps, clubs_bot, include_gen=False)
    return f"{base[:open_end]}\r\n{top_block}{mid}\r\n{bot_block}\r\n{base[close_idx:]}"


def _open_dt90(game_dir: str) -> Cpk | None:
    if not game_dir:
        return None
    p = os.path.join(game_dir, "Data", "dt90_x64.cpk")
    if not os.path.isfile(p):
        return None
    try:
        return Cpk(p)
    except Exception:
        return None


def _is_own_root(root: str, own_root_name: str) -> bool:
    return os.path.basename(os.path.normpath(root)).lower() == own_root_name.lower()


def load_adboards(game_dir: str, sider_dir: str, own_root_name: str = LIVECPK_ROOT_NAME) -> AdboardData:
    """Discover all adboard patterns and current assignments from Sider livecpk + dt90_x64.cpk."""
    roots = read_sider_roots(sider_dir)
    other_roots = [r for r in roots if not _is_own_root(r, own_root_name)]
    own_root = os.path.join(sider_dir, "livecpk", own_root_name) if sider_dir else ""
    dt90 = _open_dt90(game_dir)

    patterns: dict[str, AbPattern] = {}
    if dt90 is not None:
        prefix = f"{BILL_REL}/"
        for k in dt90.files:
            if k.startswith(prefix) and k.lower().endswith(".usm"):
                rest = k[len(prefix):]
                if "/" in rest:
                    name = rest.split("/", 1)[0]
                    if name and name.lower() != "config":
                        patterns[name] = AbPattern(name=name, source="game", root="")

    # Scan livecpk roots in reverse priority so higher-priority roots win on source/root
    for r in reversed(roots):
        bill_dir = os.path.join(r, *BILL_REL.split("/"))
        if not os.path.isdir(bill_dir):
            continue
        is_kitlab = os.path.basename(os.path.normpath(r)).lower() == "kitcreator"
        try:
            entries = os.listdir(bill_dir)
        except OSError:
            continue
        for name in entries:
            if name.lower() == "config":
                continue
            pdir = os.path.join(bill_dir, name)
            if not os.path.isdir(pdir):
                continue
            if os.path.isdir(os.path.join(pdir, "movie")) or os.path.isfile(os.path.join(pdir, f"{name}_df.xml")):
                src = "kitlab" if (is_kitlab or name.startswith("kc_")) else "pack"
                patterns[name] = AbPattern(name=name, source=src, root=r)

    # Read base config (highest-priority root excluding our own FLOTPE root, else dt90_x64.cpk)
    base_config = ""
    config_source = ""
    for r in other_roots:
        cfg_p = os.path.join(r, *CONFIG_REL.split("/"))
        if os.path.isfile(cfg_p):
            try:
                base_config = open(cfg_p, "rb").read().decode("utf-8", errors="replace")
                config_source = os.path.basename(r)
                break
            except OSError:
                pass
    if not base_config and dt90 is not None:
        try:
            raw = dt90.read(CONFIG_REL)
            base_config = raw.decode("utf-8", errors="replace")
            config_source = "Data\\dt90_x64.cpk"
        except Exception:
            pass

    base_conds = parse_config(base_config)
    base_comps: dict[int, str] = {}
    base_teams: dict[int, str] = {}
    by_pat: dict[str, list[AbCond]] = {}
    for c in base_conds:
        if c.hometeamid >= 0:
            base_teams[c.hometeamid] = c.pattern
        elif c.compeid >= 0:
            base_comps[c.compeid] = c.pattern
        by_pat.setdefault(c.pattern.lower(), []).append(c)

    for p in patterns.values():
        p.conds = by_pat.get(p.name.lower(), [])

    own_comps: dict[int, str] = {}
    own_teams: dict[int, str] = {}
    generic_teams: set[int] = set()
    if own_root:
        own_cfg_p = os.path.join(own_root, *CONFIG_REL.split("/"))
        if os.path.isfile(own_cfg_p):
            try:
                own_xml = open(own_cfg_p, "rb").read().decode("utf-8", errors="replace")
                own_comps, own_teams, generic_teams = parse_own_block(own_xml)
            except OSError:
                pass

    return AdboardData(
        patterns=dict(sorted(patterns.items(), key=lambda kv: kv[0].lower())),
        base_config=base_config,
        base_comps=base_comps,
        base_teams=base_teams,
        own_comps=own_comps,
        own_teams=own_teams,
        generic_teams=generic_teams,
        config_source=config_source,
    )


def save_adboards(
    sider_dir: str,
    data: AdboardData,
    own_root_name: str = LIVECPK_ROOT_NAME,
    backup_root: str | None = BACKUP_DIR,
) -> str:
    """Write or remove `livecpk/<own_root_name>/common/bg/model/bg/bill/config/config.xml`."""
    if not sider_dir:
        raise ValueError("Sider folder not found for this game.")
    out_path = os.path.join(sider_dir, "livecpk", own_root_name, *CONFIG_REL.split("/"))

    rules: list[AbCond] = []
    for cid, pat in sorted(data.own_comps.items()):
        if not _SAFE_PAT_RE.match(pat):
            raise ValueError(f"Invalid adboard pattern name: {pat!r}")
        rules.append(AbCond(compeid=cid, hometeamid=-1, pattern=pat))
    for tid, pat in sorted(data.own_teams.items()):
        if not _SAFE_PAT_RE.match(pat):
            raise ValueError(f"Invalid adboard pattern name: {pat!r}")
        rules.append(AbCond(compeid=-1, hometeamid=tid, pattern=pat))

    if not rules and not data.generic_teams:
        if os.path.isfile(out_path):
            if backup_root:
                backup.backup_file(out_path, backup_root, label="adboards")
            os.remove(out_path)
        return ""

    if not data.base_config:
        raise ValueError("Base adboard config.xml was not found (neither in Sider packs nor Data\\dt90_x64.cpk).")

    merged = merge_config(data.base_config, rules, data.generic_teams)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    if os.path.isfile(out_path) and backup_root:
        backup.backup_file(out_path, backup_root, label="adboards")
    with open(out_path, "wb") as fh:
        fh.write(merged.encode("utf-8"))
    ensure_sider_livecpk_root(sider_dir, own_root_name, backup_root=backup_root)
    return out_path


# --- Optional USM preview (first video frame via @SFV demux + ffmpeg if present)

def find_ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    appdata = os.environ.get("APPDATA", "")
    candidates = [
        os.path.join(appdata, "FLKitGenerator", "kitlab", "KitCreatorData", "ffmpeg.exe"),
        os.path.join(appdata, "FLKitGenerator", "kitlab", "KitCreatorData", "ffmpeg", "ffmpeg.exe"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def demux_usm_video(data: bytes) -> bytes:
    """Extract raw MPEG-1 video elementary stream from CRI USM `@SFV` chunks."""
    out = bytearray()
    pos, n = 0, len(data)
    while pos + 32 <= n:
        magic = data[pos:pos + 4]
        if magic not in (b"CRID", b"@SFV", b"@SFA", b"@SBT", b"@CUE", b"@ALP", b"@UTF"):
            break
        chunk_size = struct.unpack_from(">I", data, pos + 4)[0]
        if chunk_size < 24 or pos + 8 + chunk_size > n:
            break
        if magic == b"@SFV":
            data_off = struct.unpack_from(">H", data, pos + 8)[0]
            pad_size = struct.unpack_from(">H", data, pos + 10)[0]
            data_type = data[pos + 15]
            if data_type == 0:  # stream payload (not header/metadata)
                start = pos + 8 + data_off
                end = pos + 8 + chunk_size - pad_size
                if start < end:
                    out.extend(data[start:end])
        pos += 8 + chunk_size
    return bytes(out)


def _read_pattern_movie_head(game_dir: str, sider_dir: str, pattern: str, max_bytes: int = 4 << 20) -> bytes | None:
    roots = read_sider_roots(sider_dir)
    dt90 = _open_dt90(game_dir)
    xml_rel = f"{BILL_REL}/{pattern}/{pattern}_df.xml"
    xml_bytes = None
    for r in roots:
        p = os.path.join(r, *xml_rel.split("/"))
        if os.path.isfile(p):
            try:
                xml_bytes = open(p, "rb").read()
                break
            except OSError:
                pass
    if xml_bytes is None and dt90 is not None:
        try:
            xml_bytes = dt90.read(xml_rel)
        except Exception:
            pass

    usm_rel = ""
    if xml_bytes:
        m = _MOVIE_RE.search(xml_bytes.decode("utf-8", errors="replace"))
        if m:
            rel = m.group(1).lstrip("./").replace("\\", "/")
            usm_rel = f"{BILL_REL}/{pattern}/{rel}"

    # Fallback: first .usm in movie/ folder
    for r in roots:
        if usm_rel:
            p = os.path.join(r, *usm_rel.split("/"))
            if os.path.isfile(p):
                with open(p, "rb") as fh:
                    return fh.read(max_bytes)
        mdir = os.path.join(r, *BILL_REL.split("/"), pattern, "movie")
        if os.path.isdir(mdir):
            for fn in os.listdir(mdir):
                if fn.lower().endswith(".usm"):
                    with open(os.path.join(mdir, fn), "rb") as fh:
                        return fh.read(max_bytes)

    if dt90 is not None and usm_rel and usm_rel in dt90.files:
        try:
            return dt90.read(usm_rel)[:max_bytes]
        except Exception:
            pass
    return None


def extract_preview_png(game_dir: str, sider_dir: str, pattern: str, cache_dir: str) -> str | None:
    """Render and cache the first frame of a pattern's USM video as PNG (requires ffmpeg)."""
    ff = find_ffmpeg()
    if not ff:
        return None
    os.makedirs(cache_dir, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_.\-]", "_", pattern)
    out_png = os.path.join(cache_dir, f"ab_{safe}.png")
    if os.path.isfile(out_png):
        return out_png
    head = _read_pattern_movie_head(game_dir, sider_dir, pattern)
    if not head:
        return None
    m1v = demux_usm_video(head)
    if not m1v:
        return None
    fd, tmp_m1v = tempfile.mkstemp(suffix=".m1v", dir=cache_dir)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(m1v)
        kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000
        res = subprocess.run(
            [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", tmp_m1v, "-frames:v", "1", out_png],
            **kwargs,
        )
        return out_png if res.returncode == 0 and os.path.isfile(out_png) else None
    finally:
        try:
            os.remove(tmp_m1v)
        except OSError:
            pass
