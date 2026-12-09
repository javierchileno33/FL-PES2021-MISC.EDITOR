"""Register kits of new clubs in the game's kit database (UniformParameter.bin + UniColor.bin).

Sider's kits.lua only enables Kitserver kits for a team that ``ctx.kits.get(team_id, 0)`` knows,
i.e. a team with an entry in UniformParameter.bin.  Clubs created by FL: OTPE / MEGA EDITOR had none, so
kits.lua logged "the team is unlicensed. Disabling kits." and the club played in the fallback kit.
"""

from __future__ import annotations

import os
import re

from PIL import Image

from . import backup, ftex, uniparam

TEX_DIR_PARTS = ("Asset", "model", "character", "uniform", "texture", "#windx11")
SLOT_TO_KIND = {"p1": "1st", "p2": "2nd", "p3": "3rd", "p4": "4th", "g1": "GK1st", "g2": "GK2nd"}
TEMPLATE_TID = 101  # Arsenal: licensed 120-byte realUni template
# livecpk folders of FL: OTPE and FL/PES 2021 MEGA EDITOR.  Only the first one in sider.ini is read
# by the game, so both tools merge each other's registrations and keep the copies identical.
SIBLING_ROOTS = ("FLOTPE", "PES21EditorAIo")


def _out_path(session, inner: str) -> str:
    return os.path.join(session.output_livecpk_dir, *inner.split("/"))


def _sibling_paths(session, inner: str) -> list[str]:
    """Same file inside the other tool's livecpk folder(s) (existing files only)."""
    own = os.path.normcase(os.path.abspath(session.output_livecpk_dir))
    parent = os.path.dirname(own)
    out = []
    for name in SIBLING_ROOTS:
        root = os.path.join(parent, name)
        if os.path.normcase(os.path.abspath(root)) == own:
            continue
        p = os.path.join(root, *inner.split("/"))
        if os.path.isfile(p):
            out.append(p)
    return out


def _read_siblings(session, inner: str) -> list[bytes]:
    out = []
    for p in _sibling_paths(session, inner):
        try:
            with open(p, "rb") as fh:
                out.append(fh.read())
        except OSError:
            pass
    return out


def _write_everywhere(session, inner: str, data: bytes, broot: str | None) -> list[str]:
    """Write our copy and refresh the other tool's copy if it has one."""
    p = _out_path(session, inner)
    targets = [p] + _sibling_paths(session, inner)
    for t in targets:
        os.makedirs(os.path.dirname(t), exist_ok=True)
        backup.make_backup(t, broot)
        with open(t, "wb") as fh:
            fh.write(data)
    return targets


def _backup_root(session) -> str | None:
    try:
        from .session import BACKUP_DIR
        return BACKUP_DIR
    except Exception:  # pragma: no cover
        return None


def _read_current(session, inner: str) -> bytes | None:
    """Our own livecpk copy first (it holds every club registered so far), then the game's."""
    p = _out_path(session, inner)
    if os.path.isfile(p):
        with open(p, "rb") as fh:
            return fh.read()
    return session.game_files.read(inner)


def load_uniparam(session) -> uniparam.UniformParameter:
    data = _read_current(session, uniparam.UNIPARAM_PATH)
    if not data:
        raise FileNotFoundError(
            "UniformParameter.bin not found in livecpk or the game CPKs "
            f"({uniparam.UNIPARAM_PATH}). Kits of new clubs cannot be registered."
        )
    up = uniparam.UniformParameter.parse(data)
    have = up.names()
    for sib in _read_siblings(session, uniparam.UNIPARAM_PATH):
        try:
            other = uniparam.UniformParameter.parse(sib)
        except ValueError:
            continue
        for n, b in other.items:
            if n not in have:
                up.items.append((n, b))
                have.add(n)
    return up


def load_unicolor(session) -> uniparam.UniColor | None:
    data = _read_current(session, uniparam.UNICOLOR_PATH)
    if not data:
        return None
    uc = uniparam.UniColor.parse(data)
    for sib in _read_siblings(session, uniparam.UNICOLOR_PATH):
        try:
            other = uniparam.UniColor.parse(sib)
        except ValueError:
            continue
        for tid, rec in other.recs.items():
            uc.recs.setdefault(tid, rec)
    return uc


def is_registered(session, tid: int, up: uniparam.UniformParameter | None = None) -> bool:
    try:
        up = up or load_uniparam(session)
    except (FileNotFoundError, ValueError):
        return False
    return up.has_team(tid)


