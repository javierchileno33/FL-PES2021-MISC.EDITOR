"""Full binary reader & writer for PES 2021 / SP Football Life `common/etc/pesdb/*.bin` tables.

Every record preserves its original raw bytes so edits only touch the modified fields and are 100% lossless.
"""

import math
import os
import re
import struct
import zlib
from dataclasses import dataclass, field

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
    def from_bytes(cls, rec: bytes) -> "PlayerRecord":
        raw = bytearray(rec)
        v = int.from_bytes(raw, "little")
        pid = struct.unpack_from("<I", raw, 8)[0]
        names = [_cstr(raw, 68 + 61 * k, 61) for k in range(4)]
        return cls(
            id=pid,
            names=names,
            reg_pos=_get_bits(v, 434, 4),
            height=_get_bits(v, 216, 7) + 100,
            weight=_get_bits(v, 256, 7) + 30,
            age=_get_bits(v, 408, 6) + 15,
            nation=_get_bits(v, 233, 9),
            foot=_get_bits(v, 514, 1),
            weak_use=_get_bits(v, 454, 2),
            weak_acc=_get_bits(v, 462, 2),
            form=_get_bits(v, 438, 3),
            injury=_get_bits(v, 458, 2),
            style=_get_bits(v, 155, 5),
            pos_rating=[_get_bits(v, b, 2) for b in POS_BITS],
            abil=[_get_bits(v, b, 6) + 40 for b in ABIL_BITS],
            skill=[_get_bits(v, b, 1) == 1 for b in SKILL_BITS],
            raw=raw,
        )

    def to_bytes(self) -> bytes:
        buf = bytearray(self.raw)
        v = int.from_bytes(buf, "little")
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
        buf[:] = v.to_bytes(P_REC, "little")
        struct.pack_into("<I", buf, 8, self.id)
        for k in range(4):
            _write_cstr(buf, 68 + 61 * k, 61, self.names[k])
        self.raw = buf
        return bytes(buf)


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


