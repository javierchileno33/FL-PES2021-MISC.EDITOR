"""Full binary reader & writer for PES 2021 / SP Football Life `common/etc/pesdb/*.bin` tables.

Every record preserves its original raw bytes so edits only touch the modified fields and are 100% lossless.
"""

import math
import os
import re
import struct
import zlib
from collections.abc import Iterator, MutableMapping
from dataclasses import dataclass, field

import numpy as np

P_REC = 312
T_REC = 1532
A_REC = 16
C_REC = 1420
COMP_REC = 36
ENTRY_REC = 12
REG_REC = 2352
STAD_REC = 392
TAC_REC = 12
FORM_REC = 12

PESDB_PREFIX = "common/etc/pesdb/"

POSITIONS = ("GK", "CB", "LB", "RB", "DMF", "CMF", "LMF", "RMF", "AMF", "LWF", "RWF", "SS", "CF")
POS_NAMES = POSITIONS
POS_BITS = (350, 468, 318, 474, 414, 456, 466, 460, 464, 472, 476, 478, 470)

ABILITIES = (
    "Offensive Awareness", "Ball Control", "Dribbling", "Tight Possession",
    "Low Pass", "Lofted Pass", "Finishing", "Heading",
    "Place Kicking", "Curl", "Speed", "Acceleration",
    "Kicking Power", "Jump", "Physical Contact", "Balance",
    "Stamina", "Defensive Awareness", "Ball Winning", "Aggression",
    "GK Awareness", "GK Catching", "GK Clearing", "GK Reflexes", "GK Reach",
)
ABILITIES_ES = (
    "Actitud ofensiva", "Control de balón", "Regate", "Posesión estrecha",
    "Pase raso", "Pase bombeado", "Finalización", "Cabeceo",
    "Balón parado", "Efecto", "Velocidad", "Aceleración",
    "Potencia de tiro", "Salto", "Contacto físico", "Equilibrio",
    "Resistencia", "Actitud defensiva", "Recuperación", "Agresividad",
    "Actitud de portero", "Atajar (POR)", "Despejar (POR)", "Reflejos (POR)", "Cobertura (POR)",
)
ABIL_BITS = (
    370, 281, 352, 416, 263, 402, 396, 288, 250, 332, 306, 344, 358, 294,
    390, 376, 338, 275, 312, 384, 326, 364, 269, 320, 300,
)

SKILLS = (
    "Scissors Feint", "Double Touch", "Flip Flap", "Marseille Turn", "Sombrero", "Cross Over Turn",
    "Cut Behind & Turn", "Scotch Move", "Step On Skill control", "Heading", "Long Range Drive",
    "Chip shot control", "Long Range Shooting", "Knuckle Shot", "Dipping Shot", "Rising Shots",
    "Acrobatic Finishing", "Heel Trick", "First-time Shot", "One-touch Pass", "Through Passing",
    "Weighted Pass", "Pinpoint Crossing", "Outside Curler", "Rabona", "No Look Pass", "Low Lofted Pass",
    "GK Low Punt", "GK High Punt", "Long Throw", "GK Long Throw", "Penalty Specialist", "GK Penalty Saver",
    "Gamesmanship", "Man Marking", "Track Back", "Interception", "Acrobatic Clear", "Captaincy",
    "Super-Sub", "Fighting Spirit", "Trickster", "Mazing Run", "Speeding Bullet", "Incisive Run",
    "Long Ball Expert", "Early Cross", "Long Ranger",
)
SKILL_BITS = (
    519, 523, 485, 497, 482, 287, 528, 525, 500, 495, 527, 506, 518, 513, 494, 499,
    524, 505, 511, 507, 487, 484, 483, 493, 515, 512, 488, 490, 496, 521, 522, 501,
    502, 491, 504, 517, 503, 530, 492, 516, 486, 489, 531, 526, 510, 529, 447, 520,
)

# 15 free, clean regulation IDs that already have league-shaped rows in FL_2027.exe's
# static 165-row Select Team / Master League parameter table (Matozanato research).
NATIVE_SELECTABLE_REG_IDS: tuple[int, ...] = (
    11, 60, 61, 62, 93, 94, 96, 98, 138, 139, 140, 143, 144, 145, 146,
)

# Competition.bin byte +3 (`area = r[3] >> 3`): controls the country flag displayed next to a league in-game.
COMP_AREAS: tuple[tuple[int, str], ...] = (
    (1, "International / Continental"),
    (2, "England"),
    (3, "France"),
    (4, "Spain"),
    (5, "Italy"),
    (6, "Portugal"),
    (7, "Netherlands"),
    (8, "Belgium"),
    (9, "Russia"),
    (10, "Greece"),
    (11, "Switzerland"),
    (12, "Denmark"),
    (15, "Scotland"),
    (16, "Brazil"),
    (17, "Argentina"),
    (18, "Chile"),
    (19, "Colombia"),
    (21, "China"),
    (22, "Germany"),
    (23, "United States"),
    (24, "Japan"),
    (26, "Custom / Other"),
    (27, "Turkey"),
    (28, "Saudi Arabia"),
)

PLAYING_STYLES = (
    "None", "Goal Poacher", "Dummy Runner", "Fox in the Box", "Prolific Winger",
    "Classic No. 10", "Hole Player", "Box-to-Box", "Anchor Man", "The Destroyer",
    "Extra Frontman", "Offensive Full-back", "Defensive Full-back", "Target Man",
    "Creative Playmaker", "Build Up", "Offensive Goalkeeper", "Defensive Goalkeeper",
    "Roaming Flank", "Cross Specialist", "Orchestrator", "Full-back Finisher",
)

(
    OA, BC, DR, TP, LP, LOP, FIN, HEAD, PK, CURL, SPD, ACC, KP, JUMP, PC, BAL,
    STA, DA, BW, AGG, GKA, GKC, GKCL, GKR, GKREACH,
) = range(25)

_OVERALL_GROUPS = {
    0: (GKA, GKC, GKCL, GKR, GKREACH),
    1: (DA, BW, HEAD, JUMP, PC, SPD, AGG, STA),
    2: (DA, BW, SPD, STA, LP, ACC, DR, BAL),
    3: (DA, BW, SPD, STA, LP, ACC, DR, BAL),
    4: (DA, BW, LP, LOP, STA, PC, BC, AGG),
    5: (LP, LOP, BC, STA, DA, OA, TP, DR),
    6: (LP, BC, DR, OA, TP, SPD, ACC, FIN),
    7: (LP, BC, DR, OA, TP, SPD, ACC, FIN),
    8: (LP, BC, DR, OA, TP, SPD, ACC, FIN),
    9: (OA, DR, BC, SPD, ACC, FIN, TP, BAL),
    10: (OA, DR, BC, SPD, ACC, FIN, TP, BAL),
}
_OVERALL_CF = (OA, FIN, BC, KP, ACC, SPD, HEAD, PC)


def wesys_unpack(b: bytes) -> tuple[bytes, bytes]:
    """Return (decompressed_bytes, header_prefix_3b)."""
    idx = b.find(b"WESYS", 0, 21)
    if idx < 0:
        return b, b"\x00\x01\x01"
    hdr = b[:idx]
    cs, us = struct.unpack_from("<II", b, idx + 5)
    d = zlib.decompress(b[idx + 13:idx + 13 + cs])
    if len(d) != us:
        raise ValueError(f"WESYS size mismatch: got {len(d)}, expected {us}")
    return d, hdr


def wesys_pack(raw: bytes, hdr: bytes = b"\x00\x01\x01") -> bytes:
    comp = zlib.compress(raw, 9)
    return hdr + b"WESYS" + struct.pack("<II", len(comp), len(raw)) + comp


def _cstr(buf: bytes | bytearray, off: int, length: int) -> str:
    return bytes(buf[off:off + length]).split(b"\0", 1)[0].decode("utf-8", errors="replace").strip()


def _write_cstr(buf: bytearray, off: int, length: int, text: str) -> None:
    enc = text.encode("utf-8")[:length - 1]
    buf[off:off + length] = enc + b"\0" * (length - len(enc))


def _get_bits(val: int, bit: int, width: int) -> int:
    return (val >> bit) & ((1 << width) - 1)


def _set_bits(val: int, bit: int, width: int, new_val: int) -> int:
    mask = ((1 << width) - 1) << bit
    return (val & ~mask) | ((int(new_val) & ((1 << width) - 1)) << bit)


def pretty_comp_code(code: str) -> str:
    words = []
    for part in code.split("_"):
        if not part:
            continue
        if re.fullmatch(r"D\d", part) or part in ("US", "KSA", "UEFA", "AFC", "CAF", "CONMEBOL"):
            words.append(part)
        else:
            words.append(part[0] + part[1:].lower())
    return " ".join(words)