def template_blobs(session, up: uniparam.UniformParameter | None = None, template_tid: int = TEMPLATE_TID) -> dict[str, bytes]:
    """{'outfield': blob, 'gk': blob} 120-byte licensed templates (archive entry, else loose file)."""
    up = up or load_uniparam(session)
    out = {}
    for key, kind in (("outfield", "1st_realUni"), ("gk", "GK1st_realUni")):
        blob = up.get(uniparam.entry_name(template_tid, kind))
        if not blob:
            blob = session.game_files.read(uniparam.loose_path(template_tid, kind))
        if blob and len(blob) >= uniparam.REALUNI_SIZE:
            out[key] = bytes(blob[: uniparam.REALUNI_SIZE])
    if "outfield" not in out:
        # any licensed outfield definition will do
        for n, b in up.items:
            if n.endswith("_1st_realUni.bin") and len(b) == uniparam.REALUNI_SIZE:
                out["outfield"] = b
                break
    if "outfield" not in out:
        raise ValueError("No licensed 120-byte kit definition found to use as template")
    out.setdefault("gk", out["outfield"])
    return out


def register_team_kits(session, tid: int, blobs: dict[str, bytes]) -> list[str]:
    """Add/replace ``tid``'s entries in UniformParameter.bin (+ UniColor.bin) under the tool's livecpk folder,
    and write the loose per-club definition files with the names the engine asks for."""
    written: list[str] = []
    if not blobs:
        return written
    broot = _backup_root(session)

    up = load_uniparam(session)
    up.set_team(tid, blobs)
    written.extend(_write_everywhere(session, uniparam.UNIPARAM_PATH, up.build(), broot))

    for kind, blob in blobs.items():
        lp = _out_path(session, uniparam.loose_path(tid, kind))
        os.makedirs(os.path.dirname(lp), exist_ok=True)
        with open(lp, "wb") as fh:
            fh.write(blob)
        written.append(lp)

    try:
        uc = load_unicolor(session)
        if uc is not None and uc.set_team(tid, blobs):
            written.extend(_write_everywhere(session, uniparam.UNICOLOR_PATH, uc.build(), broot))
    except ValueError:
        pass

    _remove_legacy_files(session, tid)
    return written


def _remove_legacy_files(session, tid: int) -> None:
    """Remove ``<tid>/<tid>_DEF_*_realUni.bin`` written by OTPE <= 0.0.12 when the engine never reads them."""
    num, stem = uniparam.kit_key(tid)
    if stem == f"{tid}_DEF_":
        return
    d = _out_path(session, f"{uniparam.TEAM_UNI_DIR}{tid}")
    if not os.path.isdir(d):
        return
    pat = re.compile(rf"^{tid}_DEF_.+\.bin$")
    for fn in os.listdir(d):
        if pat.match(fn):
            try:
                os.remove(os.path.join(d, fn))
            except OSError:
                pass
    try:
        os.rmdir(d)
    except OSError:
        pass


