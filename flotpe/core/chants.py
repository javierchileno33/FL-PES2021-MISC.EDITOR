"""Team chants (cánticos) of SP Football Life 2027 / PES 2021.

Where they live (doc 11 §2 of FL-PES-2021-CONOCIMIENTO):
- Audio: Data\\dt44_all.cpk -> common/sound/match/acb/chant/CHANT.acb (CRI @UTF cue list) +
  common/sound/match/awb/chant/CHANT.awb (AFS2, ~1.9 GB, one CRI HCA clip per song).
  Cue names: SP_R<team id 4 digits>_<song>A = club/national chant, SP_M<nnnn>_... = generic songs,
  SP_P<player id 6>_... = player chants (not handled here).
- Which team sings what: common/sound/match/ChantList.bin ("SECD"), little endian:
    0x00  "SECD", u8[4] version, u16 2, u16 1
    0x0C  u32 team count N, u32 slot count S, u32 record count R, 8 bytes 0
    0x20  N+1 team rows of 16 bytes: u32 team id, u32 first slot, u16 a (2), u16 level, u32 flag
          (sorted by team id; the last row is a 0xFFFFFFFF sentinel whose first slot = S; a team's slot
          count = next row's first slot - its own first slot)
    then  S slots of 8 bytes: u32 slot flags (0x481 clubs, 0 generic), u32 record index
    then  R records of 144 bytes: 32-byte cue name, 48 zero bytes, 16-byte tag (e.g. "COLO_01"), 48 zero.
  Team 11001 holds the generic songs (SP_M...). A team that is not in the list gets no own chants.

Changing a team's chants = giving it copies of another team's records (same cue names, so the same
audio in CHANT.awb). The file is rebuilt (slots/records renumbered) and written to livecpk, never to the CPK.
"""

from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass, field

from .callnames import Commentary, _cpk_file, _livecpk_file, _Src
from .cpk import read_utf

CHANTLIST = "common/sound/match/ChantList.bin"
CHANT_ACB = "common/sound/match/acb/chant/CHANT.acb"
CHANT_AWB = "common/sound/match/awb/chant/CHANT.awb"
CHANT_CPK = "dt44_all.cpk"
GENERIC_TEAM = 11001
SENTINEL = 0xFFFFFFFF
REC = 144
_TEAM_CUE = re.compile(r"^SP_R(\d{4})_")


@dataclass
class TeamChants:
    team_id: int
    a: int = 2
    level: int = 10
    flag: int = 1
    slots: list[tuple[int, bytes]] = field(default_factory=list)  # (slot flags, 144-byte record)

    def cue_names(self) -> list[str]:
        return [rec_cue(r) for _f, r in self.slots]

    def source_team(self) -> int | None:
        """Team id whose songs these are (from the cue names SP_R<id>_...)."""
        for c in self.cue_names():
            m = _TEAM_CUE.match(c)
            if m:
                return int(m.group(1))
        return None

    def tag(self) -> str:
        for _f, r in self.slots:
            t = r[80:96].split(b"\0")[0].decode("ascii", "replace")
            if t and t != "-":
                return t.rsplit("_", 1)[0]
        return ""


def rec_cue(rec: bytes) -> str:
    return rec[:32].split(b"\0")[0].decode("ascii", "replace")


class ChantList:
    def __init__(self, data: bytes):
        if data[:4] != b"SECD":
            raise ValueError("not a ChantList.bin (SECD)")
        self.head = bytes(data[:12])
        self.tail = bytes(data[24:32])
        n, s, r = struct.unpack_from("<III", data, 12)
        rows = [struct.unpack_from("<IIHHI", data, 0x20 + 16 * i) for i in range(n + 1)]
        so = 0x20 + 16 * (n + 1)
        ro = so + 8 * s
        if ro + REC * r > len(data):
            raise ValueError("ChantList.bin is truncated")
        slots = [struct.unpack_from("<II", data, so + 8 * i) for i in range(s)]
        recs = [bytes(data[ro + REC * i:ro + REC * (i + 1)]) for i in range(r)]
        self.sentinel = rows[-1]
        self.teams: dict[int, TeamChants] = {}
        for i, (tid, first, a, level, flag) in enumerate(rows[:-1]):
            end = rows[i + 1][1]
            t = TeamChants(tid, a, level, flag)
            for k in range(first, min(end, s)):
                f, ri = slots[k]
                t.slots.append((f, recs[ri] if 0 <= ri < r else bytes(REC)))
            self.teams[tid] = t
        self.original = {tid: t.source_team() for tid, t in self.teams.items()}

    # --- editing
    def set_from(self, dst: int, src: int) -> None:
        """Team `dst` sings the songs of team `src` (copies of its records)."""
        s = self.teams[src]
        self.teams[dst] = TeamChants(dst, s.a, s.level, s.flag, list(s.slots))

    def remove(self, tid: int) -> None:
        if tid != GENERIC_TEAM:
            self.teams.pop(tid, None)

    # --- writing
    def build(self) -> bytes:
        order = sorted(self.teams)
        # records: generic songs first (like the game's file), then every team in id order
        rec_order = ([GENERIC_TEAM] if GENERIC_TEAM in self.teams else []) + [t for t in order if t != GENERIC_TEAM]
        rec_index: dict[int, int] = {}
        recs: list[bytes] = []
        for tid in rec_order:
            rec_index[tid] = len(recs)
            recs.extend(r for _f, r in self.teams[tid].slots)
        rows, slots = [], []
        for tid in order:
            t = self.teams[tid]
            rows.append(struct.pack("<IIHHI", tid, len(slots), t.a, t.level, t.flag))
            for k, (f, _r) in enumerate(t.slots):
                slots.append(struct.pack("<II", f, rec_index[tid] + k))
        _sid, _first, a, level, flag = self.sentinel
        rows.append(struct.pack("<IIHHI", SENTINEL, len(slots), a, level, flag))
        head = self.head + struct.pack("<III", len(order), len(slots), len(recs)) + self.tail
        return head + b"".join(rows) + b"".join(slots) + b"".join(recs)


