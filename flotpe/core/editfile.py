"""Football Life / PES 2021 Option File (`EDIT00000000`) decryptor, editor, and re-encryptor.

Uses pesXdecrypter's symmetric Mersenne Twister stream cipher (public domain).
Preserves the exact file headers, logo, description, and string table so re-encryption is 100% lossless.
"""

import os
import struct

import numpy as np

from .pesdb import P_REC, FormationSlot, PlayerRecord

HEADER = 320
FILE_HEADER = 208
KEY_SIZE = 64

P_START = 0x7C
P_MAX = 30000
T_START = 0x8ED2FC
T_SIZE = 588
R_START = 0x9D4648
R_SIZE = 284
GP_START = 0xA09880
GP_SIZE = 628
GP_LINEUP_OFF = 0x1E4
GP_VARIANT_OFFS = (0x004, 0x025, 0x046)


class _MT:
    def __init__(self, key_words: list[int]):
        mt = [0] * 624
        mt[0] = 19650218
        for i in range(1, 624):
            mt[i] = (1812433253 * (mt[i - 1] ^ (mt[i - 1] >> 30)) + i) & 0xFFFFFFFF
        i, j = 1, 0
        n = len(key_words)
        for _ in range(max(624, n)):
            mt[i] = ((mt[i] ^ ((mt[i - 1] ^ (mt[i - 1] >> 30)) * 1664525)) + key_words[j] + j) & 0xFFFFFFFF
            i += 1
            j += 1
            if i >= 624:
                mt[0] = mt[623]
                i = 1
            if j >= n:
                j = 0
        for _ in range(623):
            mt[i] = ((mt[i] ^ ((mt[i - 1] ^ (mt[i - 1] >> 30)) * 1566083941)) - i) & 0xFFFFFFFF
            i += 1
            if i >= 624:
                mt[0] = mt[623]
                i = 1
        mt[0] = 0x80000000
        self.mt = np.array(mt, dtype=np.uint32)
        self.i = 624

    def _twist(self) -> None:
        m = self.mt
        up, low = np.uint32(0x80000000), np.uint32(0x7FFFFFFF)
        mag = np.uint32(0x9908B0DF)
        for a in range(0, 623, 227):
            b = min(a + 227, 623)
            y = (m[a:b] & up) | (m[a + 1:b + 1] & low)
            src = m[(np.arange(a, b) + 397) % 624]
            m[a:b] = src ^ (y >> 1) ^ np.where(y & 1, mag, np.uint32(0))
        y = (m[623] & up) | (m[0] & low)
        m[623] = m[396] ^ (y >> 1) ^ (mag if y & 1 else np.uint32(0))
        self.i = 0

    def words(self, n: int) -> np.ndarray:
        out = np.empty(n, dtype=np.uint32)
        pos = 0
        while pos < n:
            if self.i >= 624:
                self._twist()
            take = min(624 - self.i, n - pos)
            y = self.mt[self.i:self.i + take].copy()
            y ^= y >> np.uint32(11)
            y ^= (y << np.uint32(7)) & np.uint32(0x9D2C5680)
            y ^= (y << np.uint32(15)) & np.uint32(0xEFC60000)
            y ^= y >> np.uint32(18)
            out[pos:pos + take] = y
            pos += take
            self.i += take
        return out


def _rol(a, s):
    return (a << np.uint32(s)) | (a >> np.uint32(32 - s))


def _ror(a, s):
    return (a >> np.uint32(s)) | (a << np.uint32(32 - s))


def _l32(a: int, s: int) -> int:
    return ((a << s) | (a >> (32 - s))) & 0xFFFFFFFF


def _r32(a: int, s: int) -> int:
    return ((a >> s) | (a << (32 - s))) & 0xFFFFFFFF


