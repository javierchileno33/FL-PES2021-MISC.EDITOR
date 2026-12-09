"""CRI ACB (@UTF) & AWB (AFS2) commentary/callname reader and non-destructive livecpk patcher."""

from dataclasses import dataclass
import glob
import os
import re
import shutil
import struct
import subprocess
import tempfile

from ..core import backup
from ..core.cpk import Cpk, read_utf
from ..core.session import FLSession, LIVECPK_ROOT_NAME, ensure_sider_livecpk_root

COMMENTARY_BANKS = ("00_TEAM", "10_PLAYER", "20_MAIN", "30_MAIN", "40_MAIN")
_LANG_RE = re.compile(r"dt41_([a-z]{3})_all\.cpk$", re.IGNORECASE)
_CALLNAME_RE = re.compile(r"_R(\d{5,7})")
_TEAM_CUE_RE = re.compile(r"_F(\d{3,6})")


@dataclass
class CueEntry:
    cue_index: int
    cue_name: str
    awb_id: int
    sample_rate: int
    num_samples: int
    callname_id: int | None = None
    team_id: int | None = None


def list_commentary_languages(game_dir: str) -> list[str]:
    data_dir = os.path.join(game_dir, "Data")
    if not os.path.isdir(data_dir):
        return []
    langs = []
    for p in sorted(glob.glob(os.path.join(data_dir, "dt41_*_all.cpk"))):
        m = _LANG_RE.search(os.path.basename(p))
        if m:
            langs.append(m.group(1).lower())
    return langs


