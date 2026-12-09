"""Fox Engine FPK header inspector & real-face index across livecpk and CPK archives."""

import os
import re
import struct

from PIL import Image

from ..core import ftex
from ..core.gamefiles import GameFiles

FACE_PREFIX = "asset/model/character/face/real/"
_FACE_RE = re.compile(r"^asset/model/character/face/real/(\d+)/(.+)$", re.IGNORECASE)
_FPK_NAME_RE = re.compile(rb"[A-Za-z0-9_./#-]{4,120}\.(?:fmdl|skl|xml|mtar|fv2|fox2)")

FACE_TEXTURES = (
    ("Face Albedo", "sourceimages/#windx11/face_bsm_alp.ftex"),
    ("Hair Albedo", "sourceimages/#windx11/hair_parts_bsm_alp.ftex"),
    ("Face Normal", "sourceimages/#windx11/face_nrm.ftex"),
    ("Face Specular", "sourceimages/#windx11/face_srm.ftex"),
    ("Eye Occlusion", "sourceimages/#windx11/eye_occlusion_alp.ftex"),
)


def inspect_fpk(raw: bytes) -> dict:
    """Parse Fox Engine FPK (`foxfpk\\x00win`) magic, entry count, and embedded asset names."""
    if not raw or len(raw) < 32 or not raw.startswith(b"foxfpk"):
        return {"valid": False, "size": len(raw or b""), "assets": []}
    ver_tag = raw[:10].split(b"\x00")[0].decode("ascii", "replace")
    file_size = struct.unpack_from("<I", raw, 8)[0] if len(raw) >= 12 else len(raw)
    entry_count = struct.unpack_from("<I", raw, 12)[0] if len(raw) >= 16 else 0
    assets = sorted({m.decode("ascii", "replace") for m in _FPK_NAME_RE.findall(raw)})
    return {
        "valid": True,
        "magic": ver_tag,
        "declared_size": file_size,
        "entry_count": entry_count,
        "size": len(raw),
        "assets": assets,
    }


class FaceIndex:
    """Indexes all player IDs that have real faces in livecpk or game CPKs."""

    def __init__(self, game_files: GameFiles):
        self.gf = game_files
        self.face_ids: set[int] = set()
        self.sources: dict[int, str] = {}
        self.rebuild()

    def rebuild(self) -> None:
        self.face_ids.clear()
        self.sources.clear()
        # 1. Check livecpk roots first
        for root in self.gf.roots:
            real_dir = os.path.join(root, "Asset", "model", "character", "face", "real")
            if os.path.isdir(real_dir):
                rname = os.path.basename(root)
                for entry in os.listdir(real_dir):
                    if entry.isdigit():
                        pid = int(entry)
                        if pid not in self.face_ids:
                            self.face_ids.add(pid)
                            self.sources[pid] = f"livecpk\\{rname}"
        # 2. Scan CPK index names (case-insensitive prefix match)
        for prefix in ("Asset/model/character/face/real/", "asset/model/character/face/real/"):
            for rel in self.gf.names(prefix):
                m = _FACE_RE.match(rel)
                if not m:
                    continue
                pid = int(m.group(1))
                if pid not in self.face_ids:
                    self.face_ids.add(pid)
                    self.sources[pid] = "CPK"

    def read_face_file(self, player_id: int, sub_rel: str) -> bytes | None:
        return self.gf.read(f"Asset/model/character/face/real/{player_id}/{sub_rel}")

    def read_texture(self, player_id: int, sub_rel: str = "sourceimages/#windx11/face_bsm_alp.ftex") -> Image.Image | None:
        raw = self.read_face_file(player_id, sub_rel)
        if not raw:
            return None
        try:
            return ftex.to_image(raw)
        except Exception:
            return None

    def inspect_player_fpk(self, player_id: int) -> dict:
        raw = self.read_face_file(player_id, "#Win/face.fpk")
        if not raw:
            return {"valid": False, "size": 0, "assets": []}
        return inspect_fpk(raw)
