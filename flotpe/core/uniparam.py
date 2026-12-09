"""UniformParameter.bin + UniColor.bin (PES 2021 / Football Life kit definitions).

Why this exists: Sider's ``kits.lua`` asks ``ctx.kits.get(team_id, 0)`` for a team's kit info.
Sider answers from the game's ``UniformParameter.bin`` archive, looking the kit definition up by
its *name*.  A club with no entry there is treated as "unlicensed" and Kitserver disables its
kits ("we have kitserver kits for: <tid>, but the team is unlicensed. Disabling kits."), so a
newly created club wears the plain fallback kit even with a correct ``map.txt`` and ``order.ini``.

Format (verified against FL Mod Studio ``tools/mkkits.py``, Matozanato, FL Mod Studio License):

* The file may be wrapped in a ``WESYS`` zlib container (3-byte prefix + ``WESYS`` +
  ``u32 compressed size`` + ``u32 raw size`` + zlib data).  The prefix is kept on re-pack.
* Raw archive::

      0x00  u32  entry count N
      0x04  u32  8 (start of the index)
      0x08  N x 12 B  (u32 blob offset, u32 blob size, u32 name offset)
      ...   NUL-terminated ASCII names, padded to 16 bytes
      ...   blobs

* Entry names are ``<num><TAG><kind>.bin`` where the engine derives ``num`` and ``TAG`` from the
  team id (see :func:`kit_key`).  Kit definitions with textures are 120 bytes
  (``<kind>_realUni``: 5 RGB colour triples at ``+4``, five 16-byte texture names at ``+40``);
  plain unlicensed definitions are 96 bytes.
* **Team ids are not used as-is**: ``num = tid & 0x23FFF`` and ``TAG = TAGS[(tid >> 14) & 7]``.
  Club 71582 (a typical new FL club id) is looked up as ``6046/6046_ACL_1st_realUni.bin``,
  never as ``71582/71582_DEF_1st_realUni.bin``.
* Entry order matters: a club's kits must be in the order 1st, 2nd, 3rd, 4th, GK1st, GK2nd
  (with the 3rd after GK1st only two kits could be picked in FL).

UniColor.bin (same folder): 85-byte records sorted by team id -- ``u32 team id``, ``u8 kit
count``, then 10 slots of ``u16 kind`` + shirt RGB + second RGB (unused slots ``0000`` +
``FF``*6).  The kit menus offer as many kits as the count says.
"""

from __future__ import annotations

import struct
import zlib

TEAM_UNI_DIR = "common/character0/model/character/uniform/team/"
UNIPARAM_PATH = TEAM_UNI_DIR + "UniformParameter.bin"
UNICOLOR_PATH = TEAM_UNI_DIR + "UniColor.bin"

TAGS = ("_DEF_", "_LB_", "_LBN_", "_JL_", "_ACL_", "_SDA_", "_SDN_", "_DEF_")

# Order the engine expects inside the archive for one club (player kits before the GK's).
KIND_ORDER = (
    "1st_realUni", "2nd_realUni", "3rd_realUni", "4th_realUni", "GK1st_realUni", "GK2nd_realUni",
    "1st", "2nd", "3rd", "4th", "GK1st", "GK2nd",
)

# UniColor kind codes (verified for 1st/2nd/3rd/GK1st only).
UC_REC = 85
UC_SLOTS = 10
UC_KIND = {"1st": 0, "2nd": 1, "3rd": 2, "GK1st": 16}

REALUNI_SIZE = 120
NAMES_AT = 40


def kit_key(tid: int) -> tuple[int, str]:
    """(folder number, entry name prefix) the engine and Sider use for team id ``tid``."""
    num = tid & 0x23FFF
    return num, f"{num}{TAGS[(tid >> 14) & 7]}"


def entry_name(tid: int, kind: str) -> str:
    """Archive entry name, e.g. ``entry_name(71582, '1st_realUni') -> '6046_ACL_1st_realUni.bin'``."""
    return f"{kit_key(tid)[1]}{kind}.bin"


def loose_path(tid: int, kind: str) -> str:
    """Inner path of the loose per-club definition file."""
    num, _ = kit_key(tid)
    return f"{TEAM_UNI_DIR}{num}/{entry_name(tid, kind)}"


def _kind_rank(kind: str) -> int:
    try:
        return KIND_ORDER.index(kind)
    except ValueError:
        return len(KIND_ORDER)


def wesys_unpack(data: bytes) -> tuple[bytes, bytes | None]:
    """-> (raw bytes, 3-byte WESYS prefix or None if the file was not wrapped)."""
    if len(data) >= 16 and data[3:8] == b"WESYS":
        csz, usz = struct.unpack_from("<II", data, 8)
        raw = zlib.decompress(data[16:16 + csz])
        if len(raw) != usz:
            raise ValueError("WESYS: size mismatch")
        return raw, data[:3]
    return data, None


def wesys_pack(raw: bytes, prefix: bytes | None) -> bytes:
    if prefix is None:
        return raw
    c = zlib.compress(raw, 9)
    return prefix + b"WESYS" + struct.pack("<II", len(c), len(raw)) + c