@dataclass
class PlayerRecord:
    id: int
    names: list[str]
    reg_pos: int
    height: int
    weight: int
    age: int
    nation: int
    foot: int
    weak_use: int
    weak_acc: int
    form: int
    injury: int
    style: int
    pos_rating: list[int]
    abil: list[int]
    skill: list[bool]
    raw: bytearray = field(repr=False)
    dirty: bool = False

    @property
    def player_id(self) -> int:
        return self.id

    @player_id.setter
    def player_id(self, value: int) -> None:
        self.id = int(value)

    @property
    def pos_ratings(self) -> list[int]:
        return self.pos_rating

    @pos_ratings.setter
    def pos_ratings(self, value: list[int]) -> None:
        self.pos_rating = list(value)

    @property
    def abilities(self) -> list[int]:
        return self.abil

    @abilities.setter
    def abilities(self, value: list[int]) -> None:
        self.abil = list(value)

    @property
    def skills(self) -> list[bool]:
        return self.skill

    @skills.setter
    def skills(self, value) -> None:
        self.skill = [bool(x) for x in value]

    @property
    def name(self) -> str:
        return self.names[3] or self.names[0] or f"Player #{self.id}"

    @name.setter
    def name(self, value: str) -> None:
        self.names[0] = value
        self.names[3] = value

    @property
    def shirt_name(self) -> str:
        return self.names[1] or self.names[2]

    @shirt_name.setter
    def shirt_name(self, value: str) -> None:
        self.names[1] = value
        self.names[2] = value

    @property
    def pos_str(self) -> str:
        return POSITIONS[self.reg_pos] if 0 <= self.reg_pos < len(POSITIONS) else "?"

    def overall(self) -> int:
        idxs = _OVERALL_GROUPS.get(self.reg_pos, _OVERALL_CF)
        return int(math.floor(sum(self.abil[i] for i in idxs) / float(len(idxs)) + 0.5))

    @classmethod
    def from_bytes(cls, rec: bytes | memoryview) -> "PlayerRecord":
        raw = bytearray(rec)
        # All bitfields (bits 155..531) live inside bytes 0..67 (544 bits), not the 244-byte name tail!
        v = int.from_bytes(raw[:68], "little")
        pid = struct.unpack_from("<I", raw, 8)[0]
        names = [_cstr(raw, 68 + 61 * k, 61) for k in range(4)]
        return cls(
            id=pid,
            names=names,
            reg_pos=(v >> 434) & 15,
            height=((v >> 216) & 127) + 100,
            weight=((v >> 256) & 127) + 30,
            age=((v >> 408) & 63) + 15,
            nation=(v >> 233) & 511,
            foot=(v >> 514) & 1,
            weak_use=(v >> 454) & 3,
            weak_acc=(v >> 462) & 3,
            form=(v >> 438) & 7,
            injury=(v >> 458) & 3,
            style=(v >> 155) & 31,
            pos_rating=[(v >> b) & 3 for b in POS_BITS],
            abil=[((v >> b) & 63) + 40 for b in ABIL_BITS],
            skill=[((v >> b) & 1) == 1 for b in SKILL_BITS],
            raw=raw,
        )

    def to_bytes(self) -> bytes:
        buf = bytearray(self.raw)
        v = int.from_bytes(buf[:68], "little")
        v = _set_bits(v, 434, 4, max(0, min(12, self.reg_pos)))
        v = _set_bits(v, 216, 7, max(0, min(127, self.height - 100)))
        v = _set_bits(v, 256, 7, max(0, min(127, self.weight - 30)))
        v = _set_bits(v, 408, 6, max(0, min(63, self.age - 15)))
        v = _set_bits(v, 233, 9, max(0, min(511, self.nation)))
        v = _set_bits(v, 514, 1, 1 if self.foot else 0)
        v = _set_bits(v, 454, 2, max(0, min(3, self.weak_use)))
        v = _set_bits(v, 462, 2, max(0, min(3, self.weak_acc)))
        v = _set_bits(v, 438, 3, max(0, min(7, self.form)))
        v = _set_bits(v, 458, 2, max(0, min(3, self.injury)))
        v = _set_bits(v, 155, 5, max(0, min(31, self.style)))
        for b, r in zip(POS_BITS, self.pos_rating):
            v = _set_bits(v, b, 2, max(0, min(2, r)))
        for b, a in zip(ABIL_BITS, self.abil):
            v = _set_bits(v, b, 6, max(0, min(59, a - 40)))
        for b, s in zip(SKILL_BITS, self.skill):
            v = _set_bits(v, b, 1, 1 if s else 0)
        buf[:68] = v.to_bytes(68, "little")
        struct.pack_into("<I", buf, 8, self.id)
        for k in range(4):
            _write_cstr(buf, 68 + 61 * k, 61, self.names[k])
        self.raw = buf
        return bytes(buf)