def _kit_colours(tex_blob: bytes) -> tuple[tuple[int, int, int], tuple[int, int, int]] | None:
    """(shirt, second) colours of a kit texture: the two dominant colours of the torso area."""
    try:
        img = ftex.load_any_image(tex_blob).convert("RGB")
    except Exception:
        return None
    w, h = img.size
    # Front torso of the 2048x2048 PES 2021 kit UV (upper-middle area).
    torso = img.crop((int(w * 0.33), int(h * 0.05), int(w * 0.67), int(h * 0.45))).resize((48, 48))
    q = torso.quantize(colors=2, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette() or []
    counts = sorted(q.getcolors() or [], reverse=True)
    cols = [tuple(pal[i * 3:i * 3 + 3]) for _, i in counts]
    if not cols:
        return None
    return cols[0], cols[1] if len(cols) > 1 else cols[0]  # type: ignore[return-value]


def write_club_kits(
    session,
    dst_tid: int,
    slot_tex_files: dict[str, dict[str, bytes]],
    template_tid: int = TEMPLATE_TID,
) -> list[str]:
    """Write realUni definitions + FTEX textures for ``dst_tid`` and register them in
    UniformParameter.bin so the engine, Edit Mode and Sider's kits.lua all see the club as licensed.

    ``slot_tex_files``: {slot ('p1', 'g1', ...): {filename: bytes}} (Kitserver folder content).
    """
    written: list[str] = []
    tex_dir = os.path.join(session.output_livecpk_dir, *TEX_DIR_PARTS)
    os.makedirs(tex_dir, exist_ok=True)
    up = load_uniparam(session)
    tmpl = template_blobs(session, up, template_tid)

    blobs: dict[str, bytes] = {}
    for slot, files in slot_tex_files.items():
        kind = SLOT_TO_KIND.get(slot.lower())
        if not kind:
            continue
        main_blob = back_blob = chest_blob = leg_blob = name_blob = None
        for fn, blob in files.items():
            fl = fn.lower()
            if not fl.endswith(".ftex"):
                continue
            if "_back" in fl:
                back_blob = blob
            elif "_chest" in fl:
                chest_blob = blob
            elif "_leg" in fl:
                leg_blob = blob
            elif "_name" in fl:
                name_blob = blob
            elif not any(x in fl for x in ("_srm", "_nrm", "_mask")):
                main_blob = blob
        if not main_blob:
            continue

        # Texture names: max 15 ASCII chars (16-byte field with NUL)
        stem = f"u{dst_tid:05d}{slot.lower()}"[:10]

        def _put_tex(suf: str, blob: bytes | None) -> str:
            if not blob:
                return ""
            tname = f"{stem}{suf}"[:15]
            dst_t = os.path.join(tex_dir, f"{tname}.ftex")
            with open(dst_t, "wb") as fh:
                fh.write(blob)
            written.append(dst_t)
            return tname

        names = [
            _put_tex("", main_blob),
            _put_tex("_b", back_blob),
            _put_tex("_c", chest_blob),
            _put_tex("_l", leg_blob),
            _put_tex("_n", name_blob),
        ]
        base = tmpl["gk"] if kind.startswith("GK") else tmpl["outfield"]
        blob = uniparam.with_textures(base, names)
        cols = _kit_colours(main_blob)
        if cols:
            blob = uniparam.painted(blob, cols[0], cols[1])
        blobs[f"{kind}_realUni"] = blob

    written.extend(register_team_kits(session, dst_tid, blobs))
    return written


def read_sider_slots(folder: str) -> dict[str, dict[str, bytes]]:
    """{slot: {filename: bytes}} of the .ftex files in a Kitserver team folder (p1, p2, g1 ...)."""
    out: dict[str, dict[str, bytes]] = {}
    if not folder or not os.path.isdir(folder):
        return out
    for sub in sorted(os.listdir(folder)):
        sp = os.path.join(folder, sub)
        if not os.path.isdir(sp) or sub.lower() not in SLOT_TO_KIND:
            continue
        files = {}
        for fn in os.listdir(sp):
            if fn.lower().endswith(".ftex"):
                with open(os.path.join(sp, fn), "rb") as fh:
                    files[fn] = fh.read()
        if files:
            out[sub.lower()] = files
    return out


def ensure_registered(session, tid: int, sider_folder: str | None = None) -> list[str]:
    """Register ``tid`` if UniformParameter.bin has no entry for it. Uses the club's Kitserver
    textures when available, else lends the template kit (Kitserver then replaces it in game)."""
    up = load_uniparam(session)
    if up.has_team(tid):
        return []
    slots = read_sider_slots(sider_folder) if sider_folder else {}
    if slots:
        return write_club_kits(session, tid, slots)
    tmpl = template_blobs(session, up)
    return register_team_kits(
        session, tid, {"1st_realUni": tmpl["outfield"], "2nd_realUni": tmpl["outfield"], "GK1st_realUni": tmpl["gk"]}
    )


def clone_team_kits(session, src_tid: int, dst_tid: int) -> list[str]:
    """Give a freshly created club ``dst_tid`` working kits: its own Kitserver textures if map.txt
    has a folder for it, else the realUni definitions of ``src_tid`` (the club it was cloned from),
    else the template kit.  Registers them in UniformParameter.bin with the engine's names."""
    up = load_uniparam(session)
    try:
        session.kits.refresh_sider_map()
    except Exception:
        pass
    folder = getattr(session.kits, "sider_map", {}).get(dst_tid)
    slots = read_sider_slots(folder) if folder else {}
    if slots:
        return write_club_kits(session, dst_tid, slots)
    src = up.team_entries(src_tid)
    if src:
        return register_team_kits(session, dst_tid, src)
    return ensure_registered(session, dst_tid)


def repair_all(session, only_in_db: bool = True) -> list[int]:
    """Register every club with Kitserver kits (map.txt) that has no UniformParameter.bin entry.
    Returns the fixed team ids."""
    session.kits.refresh_sider_map()
    up = load_uniparam(session)
    fixed = []
    for tid, folder in sorted(session.kits.sider_map.items()):
        if only_in_db and tid not in session.db.teams:
            continue
        if up.has_team(tid):
            continue
        ensure_registered(session, tid, folder)
        fixed.append(tid)
    return fixed