def crypt_stream(key: bytes, data: bytes) -> bytes:
    n = len(data)
    nw = (n + 3) // 4
    mt = _MT(list(struct.unpack("<16I", key)))
    c = mt.words(4)
    r = mt.words(nw)
    full = np.concatenate([np.zeros(4, dtype=np.uint32), r])
    k = r.copy()
    k ^= _ror(full[3:3 + nw], 13)
    k ^= _ror(full[2:2 + nw], 6)
    k ^= _rol(full[1:1 + nw], 5)
    k ^= _ror(full[0:nw], 10)
    c0, c1, c2, c3 = (int(x) for x in c)
    rl = [int(x) for x in r[:4]]
    for i in range(min(4, nw)):
        k[i] = (rl[i] ^ c3 ^ c2 ^ c1 ^ c0) & 0xFFFFFFFF
        c0, c1, c2, c3 = _r32(c1, 15), _l32(c2, 11), _l32(c3, 7), _r32(rl[i], 13)
    ks = k.tobytes()[:n]
    return (np.frombuffer(bytes(data), dtype=np.uint8) ^ np.frombuffer(ks, dtype=np.uint8)).tobytes()


def _xor_rep(out: bytes, inp: bytes) -> bytes:
    buf = bytearray(out)
    for i, b in enumerate(inp):
        buf[i & 63] ^= b
    return bytes(buf)


def _rev_longs(k: bytes) -> bytes:
    return b"".join(k[i * 8:i * 8 + 8][::-1] for i in range(8))


def _xor_long(b: bytes, p: int) -> bytes:
    return b"".join(struct.pack("<Q", struct.unpack_from("<Q", b, i * 8)[0] ^ p) for i in range(8))


def _headers(raw: bytes, key: bytes) -> tuple[bytes, bytes]:
    hk = _xor_rep(raw[256:320], _rev_longs(key))
    eh = crypt_stream(hk, raw[:HEADER])
    eh = eh[:256] + raw[256:320]
    rk = _xor_rep(eh[:64], eh[64:320])
    fh = crypt_stream(_xor_long(rk, FILE_HEADER), raw[HEADER:HEADER + FILE_HEADER])
    return rk, fh


def key_fits(raw: bytes, key: bytes) -> bool:
    if len(raw) < HEADER + FILE_HEADER or len(key) != KEY_SIZE:
        return False
    _, fh = _headers(raw, key)
    ds, ls, dsc, sl = struct.unpack_from("<4I", fh, 64)
    return HEADER + FILE_HEADER + ds + ls + dsc + sl * 2 == len(raw)


def find_key(blob: bytes, raw: bytes) -> bytes | None:
    if len(blob) == KEY_SIZE:
        return blob if key_fits(raw, blob) else None
    tried = set()
    for off in [14080] + list(range(0, len(blob) - KEY_SIZE + 1, 8)):
        if off in tried or off + KEY_SIZE > len(blob):
            continue
        tried.add(off)
        k = blob[off:off + KEY_SIZE]
        if len(set(k)) < 24:
            continue
        if key_fits(raw, k):
            return k
    return None


def _cstr(b: bytes | bytearray) -> str:
    return bytes(b).split(b"\0", 1)[0].decode("utf-8", errors="replace").strip()


