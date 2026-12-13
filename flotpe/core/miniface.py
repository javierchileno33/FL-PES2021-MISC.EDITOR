"""Minifaces: cut the background out of a PNG, make a 128x128 DXT5 .dds, install it with undo.

Format verified on the FL26 Regen pack (`common/render/symbol/player/regen/<n>.dds`):
128x128, DXT5, one mip, 16512 bytes, transparent background (alpha 0).
The install name `common/render/symbol/player/<player_id>.dds` for real players is inferred
from the regen pack folder (doc 19); the tool also writes a manifest so every install can be undone.
"""

import json
import os
import re
import shutil
import unicodedata
import struct
import time
from collections import deque

import numpy as np
from PIL import Image, ImageFilter

SIZE = 128
REL_DIR = os.path.join("common", "render", "symbol", "player")
UNDO_NAME = "miniface_installs.json"


# ---------------------------------------------------------------- background removal
def remove_background(img: Image.Image, tolerance: int = 40, feather: float = 0.8) -> Image.Image:
    """Return RGBA with the background transparent.

    If the PNG already has real transparency it is kept. Otherwise the background colour is
    estimated from the image border and flood-filled inwards from every border pixel
    (so colours inside the face that resemble the background are not touched).
    """
    rgba = img.convert("RGBA")
    a = np.asarray(rgba).copy()
    alpha = a[..., 3]
    if (alpha < 250).mean() > 0.05:  # already cut out
        return rgba
    h, w = alpha.shape
    rgb = a[..., :3].astype(np.int32)
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.abs(rgb - bg).max(axis=2)
    cand = dist <= tolerance
    seen = np.zeros((h, w), bool)
    dq = deque()
    for x in range(w):
        for y in (0, h - 1):
            if cand[y, x] and not seen[y, x]:
                seen[y, x] = True
                dq.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if cand[y, x] and not seen[y, x]:
                seen[y, x] = True
                dq.append((y, x))
    while dq:
        y, x = dq.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and cand[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True
                dq.append((ny, nx))
    mask = Image.fromarray(np.where(seen, 0, 255).astype(np.uint8), "L")
    # drop speckles: erode/dilate keeps the biggest shapes clean
    mask = mask.filter(ImageFilter.MedianFilter(3))
    if feather > 0:
        mask = mask.filter(ImageFilter.GaussianBlur(feather))
    a[..., 3] = np.minimum(np.asarray(mask), alpha)
    return Image.fromarray(a, "RGBA")


def fit_square(img: Image.Image, size: int = SIZE, margin: float = 0.04) -> Image.Image:
    """Crop to the visible subject, centre it on a transparent square and resize."""
    rgba = img.convert("RGBA")
    bbox = rgba.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
    if bbox:
        rgba = rgba.crop(bbox)
    w, h = rgba.size
    side = max(w, h)
    pad = int(side * margin)
    canvas = Image.new("RGBA", (side + 2 * pad, side + 2 * pad), (0, 0, 0, 0))
    canvas.paste(rgba, ((canvas.width - w) // 2, (canvas.height - h) // 2))
    out = canvas.resize((size, size), Image.LANCZOS)
    # keep colour under transparent pixels neutral so DXT blocks do not bleed
    arr = np.asarray(out).copy()
    arr[arr[..., 3] == 0, :3] = 0
    return Image.fromarray(arr, "RGBA")


# ---------------------------------------------------------------- DXT5 encoder
def _bc3_alpha(a: np.ndarray) -> bytes:
    """a: (16,) uint8 -> 8 bytes."""
    a0, a1 = int(a.max()), int(a.min())
    if a0 == a1:
        return bytes([a0, a1]) + b"\0" * 6
    pal = np.array([a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)], np.int32)
    idx = np.abs(a.astype(np.int32)[:, None] - pal[None, :]).argmin(axis=1)
    bits = 0
    for i, v in enumerate(idx):
        bits |= int(v) << (3 * i)
    return bytes([a0, a1]) + bits.to_bytes(6, "little")


def _rgb565(c) -> int:
    r, g, b = (int(round(v)) for v in c)
    return ((r * 31 + 127) // 255 << 11) | ((g * 63 + 127) // 255 << 5) | ((b * 31 + 127) // 255)


def _bc1_colour(px: np.ndarray, opaque: np.ndarray) -> bytes:
    """px: (16,3) float; only `opaque` pixels drive the endpoints. Always 4-colour mode."""
    sel = px[opaque] if opaque.any() else px
    if len(sel) == 0:
        sel = px
    mean = sel.mean(axis=0)
    if len(sel) > 1:
        _, _, vt = np.linalg.svd(sel - mean, full_matrices=False)
        axis = vt[0]
        proj = (sel - mean) @ axis
        c0 = mean + axis * proj.max()
        c1 = mean + axis * proj.min()
    else:
        c0 = c1 = mean
    c0 = np.clip(c0, 0, 255)
    c1 = np.clip(c1, 0, 255)
    e0, e1 = _rgb565(c0), _rgb565(c1)
    if e0 < e1:
        e0, e1 = e1, e0
    if e0 == e1:
        return struct.pack("<HHI", e0, e1, 0)

    def dec(e):
        return np.array([((e >> 11) & 31) * 255 / 31, ((e >> 5) & 63) * 255 / 63, (e & 31) * 255 / 31])

    d0, d1 = dec(e0), dec(e1)
    pal = np.stack([d0, d1, (2 * d0 + d1) / 3, (d0 + 2 * d1) / 3])
    idx = ((px[:, None, :] - pal[None]) ** 2).sum(axis=2).argmin(axis=1)
    bits = 0
    for i, v in enumerate(idx):
        bits |= int(v) << (2 * i)
    return struct.pack("<HHI", e0, e1, bits)


def encode_dxt5(img: Image.Image) -> bytes:
    rgba = np.asarray(img.convert("RGBA"))
    h, w = rgba.shape[:2]
    out = bytearray()
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            blk = rgba[by:by + 4, bx:bx + 4].reshape(16, 4)
            out += _bc3_alpha(blk[:, 3])
            out += _bc1_colour(blk[:, :3].astype(np.float64), blk[:, 3] > 8)
    return bytes(out)


def make_dds(img: Image.Image) -> bytes:
    """DDS identical in layout to the regen pack (header flags 0x000A1007, DXT5, 1 mip)."""
    data = encode_dxt5(img)
    w, h = img.size
    pf = struct.pack("<II4sIIIII", 32, 4, b"DXT5", 0, 0, 0, 0, 0)
    head = struct.pack("<4sIIIIIII", b"DDS ", 124, 0xA1007, h, w, len(data), 1, 1)
    return head + b"\0" * 44 + pf + struct.pack("<IIIII", 0x1000, 0, 0, 0, 0) + data


def process_png(path_or_img, tolerance: int = 40, cut: bool = True) -> Image.Image:
    img = Image.open(path_or_img) if isinstance(path_or_img, (str, os.PathLike)) else path_or_img
    img = img.convert("RGBA")
    if cut:
        img = remove_background(img, tolerance)
    return fit_square(img)


# ---------------------------------------------------------------- install / undo
def _manifest_path(livecpk_dir: str) -> str:
    return os.path.join(livecpk_dir, UNDO_NAME)


def _load_manifest(livecpk_dir: str) -> list:
    try:
        with open(_manifest_path(livecpk_dir), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return []


def install(livecpk_dir: str, player_id: int, dds: bytes, batch: str | None = None) -> str:
    """Write <livecpk>/common/render/symbol/player/<id>.dds, keeping the previous file for undo."""
    dst_dir = os.path.join(livecpk_dir, REL_DIR)
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, f"{int(player_id)}.dds")
    manifest = _load_manifest(livecpk_dir)
    backup = None
    if os.path.isfile(dst):
        bdir = os.path.join(livecpk_dir, "_miniface_backups")
        os.makedirs(bdir, exist_ok=True)
        backup = os.path.join(bdir, f"{int(player_id)}.{time.strftime('%Y%m%d-%H%M%S')}.dds")
        shutil.copy2(dst, backup)
    with open(dst, "wb") as fh:
        fh.write(dds)
    manifest.append({"player_id": int(player_id), "file": dst, "backup": backup, "time": time.time(), "batch": batch})
    with open(_manifest_path(livecpk_dir), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    return dst


def undo_last(livecpk_dir: str) -> str | None:
    """Undo the most recent install (restore the old file or delete the new one)."""
    manifest = _load_manifest(livecpk_dir)
    if not manifest:
        return None
    ent = manifest.pop()
    if ent.get("backup") and os.path.isfile(ent["backup"]):
        shutil.copy2(ent["backup"], ent["file"])
    elif os.path.isfile(ent["file"]):
        os.remove(ent["file"])
    with open(_manifest_path(livecpk_dir), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    return ent["file"]


# ---------------------------------------------------------------- team bulk
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "", t)


def scan_folder(folder: str) -> list[str]:
    """All image files in `folder` and its sub-folders."""
    out = []
    for root, _dirs, files in os.walk(folder):
        out += [os.path.join(root, f) for f in sorted(files) if f.lower().endswith(IMG_EXT)]
    return out


def match_team_images(players: list[tuple[int, list[str]]], files: list[str]) -> dict[int, tuple[str, str]]:
    """Match image files to a team's players.

    players: [(player_id, [name variants])]. Returns {player_id: (path, how)} with how in
    {"id", "name"}. A file starting with the player id wins (`63462.png`, `63462_messi.png`);
    otherwise the normalised file name must equal one of the name variants (full name, shirt
    name) or contain the full name. A file is used for one player only.
    """
    by_id: dict[int, str] = {}
    stems: list[tuple[str, str]] = []
    for f in files:
        stem = os.path.splitext(os.path.basename(f))[0]
        m = re.match(r"^(\d{1,7})(?!\d)", stem)
        if m:
            by_id.setdefault(int(m.group(1)), f)
        stems.append((_norm(stem), f))
    res: dict[int, tuple[str, str]] = {}
    used: set[str] = set()
    for pid, _n in players:
        if pid in by_id:
            res[pid] = (by_id[pid], "id")
            used.add(by_id[pid])
    for pid, names in players:
        if pid in res:
            continue
        keys = [k for k in (_norm(n) for n in names) if len(k) >= 3]
        hit = None
        for k in keys:  # exact match first
            hit = next((f for s, f in stems if s == k and f not in used), None)
            if hit:
                break
        if not hit and keys:
            full = keys[0]
            hit = next((f for s, f in stems if len(s) >= 4 and (full in s or s in full) and f not in used
                        and not s.isdigit()), None)
        if hit:
            res[pid] = (hit, "name")
            used.add(hit)
    return res


def install_batch(livecpk_dir: str, jobs: list[tuple[int, str]], tolerance: int = 40, cut: bool = True,
                  progress=None) -> tuple[list[int], list[tuple[int, str, str]], str]:
    """Install many minifaces as one undoable batch. jobs: [(player_id, image_path)].

    Returns (done_ids, failed [(id, path, error)], batch_id). One bad image never stops the rest.
    """
    batch = time.strftime("%Y%m%d-%H%M%S")
    done, failed = [], []
    for i, (pid, path) in enumerate(jobs):
        try:
            install(livecpk_dir, pid, make_dds(process_png(path, tolerance, cut)), batch)
            done.append(pid)
        except Exception as exc:  # noqa: BLE001 - report and continue
            failed.append((pid, path, f"{type(exc).__name__}: {exc}"))
        if progress:
            progress(i + 1, len(jobs))
    return done, failed, batch


def undo_batch(livecpk_dir: str) -> tuple[int, str | None]:
    """Undo the latest install together with every entry of the same batch. Returns (count, batch)."""
    manifest = _load_manifest(livecpk_dir)
    if not manifest:
        return 0, None
    batch = manifest[-1].get("batch")
    n = 0
    while manifest and (manifest[-1].get("batch") == batch if batch else n == 0):
        ent = manifest.pop()
        if ent.get("backup") and os.path.isfile(ent["backup"]):
            shutil.copy2(ent["backup"], ent["file"])
        elif os.path.isfile(ent["file"]):
            os.remove(ent["file"])
        n += 1
    with open(_manifest_path(livecpk_dir), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    return n, batch


def build_ai_prompt(team_name: str, players: list[tuple[int, str, int, str]]) -> str:
    """Prompt for ANY chatbot (with or without web/file tools).

    Chat AIs usually cannot browse, download or create zips, so the prompt asks for a complete Python
    script (the player list is embedded as data) that the user runs on the PC; an AI that can create
    files may simply deliver the zip. players: [(player_id, full name, shirt number, position)].
    """
    rows = "\n".join(f'    ({pid}, "{name}"),  # #{num} {pos}' for pid, name, num, pos in players)
    return (
        f"I need head-and-shoulders portraits of every player of {team_name} (current squad) as `<player_id>.png` "
        "files inside ONE zip, for a football game mod.\n\n"
        "FIRST: if you can browse the web AND create/send files, do it yourself and give me the zip. "
        "If you cannot (most chat AIs cannot), do NOT apologise or explain how to do it by hand: write ONE complete, "
        "ready-to-run Python 3 script instead (libraries: requests, beautifulsoup4, Pillow) that I run on my PC.\n\n"
        "Player list (player_id is the ONLY thing used for file names; do NOT invent URLs or ids, look the players up "
        "by NAME at run time):\n"
        "PLAYERS = [\n" + rows + "\n]\n\n"
        "The script must:\n"
        "1. For each player, search by name + the team name and find a portrait, trying sources in this order and "
        "falling back automatically: (a) sofifa.com player search -> portrait from cdn.sofifa.net (transparent PNG), "
        "(b) transfermarkt (search page -> profile -> header image), (c) Wikipedia/Wikimedia API lead image. "
        "Check the page really is that footballer (name and team) before accepting the image.\n"
        "2. Use a normal browser User-Agent, a 1-2 second pause between requests, timeouts and retries; one failure "
        "must never stop the script.\n"
        "3. Convert whatever is downloaded to PNG with Pillow, at least 256x256, keep transparency if it has any, "
        "and save it as `<player_id>.png` in a folder named "
        f"`{team_name}` (files directly inside, no sub-folders).\n"
        f"4. At the end create `{team_name}.zip` from that folder and print a summary: how many were saved, and the "
        "list of players (id and name) with no photo and why.\n"
        "Show only the script plus one line on how to run it. Never generate or invent faces."
    )


def extract_zip(zip_path: str, dest_dir: str) -> str:
    """Safely extract a zip of images into dest_dir (no path traversal) and return dest_dir."""
    import zipfile
    os.makedirs(dest_dir, exist_ok=True)
    root = os.path.realpath(dest_dir)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            if info.is_dir() or not info.filename.lower().endswith(IMG_EXT):
                continue
            target = os.path.realpath(os.path.join(dest_dir, os.path.basename(info.filename)))
            if not target.startswith(root + os.sep):
                continue
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    return dest_dir