class UniformParameter:
    """In-memory UniformParameter.bin: ordered list of (name, blob)."""

    def __init__(self, items: list[tuple[str, bytes]] | None = None, prefix: bytes | None = None):
        self.items: list[tuple[str, bytes]] = list(items or [])
        self.prefix = prefix

    @classmethod
    def parse(cls, data: bytes) -> "UniformParameter":
        raw, prefix = wesys_unpack(data)
        if len(raw) < 8:
            raise ValueError("UniformParameter.bin too small")
        count, idx = struct.unpack_from("<II", raw, 0)
        if idx != 8 or 8 + count * 12 > len(raw):
            raise ValueError(f"UniformParameter.bin: unexpected header ({count}, {idx})")
        items = []
        for i in range(count):
            off, size, noff = struct.unpack_from("<III", raw, 8 + i * 12)
            end = raw.index(b"\0", noff)
            items.append((raw[noff:end].decode("ascii", "replace"), raw[off:off + size]))
        return cls(items, prefix)

    def names(self) -> set[str]:
        return {n for n, _ in self.items}

    def get(self, name: str) -> bytes | None:
        for n, b in self.items:
            if n == name:
                return b
        return None

    def team_entries(self, tid: int) -> dict[str, bytes]:
        """{kind: blob} of the entries the engine reads for ``tid``."""
        stem = kit_key(tid)[1]
        out = {}
        for n, b in self.items:
            if n.startswith(stem) and n.endswith(".bin"):
                kind = n[len(stem):-4]
                if kind in KIND_ORDER:
                    out[kind] = b
        return out

    def has_team(self, tid: int) -> bool:
        return bool(self.team_entries(tid))

    def set_team(self, tid: int, blobs: dict[str, bytes]) -> None:
        """Replace every entry of ``tid`` with ``blobs`` ({kind: blob}), appended in engine order."""
        stem = kit_key(tid)[1]
        mine = {entry_name(tid, k) for k in KIND_ORDER}
        self.items = [(n, b) for n, b in self.items if not (n.startswith(stem) and n in mine)]
        for kind in sorted(blobs, key=_kind_rank):
            self.items.append((entry_name(tid, kind), bytes(blobs[kind])))

    def build(self) -> bytes:
        index_end = 8 + len(self.items) * 12
        names = bytearray()
        name_at: dict[str, int] = {}
        for name, _ in self.items:
            if name not in name_at:
                name_at[name] = index_end + len(names)
                names += name.encode("ascii") + b"\0"
        while len(names) % 16:
            names += b"\0"
        at = index_end + len(names)
        out = bytearray(struct.pack("<II", len(self.items), 8))
        blobs = bytearray()
        for name, b in self.items:
            out += struct.pack("<III", at, len(b), name_at[name])
            blobs += b
            at += len(b)
        return wesys_pack(bytes(out + names + blobs), self.prefix)


def colours_of(blob: bytes) -> list[tuple[int, int, int]]:
    """The 5 RGB triples of a kit definition; [0] shirt, [1] second colour."""
    return [tuple(blob[4 + 3 * k:7 + 3 * k]) for k in range(5)]  # type: ignore[misc]


def painted(blob: bytes, shirt: tuple[int, int, int] | None, second: tuple[int, int, int] | None) -> bytes:
    """Blob with its shirt / second colours replaced (menus and scoreboards read these)."""
    b = bytearray(blob)
    for k, rgb in enumerate((shirt, second)):
        if rgb:
            b[4 + 3 * k:7 + 3 * k] = bytes(rgb)
    return bytes(b)


def with_textures(blob: bytes, names: list[str]) -> bytes:
    """Blob with the 5 texture names (kit, back, chest, leg, name) at +40; empty keeps the old one."""
    b = bytearray(blob)
    for k, txt in enumerate(names[:5]):
        if txt:
            enc = txt.encode("ascii")[:15]
            b[NAMES_AT + 16 * k:NAMES_AT + 16 * (k + 1)] = enc + b"\0" * (16 - len(enc))
    return bytes(b)


class UniColor:
    """In-memory UniColor.bin: {team id: 85-byte record}."""

    def __init__(self, recs: dict[int, bytes], prefix: bytes | None = None):
        self.recs = recs
        self.prefix = prefix

    @classmethod
    def parse(cls, data: bytes) -> "UniColor":
        raw, prefix = wesys_unpack(data)
        if len(raw) % UC_REC:
            raise ValueError(f"UniColor.bin: {len(raw)} bytes is not a multiple of {UC_REC}")
        recs = {struct.unpack_from("<I", raw, i)[0]: raw[i:i + UC_REC] for i in range(0, len(raw), UC_REC)}
        return cls(recs, prefix)

    def set_team(self, tid: int, blobs: dict[str, bytes]) -> bool:
        """Write a record for ``tid`` from its kit definitions. Returns False if no known kind."""
        kinds = [k for k in sorted(blobs, key=_kind_rank) if k.replace("_realUni", "") in UC_KIND]
        seen, uniq = set(), []
        for k in kinds:
            base = k.replace("_realUni", "")
            if base not in seen:
                seen.add(base)
                uniq.append(k)
        uniq = uniq[:UC_SLOTS]
        if not uniq:
            return False
        out = bytearray(struct.pack("<IB", tid, len(uniq)))
        for i in range(UC_SLOTS):
            if i < len(uniq):
                c = colours_of(blobs[uniq[i]])
                out += struct.pack("<H", UC_KIND[uniq[i].replace("_realUni", "")]) + bytes(c[0]) + bytes(c[1])
            else:
                out += bytes(2) + b"\xff" * 6
        self.recs[tid] = bytes(out)
        return True

    def build(self) -> bytes:
        return wesys_pack(b"".join(self.recs[t] for t in sorted(self.recs)), self.prefix)