class EditFile:
    """Decrypted & editable EDIT00000000 container."""

    def __init__(self, path: str, key: bytes):
        self.path = path
        with open(path, "rb") as fh:
            raw = fh.read()
        real_key = find_key(key, raw)
        if real_key is None:
            raise ValueError("Key does not match this EDIT00000000 file")
        self.key = real_key
        self._raw_file = bytearray(raw)
        rk, fh_bytes = _headers(raw, real_key)
        ds, ls, dsc, sl = struct.unpack_from("<4I", fh_bytes, 64)
        self._rk = rk
        self._data_off = HEADER + FILE_HEADER + dsc + ls
        self._data_len = ds
        self.data = bytearray(crypt_stream(_xor_long(rk, 2), raw[self._data_off:self._data_off + ds]))

        if len(self.data) < R_START:
            raise ValueError("Unexpected EDIT00000000 layout")

        self.edited_player_count = struct.unpack_from("<H", self.data, 0x60)[0]
        self.team_count = struct.unpack_from("<H", self.data, 0x64)[0]

        self.player_slots: dict[int, int] = {}  # player_id -> slot index
        self.players: dict[int, PlayerRecord] = {}
        for i in range(min(self.edited_player_count, P_MAX)):
            off = P_START + i * P_REC
            rec = self.data[off:off + P_REC]
            pid = struct.unpack_from("<I", rec, 8)[0]
            if pid:
                self.player_slots[pid] = i
                self.players[pid] = PlayerRecord.from_bytes(rec)

        self.team_slots: dict[int, int] = {}  # team_id -> slot index
        self.teams: dict[int, tuple[str, str]] = {}  # team_id -> (name, short_name)
        for i in range(self.team_count):
            off = T_START + i * T_SIZE
            tid = struct.unpack_from("<I", self.data, off)[0]
            name = _cstr(self.data[off + 104:off + 174])
            short = _cstr(self.data[off + 174:off + 178])
            self.team_slots[tid] = i
            self.teams[tid] = (name, short)

        self.squad_slots: dict[int, int] = {}
        self.squads: dict[int, list[tuple[int, int]]] = {}
        for i in range(self.team_count):
            off = R_START + i * R_SIZE
            if off + R_SIZE > len(self.data):
                break
            tid = struct.unpack_from("<I", self.data, off)[0]
            if tid not in self.teams:
                break
            ids = struct.unpack_from("<40I", self.data, off + 4)
            nums = struct.unpack_from("<40H", self.data, off + 164)
            self.squad_slots[tid] = i
            self.squads[tid] = [(pid, num) for pid, num in zip(ids, nums) if pid]

        # Game Plans: 3 formation variants + 40-byte lineup index permutation at +0x1E4
        self.gp_slots: dict[int, int] = {}
        self.gp_formations: dict[int, list[list[FormationSlot]]] = {}
        self.gp_lineup_order: dict[int, list[int]] = {}
        for i in range(self.team_count):
            off = GP_START + i * GP_SIZE
            if off + GP_SIZE > len(self.data):
                break
            tid = struct.unpack_from("<I", self.data, off)[0]
            if tid not in self.teams:
                continue
            self.gp_slots[tid] = i
            variants: list[list[FormationSlot]] = []
            for voff in GP_VARIANT_OFFS:
                roles = self.data[off + voff:off + voff + 11]
                coords = self.data[off + voff + 11:off + voff + 33]
                vslots = [
                    FormationSlot(place=k, role=roles[k], depth=coords[k * 2], width=coords[k * 2 + 1])
                    for k in range(11)
                ]
                variants.append(vslots)
            self.gp_formations[tid] = variants
            self.gp_lineup_order[tid] = list(self.data[off + GP_LINEUP_OFF:off + GP_LINEUP_OFF + 40])

    def ordered_squad(self, team_id: int) -> list[tuple[int, int]]:
        """Return [(player_id, shirt_num), ...] in actual Game Plan order (0..10 = Starting XI)."""
        raw_sq = self.squads.get(team_id)
        if not raw_sq:
            return []
        order = self.gp_lineup_order.get(team_id)
        if not order:
            return list(raw_sq)
        seen = set()
        out = []
        for idx in order:
            if 0 <= idx < len(raw_sq) and idx not in seen:
                out.append(raw_sq[idx])
                seen.add(idx)
        for idx, item in enumerate(raw_sq):
            if idx not in seen:
                out.append(item)
        return out

    def put_player(self, player: PlayerRecord) -> None:
        raw = player.to_bytes()
        slot = self.player_slots.get(player.id)
        if slot is None:
            if self.edited_player_count >= P_MAX:
                raise ValueError("EDIT00000000 edited player table is full (30,000)")
            slot = self.edited_player_count
            self.edited_player_count += 1
            struct.pack_into("<H", self.data, 0x60, self.edited_player_count)
            self.player_slots[player.id] = slot
        off = P_START + slot * P_REC
        self.data[off:off + P_REC] = raw
        self.players[player.id] = player

    def put_team_name(self, team_id: int, name: str, short_name: str) -> bool:
        slot = self.team_slots.get(team_id)
        if slot is None:
            return False
        off = T_START + slot * T_SIZE
        enc = name.encode("utf-8")[:69]
        self.data[off + 104:off + 174] = enc + b"\0" * (70 - len(enc))
        enc_s = short_name.upper().encode("utf-8")[:3]
        self.data[off + 174:off + 178] = enc_s + b"\0" * (4 - len(enc_s))
        self.teams[team_id] = (name, short_name)
        return True

    def put_squad(self, team_id: int, squad: list[tuple[int, int]]) -> bool:
        slot = self.squad_slots.get(team_id)
        if slot is None:
            return False
        off = R_START + slot * R_SIZE
        trimmed = squad[:40]
        ids = [pid for pid, _ in trimmed] + [0] * (40 - len(trimmed))
        nums = [num for _, num in trimmed] + [0] * (40 - len(trimmed))
        struct.pack_into("<40I", self.data, off + 4, *ids)
        struct.pack_into("<40H", self.data, off + 164, *nums)
        self.squads[team_id] = list(trimmed)
        # Since `squad` is already in Game Plan Starting XI order, set lineup_order = 0..39
        gp_slot = self.gp_slots.get(team_id)
        if gp_slot is not None:
            gp_off = GP_START + gp_slot * GP_SIZE + GP_LINEUP_OFF
            identity = list(range(40))
            self.data[gp_off:gp_off + 40] = bytes(identity)
            self.gp_lineup_order[team_id] = identity
        return True

    def put_gameplan_formation(self, team_id: int, variant: int, slots: list[FormationSlot]) -> bool:
        gp_slot = self.gp_slots.get(team_id)
        if gp_slot is None:
            return False
        v = variant % len(GP_VARIANT_OFFS)
        off = GP_START + gp_slot * GP_SIZE + GP_VARIANT_OFFS[v]
        roles = bytes(max(0, min(12, int(s.role))) for s in slots[:11])
        coords = bytearray()
        for s in slots[:11]:
            coords.append(max(2, min(48, int(s.depth))))
            coords.append(max(2, min(98, int(s.width))))
        self.data[off:off + 11] = roles
        self.data[off + 11:off + 33] = coords
        if team_id in self.gp_formations:
            self.gp_formations[team_id][v] = [
                FormationSlot(i, s.role, s.depth, s.width) for i, s in enumerate(slots[:11])
            ]
        return True

    def encrypt_bytes(self) -> bytes:
        enc_data = crypt_stream(_xor_long(self._rk, 2), bytes(self.data))
        out = bytearray(self._raw_file)
        out[self._data_off:self._data_off + self._data_len] = enc_data
        return bytes(out)

    def save(self, dst_path: str | None = None) -> str:
        target = dst_path or self.path
        blob = self.encrypt_bytes()
        os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
        with open(target, "wb") as fh:
            fh.write(blob)
        return target