class LazyPlayerDict(MutableMapping):
    """Dict-like mapping of player_id -> PlayerRecord that parses 312-byte records on demand.

    Indexing 135,000+ players via numpy takes ~5 ms instead of ~11 seconds, and serializing
    only writes modified records back into the original raw Player.bin buffer.
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        self._offsets: dict[int, int] = {}
        self._cache: dict[int, PlayerRecord] = {}
        self._order: list[int] = []

    def load_raw(self, raw: bytes) -> None:
        n = len(raw) // P_REC
        self._buf = bytearray(raw[:n * P_REC])
        self._cache.clear()
        self._offsets.clear()
        if n == 0:
            self._order = []
            return
        # Vectorized extraction of u32 player_id at byte offset +8 of every 312-byte record
        arr = np.frombuffer(self._buf, dtype=np.uint8).reshape(n, P_REC)
        pids = arr[:, 8:12].copy().view("<u4").ravel().tolist()
        self._order = pids
        self._offsets = {pid: i * P_REC for i, pid in enumerate(pids)}

    def __getitem__(self, pid: int) -> PlayerRecord:
        p = self._cache.get(pid)
        if p is not None:
            return p
        off = self._offsets.get(pid)
        if off is None:
            raise KeyError(pid)
        p = PlayerRecord.from_bytes(memoryview(self._buf)[off:off + P_REC])
        self._cache[pid] = p
        return p

    def __setitem__(self, pid: int, value: PlayerRecord) -> None:
        if pid not in self._offsets and pid not in self._cache:
            self._order.append(pid)
        self._cache[pid] = value

    def __delitem__(self, pid: int) -> None:
        existed = pid in self._cache or pid in self._offsets
        self._cache.pop(pid, None)
        self._offsets.pop(pid, None)
        if not existed:
            raise KeyError(pid)

    def __contains__(self, pid: object) -> bool:
        return pid in self._cache or pid in self._offsets

    def __len__(self) -> int:
        return len(self._offsets) + sum(1 for k in self._cache if k not in self._offsets)

    def __iter__(self) -> Iterator[int]:
        return iter(self._order)

    def search_ids(self, query: str, limit: int = 500, only_pids: set[int] | None = None) -> list[int]:
        """Fast substring search directly on raw UTF-8 name bytes without parsing non-matching players."""
        q = query.strip().lower()
        out: list[int] = []
        if not q:
            for pid in self._order:
                if only_pids is not None and pid not in only_pids:
                    continue
                out.append(pid)
                if len(out) >= limit:
                    break
            return out
        q_bytes = q.encode("utf-8", errors="ignore")
        is_num = q.isdigit()
        q_int = int(q) if is_num else -1
        buf = self._buf
        offsets = self._offsets
        cache = self._cache
        for pid in self._order:
            if only_pids is not None and pid not in only_pids:
                continue
            if is_num and pid == q_int:
                out.append(pid)
                if len(out) >= limit:
                    break
                continue
            p = cache.get(pid)
            if p is not None:
                if q in p.name.lower() or q == p.pos_str.lower():
                    out.append(pid)
                    if len(out) >= limit:
                        break
                continue
            off = offsets.get(pid)
            if off is not None:
                # Fast raw-byte check on the 4 name slots (+68..+312)
                if q_bytes in buf[off + 68:off + P_REC].lower():
                    out.append(pid)
                    if len(out) >= limit:
                        break
        return out

    def to_raw_bytes(self) -> bytes:
        buf = bytearray(self._buf)
        extra: list[bytes] = []
        for pid, p in self._cache.items():
            off = self._offsets.get(pid)
            if off is not None:
                buf[off:off + P_REC] = p.to_bytes()
            else:
                extra.append(p.to_bytes())
        return bytes(buf) + b"".join(extra)


@dataclass
class TeamRecord:
    id: int
    manager_id: int
    stadium_id: int
    name: str
    short_name: str
    raw: bytearray = field(repr=False)
    dirty: bool = False

    @property
    def team_id(self) -> int:
        return self.id

    @team_id.setter
    def team_id(self, value: int) -> None:
        self.id = int(value)

    @classmethod
    def from_bytes(cls, rec: bytes) -> "TeamRecord":
        raw = bytearray(rec)
        manager_id = struct.unpack_from("<I", raw, 0x00)[0]
        tid = struct.unpack_from("<I", raw, 0x08)[0]
        stadium_id = struct.unpack_from("<H", raw, 0x3C)[0]
        name = _cstr(raw, 0x170, 0x46)
        short_name = _cstr(raw, 0x372, 4)
        return cls(
            id=tid,
            manager_id=manager_id,
            stadium_id=stadium_id,
            name=name,
            short_name=short_name,
            raw=raw,
        )

    def to_bytes(self) -> bytes:
        buf = bytearray(self.raw)
        struct.pack_into("<I", buf, 0x00, self.manager_id)
        struct.pack_into("<I", buf, 0x08, self.id)
        struct.pack_into("<H", buf, 0x3C, self.stadium_id)
        _write_cstr(buf, 0x170, 0x46, self.name)
        enc_s = self.short_name.upper().encode("utf-8")[:3]
        buf[0x372:0x375] = enc_s + b"\0" * (3 - len(enc_s))
        self.raw = buf
        return bytes(buf)


@dataclass
class AssignmentRecord:
    row_id: int
    player_id: int
    team_id: int
    pack: int

    @property
    def order(self) -> int:
        return (self.pack >> 10) & 63

    @order.setter
    def order(self, value: int) -> None:
        self.pack = (self.pack & ~(63 << 10)) | ((value & 63) << 10)

    @property
    def shirt_num(self) -> int:
        return (self.pack & 1023) + 1

    @shirt_num.setter
    def shirt_num(self, value: int) -> None:
        raw_val = max(0, int(value) - 1) & 1023
        self.pack = (self.pack & ~1023) | raw_val

    def to_bytes(self) -> bytes:
        return struct.pack("<IIII", self.row_id, self.player_id, self.team_id, self.pack)


@dataclass
class CompetitionRecord:
    id: int
    code: str
    name: str
    name_es: str
    name_en: str
    conf: int
    flags: int
    parent: int
    area: int
    reg_types: set[int] = field(default_factory=set)
    raw: bytes = field(repr=False, default=b"")

    @property
    def is_league(self) -> bool:
        if self.code.startswith("CHAMPIONS_CUP_") or self.is_national_group:
            return False
        if 4 in self.reg_types or 9 in self.reg_types:
            return True
        # Custom leagues created by FL Mod Studio (high competition IDs without CUP/SUPER in code)
        if self.id >= 150 and "CUP" not in self.code.upper() and "SUPER" not in self.code.upper():
            return True
        return False

    @property
    def is_national_group(self) -> bool:
        return self.code.startswith("FIFA_WORLD_CUP_") and self.code != "FIFA_WORLD_CUP"

    def display_name(self, lang: str = "es") -> str:
        # Clean labels for national team confederation groups
        nat_labels = {
            "FIFA_WORLD_CUP_EUROPE": ("Selecciones — Europa", "National Teams — Europe"),
            "FIFA_WORLD_CUP_SAMERICA": ("Selecciones — Sudamérica", "National Teams — South America"),
            "FIFA_WORLD_CUP_NCAMERICA": ("Selecciones — Norte y Centroamérica", "National Teams — N/C America"),
            "FIFA_WORLD_CUP_ASIA": ("Selecciones — Asia y Oceanía", "National Teams — Asia & Oceania"),
            "FIFA_WORLD_CUP_AFRICA": ("Selecciones — África", "National Teams — Africa"),
        }
        if self.code in nat_labels:
            return nat_labels[self.code][0 if lang == "es" else 1]
        if lang == "es":
            return self.name_es or self.name_en or self.name
        return self.name_en or self.name_es or self.name


@dataclass
class CompetitionEntryRecord:
    team_id: int
    row_id: int
    comp_id: int
    slot: int

    def to_bytes(self) -> bytes:
        cs = (self.comp_id & 0xFF) | ((self.slot & 0xFFFF) << 8) | ((self.comp_id >> 8) << 24)
        return struct.pack("<III", self.team_id, self.row_id, cs)


@dataclass
class FormationSlot:
    place: int
    role: int
    depth: int
    width: int


class _LazySquadDict(dict):
    """Dict of team_id -> list[AssignmentRecord] that lazily runs best-eleven ordering on first access."""

    def __init__(self, db: "PesDatabase"):
        super().__init__()
        self._db = db

    def _ensure_ordered(self, tid: int) -> None:
        if self._db.lazy_best_eleven and tid not in self._db._ordered_teams and dict.__contains__(self, tid):
            self._db._ordered_teams.add(tid)
            dict.__setitem__(self, tid, self._db.order_squad_best_eleven(tid))

    def __getitem__(self, tid: int) -> list[AssignmentRecord]:
        self._ensure_ordered(tid)
        return dict.__getitem__(self, tid)

    def get(self, tid: int, default=None):
        if dict.__contains__(self, tid):
            self._ensure_ordered(tid)
            return dict.__getitem__(self, tid)
        return default


class PesDatabase:
    """In-memory FL 2027 / PES 2021 database loaded from pesdb folder or GameFiles."""

    def __init__(self, source):
        """`source`: either a directory path containing Team.bin/Player.bin or a GameFiles instance."""
        self.source = source
        self.pesdb_dir = source if isinstance(source, str) else None
        self._headers: dict[str, bytes] = {}
        self.players: LazyPlayerDict = LazyPlayerDict()
        self._player_order: list[int] = []
        self.teams: dict[int, TeamRecord] = {}
        self._team_order: list[int] = []
        self.assignments: list[AssignmentRecord] = []
        self.countries: dict[int, list[str]] = {}
        self.stadiums: dict[int, str] = {}
        self.competitions: dict[int, CompetitionRecord] = {}
        self._comp_order: list[int] = []
        self._reg_records: list[bytearray] = []
        # Manual Select Team flag per league {comp_id: country id, 0xFFFF = none} (core/leagueflags.py)
        self.league_flags: dict[int, int] = {}
        self._orig_comp_names: dict[int, tuple[str, str]] = {}
        self.comp_entries: list[CompetitionEntryRecord] = []
        self.tactics_rows: list[tuple[int, int, bytes]] = []
        self._tactics_by_team: dict[int, int] = {}
        self.formations: dict[int, list[list[FormationSlot]]] = {}
        self._formation_raw_order: list[int] = []

        # Derived indexes
        self.lazy_best_eleven: bool = False
        self._ordered_teams: set[int] = set()
        self.team_squads: dict[int, list[AssignmentRecord]] = _LazySquadDict(self)
        self.player_teams: dict[int, list[int]] = {}
        self.comp_teams: dict[int, list[int]] = {}
        self.team_comp: dict[int, int] = {}

        self.dirty_tables: set[str] = set()
        self._load_all()

    def _read_table(self, name: str) -> bytes | None:
        if self.pesdb_dir is not None:
            path = os.path.join(self.pesdb_dir, f"{name}.bin")
            if not os.path.isfile(path):
                return None
            with open(path, "rb") as fh:
                raw = fh.read()
        else:
            raw = self.source.read(PESDB_PREFIX + f"{name}.bin")
            if raw is None:
                return None
        data, hdr = wesys_unpack(raw)
        self._headers[name] = hdr
        return data

    def describe_source(self) -> str:
        if self.pesdb_dir:
            return self.pesdb_dir
        w = self.source.where(PESDB_PREFIX + "Player.bin")
        return w or "CPK / livecpk"

    def _load_all(self) -> None:
        p_raw = self._read_table("Player")
        t_raw = self._read_table("Team")
        a_raw = self._read_table("PlayerAssignment")
        if p_raw is None or t_raw is None or a_raw is None:
            raise FileNotFoundError("Could not find Player.bin, Team.bin, and PlayerAssignment.bin")

        self.players.load_raw(p_raw)
        self._player_order = self.players._order

        for off in range(0, len(t_raw) - T_REC + 1, T_REC):
            t = TeamRecord.from_bytes(t_raw[off:off + T_REC])
            self.teams[t.id] = t
            self._team_order.append(t.id)

        a_end = (len(a_raw) // A_REC) * A_REC
        self.assignments = [
            AssignmentRecord(row_id, pid, tid, pack)
            for row_id, pid, tid, pack in struct.iter_unpack("<IIII", memoryview(a_raw)[:a_end])
        ]

        c_raw = self._read_table("Country")
        if c_raw:
            for off in range(0, len(c_raw) - C_REC + 1, C_REC):
                v = int.from_bytes(c_raw[off:off + 8], "little")
                cid = _get_bits(v, 10, 9)
                self.countries[cid] = [_cstr(c_raw, off + 148 + 70 * k, 70) for k in range(9)]

        s_raw = self._read_table("Stadium")
        if s_raw:
            for off in range(0, len(s_raw) - STAD_REC + 1, STAD_REC):
                sid = struct.unpack_from("<H", s_raw, off + 4)[0]
                sname = _cstr(s_raw, off + 189, 180)
                if sid and sname:
                    self.stadiums[sid] = sname

        reg_names_es: dict[int, str] = {}
        reg_names_en: dict[int, str] = {}
        reg_types: dict[int, set[int]] = {}
        reg_raw = self._read_table("CompetitionRegulation")
        if reg_raw:
            for off in range(0, len(reg_raw) - REG_REC + 1, REG_REC):
                r = bytearray(reg_raw[off:off + REG_REC])
                self._reg_records.append(r)
                cid = r[8] | (r[0x910] << 8)
                rtype = r[9]
                if not cid:
                    continue
                reg_types.setdefault(cid, set()).add(rtype)
                # PES 2021 language slots: 0=KR, 1=JP, 2=ES, 4=EN, 7=ES-LATAM
                nm_es = _cstr(r, 0x14 + 2 * 115, 115) or _cstr(r, 0x14 + 7 * 115, 115)
                nm_en = _cstr(r, 0x14 + 4 * 115, 115)
                if not nm_en:
                    for k in (2, 7, 6, 8, 5, 0):
                        cand = _cstr(r, 0x14 + k * 115, 115)
                        if cand:
                            nm_en = cand
                            break
                if nm_es and cid not in reg_names_es:
                    reg_names_es[cid] = nm_es
                if nm_en and cid not in reg_names_en:
                    reg_names_en[cid] = nm_en

        comp_raw = self._read_table("Competition")
        if comp_raw:
            for off in range(0, len(comp_raw) - COMP_REC + 1, COMP_REC):
                r = comp_raw[off:off + COMP_REC]
                cid = r[5] | (r[7] << 8)
                code = _cstr(r, 8, 28)
                fallback = pretty_comp_code(code) or f"Competition #{cid}"
                nm_es = reg_names_es.get(cid) or reg_names_en.get(cid) or fallback
                nm_en = reg_names_en.get(cid) or reg_names_es.get(cid) or fallback
                self.competitions[cid] = CompetitionRecord(
                    id=cid,
                    code=code,
                    name=nm_es,
                    name_es=nm_es,
                    name_en=nm_en,
                    conf=r[6] & 0xF,
                    flags=r[6],
                    parent=r[4],
                    area=r[3] >> 3,
                    reg_types=reg_types.get(cid, set()),
                    raw=r,
                )
                self._orig_comp_names[cid] = (nm_en, nm_es)
                self._comp_order.append(cid)

        ent_raw = self._read_table("CompetitionEntry")
        if ent_raw:
            e_end = (len(ent_raw) // ENTRY_REC) * ENTRY_REC
            self.comp_entries = [
                CompetitionEntryRecord(team_id, row_id, (cs & 0xFF) | ((cs >> 24) << 8), (cs >> 8) & 0xFFFF)
                for team_id, row_id, cs in struct.iter_unpack("<III", memoryview(ent_raw)[:e_end])
            ]

        tac_raw = self._read_table("Tactics")
        form_raw = self._read_table("TacticsFormation")
        if tac_raw and form_raw:
            for off in range(0, len(tac_raw) - TAC_REC + 1, TAC_REC):
                key, club = struct.unpack_from("<II", tac_raw, off)
                strat = tac_raw[off + 8:off + 12]
                self.tactics_rows.append((key, club, strat))
                if club not in self._tactics_by_team:
                    self._tactics_by_team[club] = key
            f_end = (len(form_raw) // FORM_REC) * FORM_REC
            formations = self.formations
            raw_order = self._formation_raw_order
            for k, role, depth, width, place, _ in struct.iter_unpack("<IIBBBB", memoryview(form_raw)[:f_end]):
                variants = formations.get(k)
                if variants is None:
                    raw_order.append(k)
                    variants = [[], [], []]
                    formations[k] = variants
                variants[(place >> 4) % 3].append(FormationSlot(place & 15, role, depth, width))
            for variants in formations.values():
                for v in variants:
                    v.sort(key=lambda s: s.place)

        if self.repair_entry_row_ids():
            self.dirty_tables.add("CompetitionEntry")
        self.rebuild_indexes()

    def _next_entry_row(self) -> int:
        """Next free `CompetitionEntry.bin` row id.

        Only the low 16 bits are a plain row number. Group-stage cups (EURO) pack extra
        data in the high bytes (e.g. `0x1829209c`), so `max(row_id) + 1` gave new rows
        those high bytes too, and FL 2027 then kept only those clubs in a domestic cup
        (Copa Chile showed just the 16 Primera B clubs out of 32).
        """
        return max((e.row_id & 0xFFFF for e in self.comp_entries), default=0) + 1

    def repair_entry_row_ids(self) -> int:
        """Give a plain row id to entries of leagues / knockout cups that got packed high bytes.

        Entries of group-stage competitions (`reg_type` 1 or 2, e.g. EURO) keep theirs.
        Returns how many entries were changed.
        """
        fixed = 0
        for e in self.comp_entries:
            if e.row_id <= 0xFFFF:
                continue
            comp = self.competitions.get(e.comp_id)
            if comp is None or comp.reg_types & {1, 2}:
                continue
            e.row_id = self._next_entry_row()
            fixed += 1
        return fixed

    def rebuild_indexes(self) -> None:
        self.team_squads.clear()
        self._ordered_teams.clear()
        self.player_teams.clear()
        teams = self.teams
        players_offsets = self.players._offsets
        players_cache = self.players._cache
        ts = self.team_squads
        pt = self.player_teams
        for a in self.assignments:
            tid = a.team_id
            pid = a.player_id
            if tid in teams and (pid in players_offsets or pid in players_cache):
                sq = dict.get(ts, tid)
                if sq is None:
                    sq = []
                    dict.__setitem__(ts, tid, sq)
                sq.append(a)
                plist = pt.get(pid)
                if plist is None:
                    pt[pid] = [tid]
                else:
                    plist.append(tid)
        for squad in dict.values(ts):
            squad.sort(key=lambda x: x.order)

        self.comp_teams.clear()
        self.team_comp.clear()
        by_comp: dict[int, list[CompetitionEntryRecord]] = {}
        for e in self.comp_entries:
            if e.team_id in self.teams:
                by_comp.setdefault(e.comp_id, []).append(e)
        for cid, entries in by_comp.items():
            entries.sort(key=lambda x: x.slot)
            self.comp_teams[cid] = [e.team_id for e in entries]

        # Assign each team its primary domestic league first, then national confederation group
        for cid, tids in sorted(self.comp_teams.items()):
            comp = self.competitions.get(cid)
            if comp and comp.is_league:
                for tid in tids:
                    self.team_comp.setdefault(tid, cid)
        for cid, tids in sorted(self.comp_teams.items()):
            comp = self.competitions.get(cid)
            if comp and comp.is_national_group:
                for tid in tids:
                    self.team_comp.setdefault(tid, cid)

    def country_name(self, cid: int) -> str:
        names = self.countries.get(cid)
        if not names:
            return ""
        return names[0] or next((n for n in names if n), "")

    def stadium_name(self, sid: int) -> str:
        return self.stadiums.get(sid, f"Stadium #{sid}" if sid else "-")

    def team_formation(self, team_id: int, variant: int = 0) -> list[FormationSlot]:
        key = self._tactics_by_team.get(team_id)
        if key is not None and key in self.formations:
            slots = self.formations[key][variant % 3]
            if slots:
                return slots
        # Fallback 4-2-3-1
        default_roles = (0, 2, 1, 1, 3, 4, 4, 6, 8, 7, 12)
        default_coords = (
            (5, 50), (14, 15), (12, 38), (12, 62), (14, 85),
            (22, 36), (22, 64), (32, 16), (33, 50), (32, 84), (42, 50),
        )
        return [
            FormationSlot(i, default_roles[i], default_coords[i][0], default_coords[i][1])
            for i in range(11)
        ]

    def set_team_formation(self, team_id: int, variant: int, slots: list[FormationSlot]) -> bool:
        """Update formation slots for `team_id` and `variant` (0..2) in TacticsFormation."""
        v = variant % 3
        key = self._tactics_by_team.get(team_id)
        if key is not None and key in self.formations:
            self.formations[key][v] = [
                FormationSlot(i, s.role, s.depth, s.width) for i, s in enumerate(slots[:11])
            ]
            self.dirty_tables.add("TacticsFormation")
            return True
        return False

    def order_squad_best_eleven(self, team_id: int) -> list[AssignmentRecord]:
        """Fallback when EDIT00000000 is not loaded: match best players to formation roles."""
        squad = list(dict.get(self.team_squads, team_id, []))
        if len(squad) <= 11:
            return squad
        slots = self.team_formation(team_id, 0)
        remaining = list(squad)
        starters: list[AssignmentRecord] = []
        for slot in slots[:11]:
            if not remaining:
                break
            role = slot.role
            def _score(a: AssignmentRecord) -> tuple[int, int, int]:
                p = self.players[a.player_id]
                exact = 1 if p.reg_pos == role else 0
                compat = p.pos_rating[role] if 0 <= role < len(p.pos_rating) else 0
                return (exact, compat, p.overall())
            best = max(remaining, key=_score)
            starters.append(best)
            remaining.remove(best)
        return starters + remaining

    @staticmethod
    def _line_of(role: int) -> str:
        """GK / DEF (CB LB RB) / MID (DMF CMF LMF RMF AMF) / FWD (LWF RWF SS CF)."""
        if role == 0:
            return "GK"
        if role in (1, 2, 3):
            return "DEF"
        if role in (4, 5, 6, 7, 8):
            return "MID"
        return "FWD"

    def best_eleven_for_formation(self, team_id: int) -> list[AssignmentRecord]:
        """Squad ordered as: Starting XI by formation slot, then a bench built from the formation, then the rest.

        Without EDIT00000000 FL 2027 fields `PlayerAssignment` `order` 0..10 as the Starting XI, in
        formation-slot order (the vanilla table is sorted GK, GK, GK, CB, ... so teams started with
        keepers and defenders).

        XI: every slot takes the best player *for that line* (GK / DEF / MID / FWD); a player from
        another line is only used when the line has no one left. Bench (order 11..21): the best spare
        GK, then as many spare defenders / midfielders / forwards as the XI has in each line (4-3-3 ->
        4 DEF, 3 MID, 3 FWD), each line sorted by position; short lines are filled with the best
        remaining outfielders. The rest of the squad follows grouped by position.
        """
        squad = sorted(dict.get(self.team_squads, team_id, []), key=lambda a: a.order)
        slots = self.team_formation(team_id, 0)[:11]
        if len(squad) <= len(slots) or len(slots) < 11:
            return squad

        def player(a: AssignmentRecord):
            return self.players.get(a.player_id) if a.player_id in self.players else None

        def fit(a: AssignmentRecord, role: int) -> int:
            p = player(a)
            if p is None:
                return -1000
            is_gk_slot, is_gk = role == 0, p.reg_pos == 0
            if is_gk_slot != is_gk:
                return -500
            grade = p.pos_rating[role] if 0 <= role < len(p.pos_rating) else 0
            same_line = self._line_of(p.reg_pos) == self._line_of(role)
            if p.reg_pos == role:
                return p.overall() + 3  # natural position first when ratings are close
            if same_line:
                return p.overall() - {2: 0, 1: 6}.get(grade, 15)
            # other line: only when the player is rated for the slot, and far behind line players
            return p.overall() - {2: 25, 1: 35}.get(grade, 60)

        pairs = sorted(
            ((fit(a, s.role), i, j) for i, s in enumerate(slots) for j, a in enumerate(squad)),
            reverse=True,
        )
        by_slot: dict[int, AssignmentRecord] = {}
        used: set[int] = set()
        for _, i, j in pairs:
            if i in by_slot or j in used:
                continue
            by_slot[i] = squad[j]
            used.add(j)
            if len(by_slot) == len(slots):
                break
        starters = [by_slot[i] for i in range(len(slots))]

        # --- Bench: 1 GK + (DEF, MID, FWD) counts mirroring the formation ---
        need = {"DEF": 0, "MID": 0, "FWD": 0}
        for s in slots:
            ln = self._line_of(s.role)
            if ln != "GK":
                need[ln] += 1
        spare = [(j, a) for j, a in enumerate(squad) if j not in used]

        def ovr(a: AssignmentRecord) -> int:
            p = player(a)
            return p.overall() if p is not None else -1

        def pos_of(a: AssignmentRecord) -> int:
            p = player(a)
            return p.reg_pos if p is not None else 99

        def take(line: str, count: int, pool: list) -> list:
            cand = sorted((x for x in pool if self._line_of(pos_of(x[1])) == line),
                          key=lambda x: -ovr(x[1]))[:count]
            for c in cand:
                pool.remove(c)
            return cand

        bench: list = []
        bench += take("GK", 1, spare)
        got: dict[str, list] = {}
        for ln in ("DEF", "MID", "FWD"):
            got[ln] = take(ln, need[ln], spare)
        missing = sum(need[ln] - len(got[ln]) for ln in need)
        if missing > 0:  # fill short lines with the best remaining outfielders
            extra = sorted((x for x in spare if pos_of(x[1]) != 0), key=lambda x: -ovr(x[1]))[:missing]
            for e in extra:
                spare.remove(e)
                got[self._line_of(pos_of(e[1]))].append(e)
        for ln in ("DEF", "MID", "FWD"):
            bench += sorted(got[ln], key=lambda x: (pos_of(x[1]), -ovr(x[1])))
        lines = ("GK", "DEF", "MID", "FWD")
        rest = sorted(spare, key=lambda x: (lines.index(self._line_of(pos_of(x[1]))), pos_of(x[1]), -ovr(x[1])))
        return starters + [a for _, a in bench] + [a for _, a in rest]

    def fix_starting_elevens(self, team_ids=None) -> int:
        """Write the best XI per formation into PlayerAssignment `order` for every team. Returns teams changed."""
        changed = 0
        for tid in list(team_ids if team_ids is not None else dict.keys(self.team_squads)):
            new = self.best_eleven_for_formation(tid)
            if any(a.order != idx for idx, a in enumerate(new)):
                for idx, a in enumerate(new):
                    a.order = idx
                dict.__setitem__(self.team_squads, tid, new)
                changed += 1
        if changed:
            self.dirty_tables.add("PlayerAssignment")
        return changed

    # --- Mutations ---

    def mark_team_dirty(self, team_id: int) -> None:
        if team_id in self.teams:
            self.teams[team_id].dirty = True
            self.dirty_tables.add("Team")

    def mark_player_dirty(self, player_id: int) -> None:
        if player_id in self.players:
            self.players[player_id].dirty = True
            self.dirty_tables.add("Player")

    def swap_clubs(self, tid_a: int, tid_b: int) -> bool:
        """Swap league/competition entries between two clubs."""
        if tid_a == tid_b:
            return False
        changed = False
        for e in self.comp_entries:
            if e.team_id == tid_a:
                e.team_id = tid_b
                changed = True
            elif e.team_id == tid_b:
                e.team_id = tid_a
                changed = True
        if changed:
            self.dirty_tables.add("CompetitionEntry")
            self.rebuild_indexes()
        return changed

    def move_club_to_league(self, tid: int, target_comp_id: int) -> bool:
        """Move club `tid` from its primary league to `target_comp_id`."""
        old_comp = self.team_comp.get(tid)
        if old_comp == target_comp_id:
            return False
        # Remove from old primary league
        if old_comp is not None:
            self.comp_entries = [
                e for e in self.comp_entries if not (e.team_id == tid and e.comp_id == old_comp)
            ]
            # Re-pack slots in old league
            old_list = sorted(
                (e for e in self.comp_entries if e.comp_id == old_comp), key=lambda x: x.slot
            )
            for idx, e in enumerate(old_list):
                e.slot = idx
        # Append to target league
        target_list = [e for e in self.comp_entries if e.comp_id == target_comp_id]
        next_slot = max((e.slot for e in target_list), default=-1) + 1
        next_row = self._next_entry_row()
        self.comp_entries.append(CompetitionEntryRecord(tid, next_row, target_comp_id, next_slot))
        self.dirty_tables.add("CompetitionEntry")
        self.rebuild_indexes()
        return True

    def add_player_to_team(self, player_id: int, team_id: int, shirt_num: int = 0) -> AssignmentRecord:
        squad = self.team_squads.get(team_id, [])
        for a in squad:
            if a.player_id == player_id:
                if shirt_num:
                    a.shirt_num = shirt_num
                    self.dirty_tables.add("PlayerAssignment")
                return a
        used_nums = {a.shirt_num for a in squad}
        if not shirt_num:
            for cand in range(1, 100):
                if cand not in used_nums:
                    shirt_num = cand
                    break
        next_order = len(squad)
        next_row = max((a.row_id for a in self.assignments), default=0) + 1
        pack = ((next_order & 63) << 10) | (max(0, shirt_num - 1) & 1023)
        rec = AssignmentRecord(next_row, player_id, team_id, pack)
        self.assignments.append(rec)
        self.dirty_tables.add("PlayerAssignment")
        self.rebuild_indexes()
        return rec

    def remove_player_from_team(self, player_id: int, team_id: int) -> bool:
        before = len(self.assignments)
        self.assignments = [
            a for a in self.assignments if not (a.player_id == player_id and a.team_id == team_id)
        ]
        if len(self.assignments) == before:
            return False
        # Re-pack squad order
        squad = sorted((a for a in self.assignments if a.team_id == team_id), key=lambda x: x.order)
        for idx, a in enumerate(squad):
            a.order = idx
        self.dirty_tables.add("PlayerAssignment")
        self.rebuild_indexes()
        return True

    def reorder_squad_slot(self, team_id: int, index_a: int, index_b: int) -> bool:
        squad = self.team_squads.get(team_id, [])
        if not (0 <= index_a < len(squad) and 0 <= index_b < len(squad)) or index_a == index_b:
            return False
        squad[index_a], squad[index_b] = squad[index_b], squad[index_a]
        for idx, a in enumerate(squad):
            a.order = idx
        self.dirty_tables.add("PlayerAssignment")
        return True

    def set_shirt_number(self, team_id: int, player_id: int, shirt_num: int) -> bool:
        for a in self.team_squads.get(team_id, []):
            if a.player_id == player_id:
                a.shirt_num = max(1, min(99, shirt_num))
                self.dirty_tables.add("PlayerAssignment")
                return True
        return False

    def free_agent_ids(self) -> set[int]:
        """Return set of player IDs not currently assigned to any team (fast, zero record parsing)."""
        pt = self.player_teams
        return {pid for pid in self._player_order if not pt.get(pid)}

    def free_agents(self) -> list[PlayerRecord]:
        """Return players not currently assigned to any team."""
        pt = self.player_teams
        return [
            self.players[pid]
            for pid in self._player_order
            if not pt.get(pid)
        ]

    def release_player(self, player_id: int, team_id: int | None = None) -> list[int]:
        """Remove player from `team_id` (or all teams if None). Returns affected team IDs."""
        if team_id is not None:
            return [team_id] if self.remove_player_from_team(player_id, team_id) else []
        affected = list(self.player_teams.get(player_id, []))
        for tid in affected:
            self.remove_player_from_team(player_id, tid)
        return affected

    def cups_list(self) -> list[CompetitionRecord]:
        """Return domestic, continental, and international cups (non-league competitions)."""
        out = []
        for comp in self.competitions.values():
            if comp.is_league or comp.is_national_group:
                continue
            if comp.code.startswith("CHAMPIONS_CUP_"):
                continue
            if comp.id in self.comp_teams or 3 in comp.reg_types or 2 in comp.reg_types or "CUP" in comp.code.upper():
                out.append(comp)
        out.sort(key=lambda c: c.id)
        return out

    def rename_competition(self, comp_id: int, new_name: str) -> bool:
        """Update competition name in CompetitionRegulation.bin across all main language slots."""
        comp = self.competitions.get(comp_id)
        if comp is None:
            return False
        nm = new_name.strip()
        if not nm:
            return False
        comp.name = nm
        comp.name_en = nm
        comp.name_es = nm
        updated = False
        for r in self._reg_records:
            cid = r[8] | (r[0x910] << 8)
            if cid == comp_id:
                # Write to EN (4), ES (2), ES-LATAM (7), FR (6), PT (8), TR (5)
                for slot in (2, 4, 5, 6, 7, 8):
                    _write_cstr(r, 0x14 + slot * 115, 115, nm)
                updated = True
        if updated:
            self.dirty_tables.add("CompetitionRegulation")
        return True

    def reset_competition_name(self, comp_id: int) -> bool:
        orig = self._orig_comp_names.get(comp_id)
        comp = self.competitions.get(comp_id)
        if orig is None or comp is None:
            return False
        nm_en, nm_es = orig
        comp.name = nm_es
        comp.name_en = nm_en
        comp.name_es = nm_es
        for r in self._reg_records:
            cid = r[8] | (r[0x910] << 8)
            if cid == comp_id:
                _write_cstr(r, 0x14 + 4 * 115, 115, nm_en)
                _write_cstr(r, 0x14 + 2 * 115, 115, nm_es)
                _write_cstr(r, 0x14 + 7 * 115, 115, nm_es)
        self.dirty_tables.add("CompetitionRegulation")
        return True

    def reorder_league_team(self, comp_id: int, idx_a: int, idx_b: int) -> bool:
        """Move team at `idx_a` to `idx_b` inside competition `comp_id`."""
        entries = sorted(
            (e for e in self.comp_entries if e.comp_id == comp_id and e.team_id in self.teams),
            key=lambda x: x.slot,
        )
        if not (0 <= idx_a < len(entries) and 0 <= idx_b < len(entries)) or idx_a == idx_b:
            return False
        item = entries.pop(idx_a)
        entries.insert(idx_b, item)
        for idx, e in enumerate(entries):
            e.slot = idx
        self.dirty_tables.add("CompetitionEntry")
        self.rebuild_indexes()
        return True

    def competition_order(self) -> list[int]:
        """Competition ids in the order of their rows in Competition.bin (the in-game list order)."""
        return [cid for cid in self._comp_order if cid in self.competitions]

    def comp_rank(self, comp_id: int) -> int:
        """Row index of a competition in Competition.bin (in-game list order); unknown ids sort last."""
        try:
            return self._comp_order.index(comp_id)
        except ValueError:
            return 1 << 30

    def move_competition(self, comp_id: int, delta: int | None = None, after_id: int | None = None) -> bool:
        """Move a competition row inside Competition.bin.

        `delta` shifts it by that many rows among the *other leagues* (-1 = one league up, +1 = one league
        down; cups and other rows in between are skipped). `after_id` instead puts it right after that
        competition row. Only the row order of Competition.bin changes (ids stay), so no other table is touched.
        """
        order = self.competition_order()
        if comp_id not in order:
            return False
        if after_id is not None:
            if after_id == comp_id or after_id not in order:
                return False
            order.remove(comp_id)
            order.insert(order.index(after_id) + 1, comp_id)
        elif delta:
            leagues = [c for c in order if self.competitions[c].is_league]
            if comp_id not in leagues:
                return False
            li = leagues.index(comp_id) + (1 if delta > 0 else -1)
            if not 0 <= li < len(leagues):
                return False
            target = leagues[li]
            order.remove(comp_id)
            ti = order.index(target)
            order.insert(ti + 1 if delta > 0 else ti, comp_id)
        else:
            return False
        if order == self.competition_order():
            return False
        self._comp_order = order
        self.dirty_tables.add("Competition")
        return True

    def sort_league_teams(self, comp_id: int) -> bool:
        entries = [e for e in self.comp_entries if e.comp_id == comp_id and e.team_id in self.teams]
        if len(entries) < 2:
            return False
        entries.sort(key=lambda e: self.teams[e.team_id].name.lower())
        for idx, e in enumerate(entries):
            e.slot = idx
        self.dirty_tables.add("CompetitionEntry")
        self.rebuild_indexes()
        return True

    def sort_all_leagues(self) -> int:
        count = 0
        for cid, comp in self.competitions.items():
            if comp.is_league and cid in self.comp_teams:
                if self.sort_league_teams(cid):
                    count += 1
        return count

    def add_team_to_comp(self, team_id: int, comp_id: int, remove_from_other_league: bool = True) -> bool:
        if team_id not in self.teams or comp_id not in self.competitions:
            return False
        if any(e.team_id == team_id and e.comp_id == comp_id for e in self.comp_entries):
            return False
        if remove_from_other_league:
            old_comp = self.team_comp.get(team_id)
            if old_comp is not None and old_comp != comp_id:
                self.remove_team_from_comp(team_id, old_comp)
        target_list = [e for e in self.comp_entries if e.comp_id == comp_id]
        next_slot = max((e.slot for e in target_list), default=-1) + 1
        next_row = self._next_entry_row()
        self.comp_entries.append(CompetitionEntryRecord(team_id, next_row, comp_id, next_slot))
        self.dirty_tables.add("CompetitionEntry")
        self.rebuild_indexes()
        return True

    def grow_cup_num_teams(self, comp_id: int) -> bool:
        """Raise `num_teams` (`+11`) of a pure knockout cup to its number of entries.

        Only for cups whose regulation rows are all `reg_type 3` (domestic cups such as
        Copa Chile): their bracket size is `num_teams`, so entries above it would be left
        out. Never lowers the value, and leaves group-stage cups (UCL, ...) untouched.
        """
        comp = self.competitions.get(comp_id)
        if comp is None or comp.reg_types != {3}:
            return False
        count = sum(1 for e in self.comp_entries if e.comp_id == comp_id and e.team_id in self.teams)
        want = min(255, count)
        changed = False
        for r in self._reg_records:
            if (r[8] | (r[0x910] << 8)) == comp_id and r[9] == 3 and r[11] < want:
                r[11] = want
                changed = True
        if changed:
            self.dirty_tables.add("CompetitionRegulation")
        return changed

    def add_league_to_comp(self, league_cid: int, comp_id: int) -> list[int]:
        """Enter every club of league `league_cid` into cup `comp_id` in one step.

        Clubs already in the cup are skipped (no duplicates) and keep their league.
        Returns the team IDs that were added.
        """
        if league_cid == comp_id or comp_id not in self.competitions:
            return []
        existing = {e.team_id for e in self.comp_entries if e.comp_id == comp_id}
        added: list[int] = []
        for tid in list(self.comp_teams.get(league_cid, [])):
            if tid in existing or tid not in self.teams:
                continue
            if self.add_team_to_comp(tid, comp_id, remove_from_other_league=False):
                existing.add(tid)
                added.append(tid)
        if added:
            self.grow_cup_num_teams(comp_id)
        return added

    def remove_team_from_comp(self, team_id: int, comp_id: int) -> bool:
        before = len(self.comp_entries)
        self.comp_entries = [
            e for e in self.comp_entries if not (e.team_id == team_id and e.comp_id == comp_id)
        ]
        if len(self.comp_entries) == before:
            return False
        rem = sorted((e for e in self.comp_entries if e.comp_id == comp_id), key=lambda x: x.slot)
        for idx, e in enumerate(rem):
            e.slot = idx
        self.dirty_tables.add("CompetitionEntry")
        self.rebuild_indexes()
        return True

    def create_new_team(self, source_tid: int, name: str, short_name: str, target_comp_id: int | None = None) -> TeamRecord:
        """Clone `source_tid` (Team, squad assignments, Tactics, TacticsFormation) into a brand-new Team ID."""
        src = self.teams.get(source_tid)
        if src is None:
            raise ValueError(f"Source team {source_tid} not found")
        new_tid = max(self.teams.keys(), default=100000) + 1
        raw_copy = bytearray(src.to_bytes())
        new_team = TeamRecord.from_bytes(raw_copy)
        new_team.id = new_tid
        new_team.name = name.strip()
        new_team.short_name = short_name.strip().upper()[:3]
        new_team.dirty = True
        self.teams[new_tid] = new_team
        self._team_order.append(new_tid)
        self.dirty_tables.add("Team")

        # Clone squad assignments (shares players with source team, just like PES-13-EDITOR)
        next_row = max((a.row_id for a in self.assignments), default=0) + 1
        for idx, a in enumerate(self.team_squads.get(source_tid, [])):
            self.assignments.append(AssignmentRecord(next_row, a.player_id, new_tid, a.pack))
            next_row += 1
        self.dirty_tables.add("PlayerAssignment")

        # Clone ALL Tactics rows for source_tid (every team in FL 2027 requires 2 rows in Tactics.bin!)
        src_tacs = [(k, strat) for k, club, strat in self.tactics_rows if club == source_tid]
        if src_tacs:
            next_key = max((k for k, _, _ in self.tactics_rows), default=0) + 1
            for src_key, src_strat in src_tacs:
                new_key = next_key
                next_key += 1
                self.tactics_rows.append((new_key, new_tid, src_strat))
                if new_tid not in self._tactics_by_team:
                    self._tactics_by_team[new_tid] = new_key
                self._formation_raw_order.append(new_key)
                src_variants = self.formations.get(src_key, [[], [], []])
                self.formations[new_key] = [
                    [FormationSlot(s.place, s.role, s.depth, s.width) for s in var]
                    for var in src_variants
                ]
            self.dirty_tables.add("Tactics")
            self.dirty_tables.add("TacticsFormation")

        if target_comp_id is not None and target_comp_id in self.competitions:
            self.add_team_to_comp(new_tid, target_comp_id, remove_from_other_league=False)
        else:
            self.rebuild_indexes()
        return new_team

    def next_free_comp_id(self) -> int:
        """Allocate a free competition ID (prefers 150..254 for 1-byte compatibility, then max+1)."""
        for cand in range(150, 255):
            if cand not in self.competitions:
                return cand
        return max(self.competitions.keys(), default=150) + 1

    def create_new_league(
        self,
        name: str,
        code: str,
        conf: int = 2,
        template_cid: int | None = None,
        team_ids: list[int] | None = None,
        remove_from_other_league: bool = True,
        area: int | None = None,
    ) -> CompetitionRecord:
        """Create a brand-new domestic league in Competition.bin, CompetitionRegulation.bin, and CompetitionEntry.bin."""
        nm = name.strip()
        if not nm:
            raise ValueError("League name cannot be empty")
        clean_code = re.sub(r"[^A-Z0-9_]", "_", code.strip().upper())[:27].strip("_")
        if not clean_code:
            clean_code = re.sub(r"[^A-Z0-9_]", "_", nm.upper())[:27].strip("_") or "CUSTOM_LEAGUE"

        new_cid = self.next_free_comp_id()

        # Pick template domestic league
        tpl_comp = self.competitions.get(template_cid) if template_cid is not None else None
        if tpl_comp is None:
            tpl_comp = next(
                (c for c in self.competitions.values() if c.is_league and c.conf == conf and len(c.raw) == COMP_REC),
                None,
            ) or next(
                (c for c in self.competitions.values() if c.is_league and len(c.raw) == COMP_REC),
                None,
            )

        # Build 36-byte Competition.bin record
        if tpl_comp is not None and len(tpl_comp.raw) == COMP_REC:
            c_raw = bytearray(tpl_comp.raw)
        else:
            c_raw = bytearray(COMP_REC)
            c_raw[0:3] = b"\x64\xc8\x00"
        if area is not None:
            c_raw[3] = ((area & 0x1F) << 3) | (c_raw[3] & 0x07)
        c_raw[4] = 0  # parent = 0 (top-level domestic league)
        c_raw[5] = new_cid & 0xFF
        c_raw[6] = (c_raw[6] & 0xF0) | (conf & 0x0F)
        c_raw[7] = (new_cid >> 8) & 0xFF
        _write_cstr(c_raw, 8, 28, clean_code)

        comp = CompetitionRecord(
            id=new_cid,
            code=clean_code,
            name=nm,
            name_es=nm,
            name_en=nm,
            conf=conf & 0x0F,
            flags=c_raw[6],
            parent=0,
            area=c_raw[3] >> 3,
            reg_types={4},
            raw=bytes(c_raw),
        )
        self.competitions[new_cid] = comp
        self._comp_order.append(new_cid)
        self._orig_comp_names[new_cid] = (nm, nm)
        self.dirty_tables.add("Competition")

        # Clone CompetitionRegulation.bin record (reg_type = 4, league)
        tpl_reg = None
        if tpl_comp is not None:
            for r in self._reg_records:
                if (r[8] | (r[0x910] << 8)) == tpl_comp.id and r[9] == 4:
                    tpl_reg = r
                    break
        if tpl_reg is None:
            tpl_reg = next((r for r in self._reg_records if r[9] == 4), None)

        reg_buf = bytearray(tpl_reg) if tpl_reg is not None else bytearray(REG_REC)
        used_reg_ids = {struct.unpack_from("<H", r, 2)[0] for r in self._reg_records}
        new_reg_id = next((cand for cand in NATIVE_SELECTABLE_REG_IDS if cand not in used_reg_ids), None)
        if new_reg_id is None:
            new_reg_id = (max(used_reg_ids, default=200) + 1) & 0xFFFF
        struct.pack_into("<H", reg_buf, 0, 0)  # never inherit template's lower_reg_id
        struct.pack_into("<H", reg_buf, 2, new_reg_id)
        struct.pack_into("<H", reg_buf, 4, 0)  # never inherit template's upper_reg_id
        reg_buf[8] = new_cid & 0xFF
        reg_buf[9] = 4  # league
        reg_buf[11] = max(2, min(255, len(team_ids) if team_ids else 16))
        reg_buf[0x910] = (new_cid >> 8) & 0xFF
        for slot in (2, 4, 5, 6, 7, 8):
            _write_cstr(reg_buf, 0x14 + slot * 115, 115, nm)
        self._reg_records.append(reg_buf)
        self.dirty_tables.add("CompetitionRegulation")

        # Register teams in CompetitionEntry.bin
        if team_ids:
            for tid in team_ids:
                if tid in self.teams:
                    self.add_team_to_comp(tid, new_cid, remove_from_other_league=remove_from_other_league)
        else:
            self.rebuild_indexes()
        return comp

    def set_competition_area(self, comp_id: int, area: int) -> bool:
        """Set country/flag `area` (0..31) in Competition.bin byte +3 (`area << 3`)."""
        comp = self.competitions.get(comp_id)
        if comp is None or len(comp.raw) != COMP_REC:
            return False
        buf = bytearray(comp.raw)
        buf[3] = ((area & 0x1F) << 3) | (buf[3] & 0x07)
        comp.raw = bytes(buf)
        comp.area = area & 0x1F
        self.dirty_tables.add("Competition")
        return True

    def _find_league_reg(self, comp_id: int) -> bytearray | None:
        for r in self._reg_records:
            if (r[8] | (r[0x910] << 8)) == comp_id and r[9] == 4:
                return r
        return None

    def comp_reg_id(self, comp_id: int) -> int:
        """Regulation id (CompetitionRegulation +2) of a competition, or 0 when it has no regulation."""
        for r in self._reg_records:
            if (r[8] | (r[0x910] << 8)) == comp_id:
                return struct.unpack_from("<H", r, 2)[0]
        return 0

    def _comp_id_by_reg_id(self, reg_id: int) -> int | None:
        if not reg_id:
            return None
        for r in self._reg_records:
            if struct.unpack_from("<H", r, 2)[0] == reg_id:
                return r[8] | (r[0x910] << 8)
        return None

    def get_promotion_relegation(self, comp_id: int) -> tuple[int | None, int | None]:
        """Return (upper_comp_id, lower_comp_id) for a domestic league from CompetitionRegulation.bin."""
        r = self._find_league_reg(comp_id)
        if r is None:
            return None, None
        lower_reg = struct.unpack_from("<H", r, 0)[0]
        upper_reg = struct.unpack_from("<H", r, 4)[0]
        return self._comp_id_by_reg_id(upper_reg), self._comp_id_by_reg_id(lower_reg)

    def link_promotion_relegation(self, upper_cid: int, lower_cid: int) -> bool:
        """Link `upper_cid` (D1) and `lower_cid` (D2) for Master League promotion/relegation."""
        if upper_cid == lower_cid:
            return False
        r_up = self._find_league_reg(upper_cid)
        r_lo = self._find_league_reg(lower_cid)
        if r_up is None or r_lo is None:
            return False
        up_reg_id = struct.unpack_from("<H", r_up, 2)[0]
        lo_reg_id = struct.unpack_from("<H", r_lo, 2)[0]
        struct.pack_into("<H", r_up, 0, lo_reg_id)
        struct.pack_into("<H", r_lo, 4, up_reg_id)
        self.dirty_tables.add("CompetitionRegulation")

        # Share country area byte (+3) in Competition.bin so both divisions belong to the same nation
        c_up = self.competitions.get(upper_cid)
        c_lo = self.competitions.get(lower_cid)
        if c_up is not None and c_lo is not None and len(c_up.raw) == COMP_REC and len(c_lo.raw) == COMP_REC:
            buf = bytearray(c_lo.raw)
            buf[3] = c_up.raw[3]
            c_lo.raw = bytes(buf)
            c_lo.area = c_up.area
            self.dirty_tables.add("Competition")
        return True

    def unlink_promotion_relegation(self, comp_id: int) -> bool:
        """Remove promotion/relegation links pointing to/from `comp_id`."""
        r = self._find_league_reg(comp_id)
        if r is None:
            return False
        my_reg = struct.unpack_from("<H", r, 2)[0]
        struct.pack_into("<H", r, 0, 0)
        struct.pack_into("<H", r, 4, 0)
        for other in self._reg_records:
            if struct.unpack_from("<H", other, 0)[0] == my_reg:
                struct.pack_into("<H", other, 0, 0)
            if struct.unpack_from("<H", other, 4)[0] == my_reg:
                struct.pack_into("<H", other, 4, 0)
        self.dirty_tables.add("CompetitionRegulation")
        return True

    def create_domestic_cup(
        self,
        name: str,
        code: str,
        league_cid: int,
        team_ids: list[int] | None = None,
    ) -> CompetitionRecord:
        """Create a domestic knockout cup (reg_type=3) linked to `league_cid`'s area & confederation."""
        nm = name.strip()
        if not nm:
            raise ValueError("Cup name cannot be empty")
        clean_code = re.sub(r"[^A-Z0-9_]", "_", code.strip().upper())[:27].strip("_")
        if not clean_code:
            clean_code = re.sub(r"[^A-Z0-9_]", "_", nm.upper())[:23].strip("_") + "_CUP"

        new_cid = self.next_free_comp_id()
        league = self.competitions.get(league_cid)

        # Clone template domestic cup (prefer 17 SPAIN_D1_CUP or 15 ENGLAND_D1_CUP)
        tpl_cup = self.competitions.get(17) or self.competitions.get(15) or next(
            (c for c in self.competitions.values() if 3 in c.reg_types and len(c.raw) == COMP_REC),
            None,
        )
        c_raw = bytearray(tpl_cup.raw) if (tpl_cup and len(tpl_cup.raw) == COMP_REC) else bytearray(COMP_REC)
        if league is not None and len(league.raw) == COMP_REC:
            c_raw[3] = league.raw[3]  # same country area
            c_raw[6] = (c_raw[6] & 0xF0) | (league.conf & 0x0F)
        c_raw[4] = 0
        c_raw[5] = new_cid & 0xFF
        c_raw[7] = (new_cid >> 8) & 0xFF
        _write_cstr(c_raw, 8, 28, clean_code)

        # Collect participant teams (league + any linked D1/D2)
        if team_ids is None:
            tids = list(self.comp_teams.get(league_cid, []))
            up_cid, lo_cid = self.get_promotion_relegation(league_cid)
            for extra_cid in (up_cid, lo_cid):
                if extra_cid is not None:
                    for t in self.comp_teams.get(extra_cid, []):
                        if t not in tids:
                            tids.append(t)
        else:
            tids = list(dict.fromkeys(team_ids))

        comp = CompetitionRecord(
            id=new_cid,
            code=clean_code,
            name=nm,
            name_es=nm,
            name_en=nm,
            conf=c_raw[6] & 0x0F,
            flags=c_raw[6],
            parent=0,
            area=c_raw[3] >> 3,
            reg_types={3},
            raw=bytes(c_raw),
        )
        self.competitions[new_cid] = comp
        self._comp_order.append(new_cid)
        self._orig_comp_names[new_cid] = (nm, nm)
        self.dirty_tables.add("Competition")

        # Clone knockout regulation (reg_type = 3)
        tpl_reg = None
        if tpl_cup is not None:
            for r in self._reg_records:
                if (r[8] | (r[0x910] << 8)) == tpl_cup.id and r[9] == 3:
                    tpl_reg = r
                    break
        if tpl_reg is None:
            tpl_reg = next((r for r in self._reg_records if r[9] == 3), None)

        reg_buf = bytearray(tpl_reg) if tpl_reg is not None else bytearray(REG_REC)
        max_reg_id = max((struct.unpack_from("<H", r, 2)[0] for r in self._reg_records), default=200)
        struct.pack_into("<H", reg_buf, 0, 0)
        struct.pack_into("<H", reg_buf, 2, (max_reg_id + 1) & 0xFFFF)
        struct.pack_into("<H", reg_buf, 4, 0)
        reg_buf[8] = new_cid & 0xFF
        reg_buf[9] = 3  # knockout cup
        reg_buf[11] = max(2, min(255, len(tids) if tids else 16))
        reg_buf[0x910] = (new_cid >> 8) & 0xFF
        for slot in (2, 4, 5, 6, 7, 8):
            _write_cstr(reg_buf, 0x14 + slot * 115, 115, nm)
        self._reg_records.append(reg_buf)
        self.dirty_tables.add("CompetitionRegulation")

        for tid in tids:
            if tid in self.teams:
                self.add_team_to_comp(tid, new_cid, remove_from_other_league=False)
        if not tids:
            self.rebuild_indexes()
        return comp

    def delete_team(self, team_id: int) -> bool:
        """Delete a team and clean up its assignments, competition entries, and tactics."""
        if team_id not in self.teams:
            return False
        del self.teams[team_id]
        self._team_order = [tid for tid in self._team_order if tid != team_id]
        self.dirty_tables.add("Team")

        # Remove squad assignments (players become free agents if not in another team)
        before_a = len(self.assignments)
        self.assignments = [a for a in self.assignments if a.team_id != team_id]
        if len(self.assignments) != before_a:
            self.dirty_tables.add("PlayerAssignment")

        # Remove competition entries & re-pack affected slots
        affected_comps = {e.comp_id for e in self.comp_entries if e.team_id == team_id}
        if affected_comps:
            self.comp_entries = [e for e in self.comp_entries if e.team_id != team_id]
            for cid in affected_comps:
                rem = sorted((e for e in self.comp_entries if e.comp_id == cid), key=lambda x: x.slot)
                for idx, e in enumerate(rem):
                    e.slot = idx
            self.dirty_tables.add("CompetitionEntry")

        # Remove ALL tactics & formation entries for this team (2 rows per team in FL 2027)
        self._tactics_by_team.pop(team_id, None)
        removed_keys = [k for k, club, _ in self.tactics_rows if club == team_id]
        if removed_keys:
            rem_set = set(removed_keys)
            self.tactics_rows = [(k, club, s) for k, club, s in self.tactics_rows if club != team_id]
            for k in removed_keys:
                self.formations.pop(k, None)
            self._formation_raw_order = [k for k in self._formation_raw_order if k not in rem_set]
            self.dirty_tables.add("Tactics")
            self.dirty_tables.add("TacticsFormation")

        self.rebuild_indexes()
        return True

    def delete_competition(self, comp_id: int) -> bool:
        """Delete a league or cup from Competition.bin, CompetitionRegulation.bin, and CompetitionEntry.bin."""
        if comp_id not in self.competitions:
            return False
        self.unlink_promotion_relegation(comp_id)
        del self.competitions[comp_id]
        self._comp_order = [cid for cid in self._comp_order if cid != comp_id]
        self._orig_comp_names.pop(comp_id, None)
        self.league_flags.pop(comp_id, None)
        self.dirty_tables.add("Competition")

        before_r = len(self._reg_records)
        self._reg_records = [r for r in self._reg_records if (r[8] | (r[0x910] << 8)) != comp_id]
        if len(self._reg_records) != before_r:
            self.dirty_tables.add("CompetitionRegulation")

        before_e = len(self.comp_entries)
        self.comp_entries = [e for e in self.comp_entries if e.comp_id != comp_id]
        if len(self.comp_entries) != before_e:
            self.dirty_tables.add("CompetitionEntry")

        self.rebuild_indexes()
        return True

    # --- Serialization ---

    def serialize_table(self, name: str) -> bytes:
        hdr = self._headers.get(name, b"\x00\x01\x01")
        if name == "Team":
            raw = b"".join(self.teams[tid].to_bytes() for tid in self._team_order)
        elif name == "Player":
            raw = self.players.to_raw_bytes()
        elif name == "PlayerAssignment":
            raw = b"".join(a.to_bytes() for a in self.assignments)
        elif name == "Competition":
            raw = b"".join(self.competitions[cid].raw for cid in self._comp_order if cid in self.competitions)
        elif name == "CompetitionEntry":
            raw = b"".join(e.to_bytes() for e in self.comp_entries)
        elif name == "CompetitionRegulation":
            raw = b"".join(bytes(r) for r in self._reg_records)
        elif name == "Tactics":
            raw = b"".join(
                struct.pack("<II", k, club) + (strat[:4].ljust(4, b"\0"))
                for k, club, strat in self.tactics_rows
            )
        elif name == "TacticsFormation":
            chunks = []
            for k in self._formation_raw_order:
                variants = self.formations.get(k, [[], [], []])
                for v_idx, vslots in enumerate(variants):
                    for s in vslots:
                        place = ((v_idx & 0xF) << 4) | (s.place & 0xF)
                        chunks.append(
                            struct.pack(
                                "<IIBBBB",
                                k,
                                int(s.role),
                                max(0, min(255, int(s.depth))),
                                max(0, min(255, int(s.width))),
                                place,
                                0,
                            )
                        )
            raw = b"".join(chunks)
        else:
            raise ValueError(f"Unsupported writable table: {name}")
        return wesys_pack(raw, hdr)

    COMP_TABLES = ("Competition", "CompetitionEntry", "CompetitionRegulation")
    # Tables rewritten on save when an older copy already sits in our own livecpk folder.
    # Player.bin is left out: in memory it carries the EDIT00000000 overlay.
    MIRROR_TABLES = COMP_TABLES + ("Team", "PlayerAssignment", "Tactics", "TacticsFormation")

    def stale_tables(self, out_root: str) -> set[str]:
        """pesdb tables already present in `out_root` that must be rewritten on save.

        Both tools put their own livecpk folder FIRST in sider.ini when saving.  A table left
        over in our folder from an earlier session (e.g. a Team.bin from before the other tool
        created new clubs) would then shadow the newer copy the other tool wrote, and the game
        loses those clubs ("(PT)(C)" names, blank crests -- doc 10).  The in-memory tables were
        read through the whole sider.ini stack, so rewriting them keeps the game seeing exactly
        what the editor showed.
        """
        pesdb_out = os.path.join(out_root, "common", "etc", "pesdb")
        loaded = {
            "Competition": bool(self.competitions), "CompetitionEntry": bool(self.comp_entries),
            "CompetitionRegulation": bool(self._reg_records), "Team": bool(self.teams),
            "PlayerAssignment": bool(self.assignments), "Tactics": bool(self.tactics_rows),
            "TacticsFormation": bool(self.formations),
        }
        return {t for t in self.MIRROR_TABLES
                if loaded.get(t) and os.path.isfile(os.path.join(pesdb_out, f"{t}.bin"))}

    def stale_comp_tables(self, out_root: str) -> set[str]:
        """Kept for callers of 0.2.15 / 0.0.15; same as `stale_tables`."""
        return self.stale_tables(out_root)

    def write_livecpk(self, out_root: str, tables: set[str] | None = None) -> list[str]:
        """Write modified (or specified) pesdb tables into `<out_root>/common/etc/pesdb/`."""
        to_write = tables if tables is not None else set(self.dirty_tables)
        if not to_write:
            return []
        pesdb_out = os.path.join(out_root, "common", "etc", "pesdb")
        os.makedirs(pesdb_out, exist_ok=True)
        written = []
        for name in sorted(to_write):
            if name not in (
                "Team",
                "Player",
                "PlayerAssignment",
                "Competition",
                "CompetitionEntry",
                "CompetitionRegulation",
                "Tactics",
                "TacticsFormation",
            ):
                continue
            dst = os.path.join(pesdb_out, f"{name}.bin")
            blob = self.serialize_table(name)
            with open(dst, "wb") as fh:
                fh.write(blob)
            written.append(dst)
        return written