def parse_afs2_header(fh, base_offset: int = 0) -> tuple[int, list[int], list[tuple[int, int]]]:
    """Read an AFS2 (AWB) header from an open binary file without loading audio payloads."""
    fh.seek(base_offset)
    hdr = fh.read(16)
    if len(hdr) < 16 or hdr[:4] != b"AFS2":
        raise ValueError("Not a valid CRI AFS2/AWB header.")
    _magic, _ver, off_sz, id_sz, _pad, count, align = struct.unpack("<4sBBBBII", hdr)
    id_fmt = "<H" if id_sz == 2 else "<I"
    off_fmt = "<I" if off_sz == 4 else "<H"
    ids = [struct.unpack(id_fmt, fh.read(id_sz))[0] for _ in range(count)]
    offs = [struct.unpack(off_fmt, fh.read(off_sz))[0] for _ in range(count + 1)]
    slices: list[tuple[int, int]] = []
    for i in range(count):
        start = ((offs[i] + align - 1) // align) * align if align > 1 else offs[i]
        end = offs[i + 1]
        slices.append((start, max(0, end - start)))
    return align, ids, slices


def build_afs2(entries: list[tuple[int, bytes]], align: int = 32) -> bytes:
    """Pack `(awb_id, payload)` pairs into a valid CRI AFS2 v2 AWB archive."""
    count = len(entries)
    hdr = struct.pack("<4sBBBBII", b"AFS2", 2, 4, 2, 0, count, align)
    ids_bin = b"".join(struct.pack("<H", eid & 0xFFFF) for eid, _ in entries)
    header_len = 16 + count * 2 + (count + 1) * 4

    offsets: list[int] = [header_len]
    pos = header_len
    body_parts: list[bytes] = []
    for _eid, payload in entries:
        aligned = ((pos + align - 1) // align) * align if align > 1 else pos
        pad = aligned - pos
        if pad:
            body_parts.append(b"\x00" * pad)
        body_parts.append(payload)
        pos = aligned + len(payload)
        offsets.append(pos)
    offs_bin = b"".join(struct.pack("<I", o) for o in offsets)
    return hdr + ids_bin + offs_bin + b"".join(body_parts)


class CommentaryBank:
    """Reads cues from `<lang>/sound/acb/<bank>.acb` and streams clips from `<lang>/sound/awb/<bank>.awb`."""

    def __init__(self, session: FLSession, lang: str, bank: str):
        self.session = session
        self.lang = lang
        self.bank = bank
        self.acb_rel = f"{lang}/sound/acb/{bank}.acb"
        self.awb_rel = f"{lang}/sound/awb/{bank}.awb"
        self.cues: list[CueEntry] = []
        self._cpk: Cpk | None = None
        self._awb_disk_path: str | None = None
        self._awb_base_offset: int = 0
        self._align: int = 32
        self._awb_ids: list[int] = []
        self._awb_slices: dict[int, tuple[int, int]] = {}
        self._load()

    def _find_livecpk_file(self, rel: str) -> str | None:
        parts = rel.split("/")
        for root in self.session.game_files.roots:
            cand = os.path.join(root, *parts)
            if os.path.isfile(cand):
                return cand
        return None

    def _load(self) -> None:
        cpk_path = os.path.join(self.session.game_dir, "Data", f"dt41_{self.lang}_all.cpk")
        if os.path.isfile(cpk_path):
            self._cpk = Cpk(cpk_path)

        # 1. Read ACB
        acb_disk = self._find_livecpk_file(self.acb_rel)
        if acb_disk:
            with open(acb_disk, "rb") as fh:
                acb_raw = fh.read()
        elif self._cpk is not None:
            acb_raw = self._cpk.read(self.acb_rel)
        else:
            acb_raw = None

        if acb_raw:
            rows = read_utf(acb_raw)
            if rows:
                root = rows[0]
                cue_names = read_utf(root["CueNameTable"]) if root.get("CueNameTable") else []
                waveforms = read_utf(root["WaveformTable"]) if root.get("WaveformTable") else []
                for cn in cue_names:
                    cidx = int(cn.get("CueIndex", 0))
                    cname = str(cn.get("CueName", ""))
                    wf = waveforms[cidx] if cidx < len(waveforms) else {}
                    awb_id = int(wf.get("StreamAwbId", cidx))
                    sr = int(wf.get("SamplingRate", 48000))
                    ns = int(wf.get("NumSamples", 0))
                    cm = _CALLNAME_RE.search(cname)
                    tm = _TEAM_CUE_RE.search(cname)
                    self.cues.append(CueEntry(
                        cue_index=cidx,
                        cue_name=cname,
                        awb_id=awb_id,
                        sample_rate=sr,
                        num_samples=ns,
                        callname_id=int(cm.group(1)) if cm else None,
                        team_id=int(tm.group(1)) if tm else None,
                    ))

        # 2. Index AWB offsets (streaming, no full read)
        awb_disk = self._find_livecpk_file(self.awb_rel)
        if awb_disk:
            self._awb_disk_path = awb_disk
            self._awb_base_offset = 0
        elif self._cpk is not None and self.awb_rel in self._cpk.files:
            off, _fsz, _esz = self._cpk.files[self.awb_rel]
            self._awb_disk_path = self._cpk.path
            self._awb_base_offset = off

        if self._awb_disk_path and os.path.isfile(self._awb_disk_path):
            with open(self._awb_disk_path, "rb") as fh:
                self._align, self._awb_ids, slices = parse_afs2_header(fh, self._awb_base_offset)
                self._awb_slices = {eid: sl for eid, sl in zip(self._awb_ids, slices)}

    def extract_clip(self, awb_id: int) -> bytes | None:
        if not self._awb_disk_path or awb_id not in self._awb_slices:
            return None
        rel_off, length = self._awb_slices[awb_id]
        with open(self._awb_disk_path, "rb") as fh:
            fh.seek(self._awb_base_offset + rel_off)
            return fh.read(length)

    def replace_clip_livecpk(self, awb_id: int, new_payload: bytes) -> str:
        """Rebuild the AWB with `awb_id` replaced and write it non-destructively into livecpk\\FLOTPE."""
        if not self._awb_disk_path or not self._awb_ids:
            raise RuntimeError("AWB source is not loaded.")
        entries: list[tuple[int, bytes]] = []
        with open(self._awb_disk_path, "rb") as fh:
            for eid in self._awb_ids:
                if eid == awb_id:
                    entries.append((eid, new_payload))
                else:
                    rel_off, length = self._awb_slices[eid]
                    fh.seek(self._awb_base_offset + rel_off)
                    entries.append((eid, fh.read(length)))
        rebuilt = build_afs2(entries, align=self._align)
        dst = os.path.join(self.session.output_livecpk_dir, *self.awb_rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isfile(dst):
            backup.make_backup(dst)
        with open(dst, "wb") as fh:
            fh.write(rebuilt)
        if self.session.sider_dir:
            ensure_sider_livecpk_root(self.session.sider_dir, LIVECPK_ROOT_NAME)
        return dst


def play_hca_bytes(raw: bytes) -> str:
    """Decode & play an HCA/ADX audio clip on Windows if vgmstream-cli or ffmpeg is available."""
    tool = shutil.which("vgmstream-cli") or shutil.which("ffmpeg")
    if not tool:
        return "Exported clip (install vgmstream-cli or ffmpeg on PATH for direct HCA playback)."
    with tempfile.TemporaryDirectory(prefix="flotpe_audio_") as td:
        src = os.path.join(td, "clip.hca")
        wav = os.path.join(td, "clip.wav")
        with open(src, "wb") as fh:
            fh.write(raw)
        if "vgmstream" in os.path.basename(tool).lower():
            subprocess.run([tool, "-o", wav, src], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.run([tool, "-y", "-i", src, wav], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os.path.isfile(wav):
            import winsound
            winsound.PlaySound(wav, winsound.SND_FILENAME | winsound.SND_ASYNC)
            return f"Playing via {os.path.basename(tool)}."
    return "Could not decode HCA stream."