def decrypt_save_file(src_path: str, dst_path: str, key_blob: bytes) -> int:
    """Decrypt any FL 2027 / PES 2021 save file (EDIT00000000, SYSTEM00000000, ML, BAL) to a raw `.dec` payload."""
    with open(src_path, "rb") as fh:
        raw = fh.read()
    real_key = find_key(key_blob, raw)
    if real_key is None:
        raise ValueError("Key does not match this save file")
    rk, fh_bytes = _headers(raw, real_key)
    ds, ls, dsc, _ = struct.unpack_from("<4I", fh_bytes, 64)
    data_off = HEADER + FILE_HEADER + dsc + ls
    dec = crypt_stream(_xor_long(rk, 2), raw[data_off:data_off + ds])
    with open(dst_path, "wb") as fh:
        fh.write(dec)
    return len(dec)


def encrypt_save_file(dec_path: str, template_enc_path: str, dst_path: str, key_blob: bytes) -> int:
    """Re-encrypt a `.dec` payload back into a valid FL 2027 / PES 2021 save file using `template_enc_path` headers."""
    with open(template_enc_path, "rb") as fh:
        raw = fh.read()
    with open(dec_path, "rb") as fh:
        dec = fh.read()
    real_key = find_key(key_blob, raw)
    if real_key is None:
        raise ValueError("Key does not match template save file")
    rk, fh_bytes = _headers(raw, real_key)
    ds, ls, dsc, _ = struct.unpack_from("<4I", fh_bytes, 64)
    if len(dec) != ds:
        raise ValueError(f"Decrypted payload size ({len(dec)}) does not match template data size ({ds})")
    data_off = HEADER + FILE_HEADER + dsc + ls
    enc = crypt_stream(_xor_long(rk, 2), dec)
    out = bytearray(raw)
    out[data_off:data_off + ds] = enc
    with open(dst_path, "wb") as fh:
        fh.write(out)
    return len(out)