class PesDatabase:
    """In-memory FL 2027 / PES 2021 database loaded from pesdb folder or GameFiles."""

    def __init__(self, source):
        """`source`: either a directory path containing Team.bin/Player.bin or a GameFiles instance."""
        self.source = source
        self.pesdb_dir = source if isinstance(source, str) else None
        self._headers: dict[str, bytes] = {}
        self.players: dict[int, PlayerRecord] = {}
        self._player_order: list[int] = []
        self.teams: dict[int, TeamRecord] = {}
        self._team_order: list[int] = []
        self.assignments: list[AssignmentRecord] = []
        self.countries: dict[int, list[str]] = {}
        self.stadiums: dict[int, str] = {}
        self.competitions: dict[int, CompetitionRecord] = {}
        self._reg_records: list[bytearray] = []
        self._orig_comp_names: dict[int, tuple[str, str]] = {}
        self.comp_entries: list[CompetitionEntryRecord] = []
        self.tactics_rows: list[tuple[int, int, bytes]] = []
        self.formations: dict[int, list[list[FormationSlot]]] = {}
        self._formation_raw_order: list[int] = []

        # Derived indexes
        self.team_squads: dict[int, list[AssignmentRecord]] = {}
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

        for off in range(0, len(p_raw) - P_REC + 1, P_REC):
            p = PlayerRecord.from_bytes(p_raw[off:off + P_REC])
            self.players[p.id] = p
            self._player_order.append(p.id)

        for off in range(0, len(t_raw) - T_REC + 1, T_REC):
            t = TeamRecord.from_bytes(t_raw[off:off + T_REC])
            self.teams[t.id] = t
            self._team_order.append(t.id)

        for off in range(0, len(a_raw) - A_REC + 1, A_REC):
            row_id, pid, tid, pack = struct.unpack_from("<IIII", a_raw, off)
            self.assignments.append(AssignmentRecord(row_id, pid, tid, pack))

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

        ent_raw = self._read_table("CompetitionEntry")
        if ent_raw:
            for off in range(0, len(ent_raw) - ENTRY_REC + 1, ENTRY_REC):
                team_id, row_id, cs = struct.unpack_from("<III", ent_raw, off)
                comp_id = (cs & 0xFF) | ((cs >> 24) << 8)
                slot = (cs >> 8) & 0xFFFF
                self.comp_entries.append(CompetitionEntryRecord(team_id, row_id, comp_id, slot))

        tac_raw = self._read_table("Tactics")
        form_raw = self._read_table("TacticsFormation")
        if tac_raw and form_raw:
            for off in range(0, len(tac_raw) - TAC_REC + 1, TAC_REC):
                key, club, strat = (
                    struct.unpack_from("<I", tac_raw, off)[0],
                    struct.unpack_from("<I", tac_raw, off + 4)[0],
                    tac_raw[off + 8:off + 12],
                )
                self.tactics_rows.append((key, club, strat))
            for off in range(0, len(form_raw) - FORM_REC + 1, FORM_REC):
                k, role, depth, width, place = struct.unpack_from("<IIBBB", form_raw, off)
                if k not in self.formations:
                    self._formation_raw_order.append(k)
                variants = self.formations.setdefault(k, [[], [], []])
                variants[(place >> 4) % 3].append(FormationSlot(place & 15, role, depth, width))
            for variants in self.formations.values():
                for v in variants:
                    v.sort(key=lambda s: s.place)

        self.rebuild_indexes()

    def rebuild_indexes(self) -> None:
        self.team_squads.clear()
        self.player_teams.clear()
        for a in self.assignments:
            if a.team_id in self.teams and a.player_id in self.players:
                self.team_squads.setdefault(a.team_id, []).append(a)
                self.player_teams.setdefault(a.player_id, []).append(a.team_id)
        for squad in self.team_squads.values():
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
        for key, club, _ in self.tactics_rows:
            if club == team_id and key in self.formations:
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
        for key, club, _ in self.tactics_rows:
            if club == team_id and key in self.formations:
                self.formations[key][v] = [
                    FormationSlot(i, s.role, s.depth, s.width) for i, s in enumerate(slots[:11])
                ]
                self.dirty_tables.add("TacticsFormation")
                return True
        return False

    def order_squad_best_eleven(self, team_id: int) -> list[AssignmentRecord]:
        """Fallback when EDIT00000000 is not loaded: match best players to formation roles."""
        squad = list(self.team_squads.get(team_id, []))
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
        next_row = max((e.row_id for e in self.comp_entries), default=0) + 1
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

    def free_agents(self) -> list[PlayerRecord]:
        """Return players not currently assigned to any team."""
        return [
            self.players[pid]
            for pid in self._player_order
            if pid in self.players and not self.player_teams.get(pid)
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
        next_row = max((e.row_id for e in self.comp_entries), default=0) + 1
        self.comp_entries.append(CompetitionEntryRecord(team_id, next_row, comp_id, next_slot))
        self.dirty_tables.add("CompetitionEntry")
        self.rebuild_indexes()
        return True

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

        # Clone Tactics + TacticsFormation
        src_tac = next(((k, strat) for k, club, strat in self.tactics_rows if club == source_tid), None)
        if src_tac is not None:
            src_key, src_strat = src_tac
            new_key = max((k for k, _, _ in self.tactics_rows), default=0) + 1
            self.tactics_rows.append((new_key, new_tid, src_strat))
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

    # --- Serialization ---

    def serialize_table(self, name: str) -> bytes:
        hdr = self._headers.get(name, b"\x00\x01\x01")
        if name == "Team":
            raw = b"".join(self.teams[tid].to_bytes() for tid in self._team_order)
        elif name == "Player":
            raw = b"".join(self.players[pid].to_bytes() for pid in self._player_order)
        elif name == "PlayerAssignment":
            raw = b"".join(a.to_bytes() for a in self.assignments)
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
