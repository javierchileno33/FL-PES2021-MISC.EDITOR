"""Adboards (LED boards / 'bill') discovery, config.xml parsing, USM preview/muxing and custom injector.

Reads available adboard patterns from Sider `cpk.root` folders and `Data/dt90_x64.cpk`,
parses `common/bg/model/bg/bill/config/config.xml` (which uses `//` comments and
`<condition ... />` lines), decodes/encodes CRI USM MPEG-1 videos in memory via PyAV,
and writes user overrides + custom patterns to `SiderAddons/livecpk/FLOTPE/...` without
touching the game's CPKs or any installed adboard pack.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import io
import os
import re
import struct

from PIL import Image

from . import backup
from .cpk import Cpk
from .session import BACKUP_DIR, LIVECPK_ROOT_NAME, ensure_sider_livecpk_root

BILL_REL = "common/bg/model/bg/bill"
MODELS_REL = "Asset/model/bg/common/bill"
HIT_REL = "common/render/model/bg/hit/bill"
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
    source: str  # "game" | "pack" | "kitlab" | "custom"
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
                if not s.lower().startswith("cpk.root") or "=" not in s:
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

    scan_roots = list(reversed(roots))
    if own_root and os.path.isdir(own_root) and all(os.path.normcase(r) != os.path.normcase(own_root) for r in scan_roots):
        scan_roots.append(own_root)

    for r in scan_roots:
        bill_dir = os.path.join(r, *BILL_REL.split("/"))
        if not os.path.isdir(bill_dir):
            continue
        rname = os.path.basename(os.path.normpath(r)).lower()
        is_kitlab = rname == "kitcreator"
        is_own = rname == own_root_name.lower()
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
                if is_own:
                    src = "custom"
                elif is_kitlab or name.startswith("kc_"):
                    src = "kitlab"
                else:
                    src = "pack"
                patterns[name] = AbPattern(name=name, source=src, root=r)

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


# ==============================================================================
# CRI USM parsing, demuxing, muxing & PyAV video codec (no external ffmpeg)
# ==============================================================================

@dataclass
class _UsmChunk:
    sig: bytes
    typ: int
    raw: bytes
    payload: bytes


def _usm_chunks(data: bytes) -> list[_UsmChunk]:
    out: list[_UsmChunk] = []
    pos, n = 0, len(data)
    while pos + 32 <= n:
        sig = data[pos:pos + 4]
        size = struct.unpack_from(">I", data, pos + 4)[0]
        off = data[pos + 9]
        pad = struct.unpack_from(">H", data, pos + 10)[0]
        if size < off + pad or pos + 8 + size > n:
            break
        raw = data[pos:pos + 8 + size]
        payload = data[pos + 8 + off:pos + 8 + size - pad]
        out.append(_UsmChunk(sig=sig, typ=data[pos + 15] & 3, raw=raw, payload=payload))
        pos += 8 + size
    return out


def demux_usm_video(data: bytes) -> bytes:
    """Extract raw MPEG-1 video elementary stream from CRI USM `@SFV` payload chunks."""
    out = bytearray()
    for c in _usm_chunks(data):
        if c.sig == b"@SFV" and c.typ == 0:
            out.extend(c.payload)
    return bytes(out)


class _UtfTable:
    """Editable in-place CRI `@UTF` table (used inside CRID / @SFV headers & seek tables)."""

    def __init__(self, body: bytearray):
        self.body = body

    @classmethod
    def parse(cls, payload: bytes) -> "_UtfTable":
        if len(payload) < 32 or payload[:4] != b"@UTF":
            raise ValueError("Invalid @UTF table in USM")
        n = struct.unpack_from(">I", payload, 4)[0]
        if 8 + n > len(payload):
            raise ValueError("Truncated @UTF table in USM")
        return cls(bytearray(payload[8:8 + n]))

    def to_bytes(self) -> bytes:
        return b"@UTF" + struct.pack(">I", len(self.body)) + bytes(self.body)

    def _cell(self, row: int, name: str) -> tuple[int, int]:
        t = self.body
        rows_off, str_off = struct.unpack_from(">II", t, 0)
        ncols, row_len = struct.unpack_from(">HH", t, 16)
        p, in_row = 24, 0
        target = name.encode("ascii")
        for _ in range(ncols):
            flag = t[p]
            at = str_off + struct.unpack_from(">I", t, p + 1)[0]
            end = t.index(0, at)
            col = bytes(t[at:end])
            p += 5
            low = flag & 0x0F
            w = 1 if low in (0, 1) else (2 if low in (2, 3) else (8 if low in (6, 7, 0xB) else 4))
            hi = flag & 0xF0
            if hi == 0x30:
                if col == target:
                    return p, w
                p += w
            elif hi == 0x50:
                if col == target:
                    return rows_off + row * row_len + in_row, w
                in_row += w
        raise KeyError(f"Column {name!r} missing in @UTF table")

    def get(self, row: int, name: str) -> int:
        o, w = self._cell(row, name)
        return int.from_bytes(self.body[o:o + w], "big")

    def set(self, row: int, name: str, val: int) -> None:
        o, w = self._cell(row, name)
        self.body[o:o + w] = int(val).to_bytes(w, "big")

    def resize(self, n: int) -> None:
        t = self.body
        rows_off, str_off, data_off = struct.unpack_from(">III", t, 0)
        row_len = struct.unpack_from(">H", t, 18)[0]
        old_nrows = struct.unpack_from(">I", t, 20)[0]
        first = bytes(t[rows_off:rows_off + row_len])
        old_rows = old_nrows * row_len
        body = bytearray(t[:rows_off])
        for _ in range(n):
            body.extend(first)
        new_str = len(body)
        body.extend(t[str_off:])
        while (len(body) + 8) % 8 != 0:
            body.append(0)
        struct.pack_into(">I", body, 4, new_str)
        struct.pack_into(">I", body, 8, data_off + new_str - rows_off - old_rows)
        struct.pack_into(">I", body, 20, n)
        self.body = body


def usm_info(data: bytes) -> tuple[int, int, int]:
    """Return `(width, height, total_frames)` from a USM file's `@SFV` header chunk."""
    for c in _usm_chunks(data):
        if c.sig == b"@SFV" and c.typ == 1:
            t = _UtfTable.parse(c.payload)
            return t.get(0, "width"), t.get(0, "height"), t.get(0, "total_frames")
    raise ValueError("USM missing @SFV video header")