class ChantBank:
    """CHANT.acb/awb: cue name -> HCA clip."""

    def __init__(self, acb: _Src, awb: _Src | None):
        self.awb_src = awb
        root = read_utf(acb.read())[0]
        cue_names = read_utf(root["CueNameTable"])
        cues = read_utf(root["CueTable"])
        waves = read_utf(root["WaveformTable"])
        synths = read_utf(root["SynthTable"]) if root.get("SynthTable") else []
        seqs = read_utf(root["SequenceTable"]) if root.get("SequenceTable") else []
        self.track: dict[str, int] = {}
        self.seconds: dict[str, float] = {}

        def synth_wave(si: int) -> int:
            if not 0 <= si < len(synths):
                return -1
            items = synths[si].get("ReferenceItems") or b""
            for k in range(0, len(items) - 3, 4):
                typ, idx = struct.unpack_from(">HH", items, k)
                if typ == 1:
                    return idx
            return -1

        for row in cue_names:
            ci = row["CueIndex"]
            wi = -1
            if 0 <= ci < len(cues):
                rt, ri = cues[ci].get("ReferenceType"), cues[ci].get("ReferenceIndex", -1)
                if rt == 1:
                    wi = ri
                elif rt == 2:
                    wi = synth_wave(ri)
                elif rt == 3 and 0 <= ri < len(seqs):
                    # CHANT.acb: cue i -> sequence i -> its first track -> synth with the same index
                    ti = seqs[ri].get("TrackIndex") or b""
                    if len(ti) >= 2:
                        wi = synth_wave(struct.unpack_from(">H", ti, 0)[0])
            tr = -1
            if 0 <= wi < len(waves):
                w = waves[wi]
                tr = w.get("StreamAwbId", w.get("Id", -1))
                if tr is None:
                    tr = w.get("Id", -1)
                if w.get("SamplingRate"):
                    self.seconds[row["CueName"]] = (w.get("NumSamples") or 0) / w["SamplingRate"]
            self.track[row["CueName"]] = tr if tr is not None else -1
        self._afs2 = None
        hdr = root.get("StreamAwbAfs2Header") or b""
        if hdr[:4] == b"@UTF":
            try:
                hdr = read_utf(hdr)[0].get("Header") or b""
            except Exception:
                hdr = b""
        if hdr[:4] == b"AFS2":
            self._afs2 = Commentary._parse_afs2(hdr)

    def has(self, cue: str) -> bool:
        return self.track.get(cue, -1) >= 0

    def hca(self, cue: str) -> bytes | None:
        tr = self.track.get(cue, -1)
        if tr < 0 or not self.awb_src:
            return None
        afs = self._afs2
        if afs is None:
            h = self.awb_src.read(0, 16)
            cnt = struct.unpack_from("<I", h, 8)[0]
            osz, isz = h[5], h[6]
            afs = self._afs2 = Commentary._parse_afs2(self.awb_src.read(0, 16 + (isz + osz) * cnt + osz))
        i = afs["ids"].get(tr)
        if i is None:
            return None
        a = afs["align"]
        start = (afs["offs"][i] + a - 1) // a * a
        data = self.awb_src.read(start, afs["offs"][i + 1] - start)
        if data[:3] == b"HCA" or data[:3] == bytes(x | 0x80 for x in b"HCA"):
            return data
        return None

    def wav(self, cue: str) -> bytes | None:
        clip = self.hca(cue)
        if clip is None:
            return None
        import cridecoder  # optional dependency: decodes CRI HCA

        return cridecoder.decode_hca_bytes(clip)


def _src(game_dir: str, roots: list[str], inner: str, cache: dict) -> _Src | None:
    p = _livecpk_file(roots, inner)
    if p:
        return _Src(p, 0, os.path.getsize(p), "livecpk")
    return _cpk_file(os.path.join(game_dir, "Data", CHANT_CPK), inner, cache)


def load(game_dir: str, roots: list[str] | None = None) -> tuple[ChantList, ChantBank | None, str]:
    """-> (chant list, audio bank or None, where the list came from)."""
    roots = roots or []
    cache: dict = {}
    ls = _src(game_dir, roots, CHANTLIST, cache)
    if ls is None:
        raise FileNotFoundError(f"{CHANTLIST} not found (Data\\{CHANT_CPK})")
    cl = ChantList(ls.read())
    bank = None
    acb = _src(game_dir, roots, CHANT_ACB, cache)
    if acb is not None:
        try:
            bank = ChantBank(acb, _src(game_dir, roots, CHANT_AWB, cache))
        except Exception:
            bank = None
    return cl, bank, ls.where


def save(cl: ChantList, output_livecpk_dir: str, backup_root: str | None = None) -> str:
    from . import backup

    dst = os.path.join(output_livecpk_dir, *CHANTLIST.split("/"))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.isfile(dst):
        backup.make_backup(dst, backup_root)
    with open(dst, "wb") as fh:
        fh.write(cl.build())
    return dst