def _wrap_usm_chunk(like_raw: bytes, payload: bytes) -> bytearray:
    pad = (32 - (32 + len(payload)) % 32) % 32
    out = bytearray(like_raw[:32])
    struct.pack_into(">I", out, 4, 24 + len(payload) + pad)
    out[9] = 24
    struct.pack_into(">H", out, 10, pad)
    out.extend(payload)
    out.extend(b"\x00" * pad)
    return out


def _split_m1v_frames(m1v: bytes) -> list[tuple[int, int, bool]]:
    """Split an MPEG-1 elementary stream into `(start, end, is_gop_start)` per picture."""
    out: list[tuple[int, int, bool]] = []
    start = 0
    pic = False
    key = False
    pos = 0
    n = len(m1v)
    while True:
        idx = m1v.find(b"\x00\x00\x01", pos)
        if idx < 0 or idx + 3 >= n:
            break
        code = m1v[idx + 3]
        pos = idx + 3
        if code not in (0x00, 0xB3, 0xB8):
            continue
        if pic:
            out.append((start, idx, key))
            start = idx
            pic = False
            key = False
        if code == 0x00:
            pic = True
        else:
            key = True
    if pic:
        out.append((start, n, key))
    return out


def usm_mux(template_head: bytes, template_tail: bytes, m1v: bytes, width: int, height: int) -> bytes:
    """Mux a 30 fps MPEG-1 elementary stream into a valid CRI USM using a base USM shell."""
    # Combine head chunks before the video end marker with the final @SFV end chunk from tail
    tail_idx = template_tail.rfind(b"@SFV")
    if tail_idx < 0:
        raise ValueError("Template USM missing final @SFV end marker")
    chunks = _usm_chunks(template_head)
    shell = bytearray()
    seen_video = False
    for c in chunks:
        if c.sig == b"@SFV" and c.typ == 0:
            seen_video = True
        if seen_video and c.typ == 2:
            break
        shell.extend(c.raw)
    shell.extend(template_tail[tail_idx:])

    c_list = _usm_chunks(bytes(shell))
    crid = next((c for c in c_list if c.sig == b"CRID" and c.typ == 1), None)
    head = next((c for c in c_list if c.sig == b"@SFV" and c.typ == 1), None)
    seek = next((c for c in c_list if c.sig == b"@SFV" and c.typ == 3), None)
    video = next((c for c in c_list if c.sig == b"@SFV" and c.typ == 0), None)
    ends = [c for c in c_list if c.sig == b"@SFV" and c.typ == 2]
    if not (crid and head and seek and video) or len(ends) != 3:
        raise ValueError("Template USM structure is incomplete")

    fr = _split_m1v_frames(m1v)
    if not fr:
        raise ValueError("Encoded MPEG-1 stream has no frames")

    body: list[bytes] = []
    for i, (a, b, _k) in enumerate(fr):
        k = _wrap_usm_chunk(video.raw, m1v[a:b])
        struct.pack_into(">I", k, 16, (i * 999) // 10)
        body.append(bytes(k))

    max_chunk = max(len(k) for k in body)
    max_frame = max(b - a for a, b, _ in fr)
    keys = [i for i, (_, _, k) in enumerate(fr) if k] or [0]

    table = _UtfTable.parse(seek.payload)
    table.resize(len(keys))
    seek_chunk_len = len(_wrap_usm_chunk(seek.raw, table.to_bytes()))

    start = len(crid.raw) + len(head.raw) + len(ends[0].raw) + seek_chunk_len + len(ends[1].raw)
    at: list[int] = []
    pos = start
    for k in body:
        at.append(pos)
        pos += len(k)
    for row, fi in enumerate(keys):
        table.set(row, "ofs_byte", at[fi])
        table.set(row, "ofs_frmid", fi)

    total = pos + len(ends[2].raw)
    avbps = (len(m1v) * 8 * 30000) // (1001 * len(fr))

    def patch(ch: _UsmChunk, tbl: _UtfTable) -> bytes:
        v = bytearray(ch.raw)
        off = 8 + v[9]
        b = tbl.to_bytes()
        v[off:off + len(b)] = b
        return bytes(v)

    dir_tbl = _UtfTable.parse(crid.payload)
    dir_tbl.set(0, "filesize", total)
    dir_tbl.set(1, "filesize", len(m1v))
    dir_tbl.set(0, "minbuf", ((max_frame * 3 // 2) + 63) // 64 * 64)
    dir_tbl.set(1, "minbuf", max_frame)
    dir_tbl.set(0, "avbps", avbps)
    dir_tbl.set(1, "avbps", avbps)

    hd_tbl = _UtfTable.parse(head.payload)
    for col in ("width", "mat_width", "disp_width"):
        hd_tbl.set(0, col, width)
    for col in ("height", "mat_height", "disp_height"):
        hd_tbl.set(0, col, height)
    hd_tbl.set(0, "total_frames", len(fr))
    hd_tbl.set(0, "metadata_size", seek_chunk_len)
    hd_tbl.set(0, "ixsize", max_chunk)

    out = bytearray()
    out.extend(patch(crid, dir_tbl))
    out.extend(patch(head, hd_tbl))
    out.extend(ends[0].raw)
    out.extend(_wrap_usm_chunk(seek.raw, table.to_bytes()))
    out.extend(ends[1].raw)
    for k in body:
        out.extend(k)
    out.extend(ends[2].raw)
    return bytes(out)


def _read_pattern_file(game_dir: str, sider_dir: str, rel: str, dt90: Cpk | None = None) -> bytes | None:
    for r in read_sider_roots(sider_dir):
        p = os.path.join(r, *rel.split("/"))
        if os.path.isfile(p):
            try:
                return open(p, "rb").read()
            except OSError:
                pass
    c = dt90 if dt90 is not None else _open_dt90(game_dir)
    if c is not None and rel in c.files:
        try:
            return c.read(rel)
        except Exception:
            pass
    return None


def _open_pattern_movie_source(game_dir: str, sider_dir: str, pattern: str) -> tuple[str, int, int, bool] | None:
    """Locate a pattern's `.usm` as `(file_path, base_offset, size, is_compressed)` for fast seeking."""
    roots = read_sider_roots(sider_dir)
    dt90 = _open_dt90(game_dir)
    xml_bytes = _read_pattern_file(game_dir, sider_dir, f"{BILL_REL}/{pattern}/{pattern}_df.xml", dt90=dt90)

    usm_rel = ""
    if xml_bytes:
        m = _MOVIE_RE.search(xml_bytes.decode("utf-8", errors="replace"))
        if m:
            rel = m.group(1).lstrip("./").replace("\\", "/")
            usm_rel = f"{BILL_REL}/{pattern}/{rel}"

    for r in roots:
        if usm_rel:
            p = os.path.join(r, *usm_rel.split("/"))
            if os.path.isfile(p):
                return p, 0, os.path.getsize(p), False
        mdir = os.path.join(r, *BILL_REL.split("/"), pattern, "movie")
        if os.path.isdir(mdir):
            for fn in os.listdir(mdir):
                if fn.lower().endswith(".usm"):
                    p = os.path.join(mdir, fn)
                    return p, 0, os.path.getsize(p), False

    if dt90 is not None and usm_rel and usm_rel in dt90.files:
        off, sz, ex = dt90.files[usm_rel]
        return dt90.path, off, sz, (sz != ex)
    return None


def _read_pattern_movie_head_tail(
    game_dir: str,
    sider_dir: str,
    pattern: str,
    max_head: int = 8 << 20,
    tail_bytes: int = 4096,
) -> tuple[bytes, bytes] | None:
    """Fast partial read of a pattern's `.usm` (head + tail, no full 367 MB read from dt90)."""
    src = _open_pattern_movie_source(game_dir, sider_dir, pattern)
    if not src:
        return None
    fpath, off, sz, compressed = src
    if not compressed:
        with open(fpath, "rb") as fh:
            fh.seek(off)
            head = fh.read(min(sz, max_head))
            fh.seek(off + max(0, sz - tail_bytes))
            tail = fh.read(min(sz, tail_bytes))
        return head, tail
    dt90 = _open_dt90(game_dir)
    if dt90 is None:
        return None
    xml_bytes = _read_pattern_file(game_dir, sider_dir, f"{BILL_REL}/{pattern}/{pattern}_df.xml", dt90=dt90)
    m = _MOVIE_RE.search(xml_bytes.decode("utf-8", errors="replace")) if xml_bytes else None
    if not m:
        return None
    usm_rel = f"{BILL_REL}/{pattern}/{m.group(1).lstrip('./').replace(chr(92), '/')}"
    raw = dt90.read(usm_rel)
    return raw[:max_head], raw[-tail_bytes:]


def decode_preview_frames(
    game_dir: str,
    sider_dir: str,
    pattern: str,
    max_frames: int = 30,
) -> tuple[list[tuple[int, Image.Image]], tuple[int, int, int]]:
    """Decode frames sampled evenly across the ENTIRE USM video using its `@SFV` seek table."""
    import av

    src = _open_pattern_movie_source(game_dir, sider_dir, pattern)
    if not src:
        raise FileNotFoundError(f"Video (.usm) not found for pattern '{pattern}'")
    fpath, base_off, sz, compressed = src
    if compressed:
        ht = _read_pattern_movie_head_tail(game_dir, sider_dir, pattern, max_head=12 << 20)
        if not ht:
            raise FileNotFoundError(f"Video (.usm) not found for pattern '{pattern}'")
        head = ht[0]
        info = usm_info(head)
        m1v = demux_usm_video(head)
        frames: list[tuple[int, Image.Image]] = []
        with av.open(io.BytesIO(m1v), format="mpegvideo") as ct:
            for idx, fr in enumerate(ct.decode(video=0)):
                if idx % 60 == 0:
                    frames.append((idx, fr.to_image()))
                    if len(frames) >= max_frames:
                        break
        if not frames:
            raise ValueError(f"Could not decode any video frame for '{pattern}'")
        return frames, info

    frames = []
    with open(fpath, "rb") as fh:
        fh.seek(base_off)
        head = fh.read(min(sz, 1 << 20))
        info = usm_info(head)
        chunks = _usm_chunks(head)
        seek_ch = next((c for c in chunks if c.sig == b"@SFV" and c.typ == 3), None)

        if seek_ch is not None:
            tbl = _UtfTable.parse(seek_ch.payload)
            nrows = struct.unpack_from(">I", tbl.body, 20)[0]
            if nrows > 0:
                n_pick = min(max_frames, nrows)
                indices = (
                    [0]
                    if n_pick == 1
                    else sorted({round(i * (nrows - 1) / (n_pick - 1)) for i in range(n_pick)})
                )
                for row in indices:
                    bo = tbl.get(row, "ofs_byte")
                    fi = tbl.get(row, "ofs_frmid")
                    if bo >= sz:
                        continue
                    fh.seek(base_off + bo)
                    blk = fh.read(min(256 * 1024, sz - bo))
                    m1v = demux_usm_video(blk)
                    if not m1v:
                        continue
                    try:
                        with av.open(io.BytesIO(m1v), format="mpegvideo") as ct:
                            for fr in ct.decode(video=0):
                                frames.append((fi, fr.to_image()))
                                break
                    except Exception:
                        continue

        # Fallback if seek table was absent or yielded nothing
        if not frames:
            fh.seek(base_off)
            head2 = fh.read(min(sz, 8 << 20))
            m1v = demux_usm_video(head2)
            with av.open(io.BytesIO(m1v), format="mpegvideo") as ct:
                for idx, fr in enumerate(ct.decode(video=0)):
                    if idx % 60 == 0:
                        frames.append((idx, fr.to_image()))
                        if len(frames) >= max_frames:
                            break

    if not frames:
        raise ValueError(f"Could not decode any video frame for '{pattern}'")
    return frames, info


def encode_images_to_m1v(slides: list[tuple[Image.Image, float]], width: int, height: int, fps: int = 30) -> bytes:
    """Encode one or more PIL images with durations (seconds) into a 30 fps MPEG-1 stream."""
    import av

    if not slides:
        raise ValueError("At least one image is required")
    buf = io.BytesIO()
    with av.open(buf, mode="w", format="mpeg1video") as out:
        stream = out.add_stream("mpeg1video", rate=fps)
        ctx = stream.codec_context
        ctx.width = width
        ctx.height = height
        ctx.pix_fmt = "yuv420p"
        ctx.bit_rate = 4_000_000
        ctx.options = {"g": "15", "bf": "0"}
        for img, secs in slides:
            n_frames = max(1, int(round(max(0.2, secs) * fps)))
            rgb = img.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            vframe = av.VideoFrame.from_image(rgb)
            for _ in range(n_frames):
                for pkt in stream.encode(vframe):
                    out.mux(pkt)
        for pkt in stream.encode():
            out.mux(pkt)
    return buf.getvalue()


def encode_video_to_m1v(video_path: str, width: int, height: int, fps: int = 30, max_secs: float = 60.0) -> bytes:
    """Transcode a user video (.mp4/.webm/.avi/...) into a 30 fps MPEG-1 stream at `width`x`height`."""
    import av

    buf = io.BytesIO()
    max_frames = max(1, int(round(max_secs * fps)))
    with av.open(video_path) as inp, av.open(buf, mode="w", format="mpeg1video") as out:
        in_stream = inp.streams.video[0]
        src_fps = float(in_stream.average_rate or fps)
        step = max(1.0, src_fps / fps) if src_fps > fps else 1.0
        stream = out.add_stream("mpeg1video", rate=fps)
        ctx = stream.codec_context
        ctx.width = width
        ctx.height = height
        ctx.pix_fmt = "yuv420p"
        ctx.bit_rate = 4_000_000
        ctx.options = {"g": "15", "bf": "0"}

        written = 0
        acc = 0.0
        for fr in inp.decode(video=0):
            acc += 1.0
            if acc + 1e-6 < step:
                continue
            acc -= step
            rgb = fr.to_image().convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            vframe = av.VideoFrame.from_image(rgb)
            for pkt in stream.encode(vframe):
                out.mux(pkt)
            written += 1
            if written >= max_frames:
                break
        for pkt in stream.encode():
            out.mux(pkt)
    if written == 0:
        raise ValueError("No video frames could be decoded from the selected file")
    return buf.getvalue()


def create_custom_adboard(
    game_dir: str,
    sider_dir: str,
    name: str,
    base_pattern: str,
    m1v: bytes,
    width: int,
    height: int,
    own_root_name: str = LIVECPK_ROOT_NAME,
) -> str:
    """Mux `m1v` into a valid `.usm` and install a complete custom pattern in `livecpk/<own_root_name>`."""
    if not sider_dir:
        raise ValueError("Sider folder not found for this game.")
    name = name.strip()
    if not name or name.lower() == "config" or not _SAFE_PAT_RE.match(name):
        raise ValueError("Invalid pattern name. Use letters, digits, '_' or '-' (e.g. fl_chile_2027).")

    ht = _read_pattern_movie_head_tail(game_dir, sider_dir, base_pattern, max_head=2 << 20)
    if not ht:
        raise FileNotFoundError(f"Base pattern '{base_pattern}' video (.usm) not found.")
    usm_bytes = usm_mux(ht[0], ht[1], m1v, width, height)

    dt90 = _open_dt90(game_dir)
    df_xml = _read_pattern_file(game_dir, sider_dir, f"{BILL_REL}/{base_pattern}/{base_pattern}_df.xml", dt90=dt90)
    if not df_xml:
        raise FileNotFoundError(f"Base pattern '{base_pattern}' XML files not found.")

    ours = os.path.join(sider_dir, "livecpk", own_root_name)
    bill_dir = os.path.join(ours, *BILL_REL.split("/"), name)
    movie_dir = os.path.join(bill_dir, "movie")
    os.makedirs(movie_dir, exist_ok=True)

    for suffix in ("df", "dr", "nf", "nr"):
        raw = _read_pattern_file(game_dir, sider_dir, f"{BILL_REL}/{base_pattern}/{base_pattern}_{suffix}.xml", dt90=dt90) or df_xml
        text = raw.decode("utf-8", errors="replace")
        text = _MOVIE_RE.sub('<movie path="./movie/bill.usm"', text)
        with open(os.path.join(bill_dir, f"{name}_{suffix}.xml"), "wb") as fh:
            fh.write(text.encode("utf-8"))

    with open(os.path.join(movie_dir, "bill.usm"), "wb") as fh:
        fh.write(usm_bytes)

    # Copy board models (.fpk / .fpkd) and collision (hit_billboard.*) from base_pattern
    for ext in ("fpk", "fpkd"):
        blob = _read_pattern_file(game_dir, sider_dir, f"{MODELS_REL}/{base_pattern}/#Win/{base_pattern}.{ext}", dt90=dt90)
        if blob is not None:
            mdir = os.path.join(ours, *MODELS_REL.split("/"), name, "#Win")
            os.makedirs(mdir, exist_ok=True)
            with open(os.path.join(mdir, f"{name}.{ext}"), "wb") as fh:
                fh.write(blob)

    for fn in ("hit_billboard.geom", "hit_billboard.hkx"):
        blob = _read_pattern_file(game_dir, sider_dir, f"{HIT_REL}/{base_pattern}/{fn}", dt90=dt90)
        if blob is not None:
            hdir = os.path.join(ours, *HIT_REL.split("/"), name)
            os.makedirs(hdir, exist_ok=True)
            with open(os.path.join(hdir, fn), "wb") as fh:
                fh.write(blob)

    ensure_sider_livecpk_root(sider_dir, own_root_name)
    return bill_dir
