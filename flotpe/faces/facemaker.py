"""Photo-to-FL-2027 Face Texture Baker & non-destructive Sider livecpk installer."""

import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from ..core import backup, ftex
from ..core.session import FLSession, LIVECPK_ROOT_NAME, ensure_sider_livecpk_root
from .fpk import FaceIndex

DONOR_FILES = (
    "#Win/face.fpk",
    "#Win/face.fpkd",
    "sourceimages/#windx11/face_bsm_alp.ftex",
    "sourceimages/#windx11/face_nrm.ftex",
    "sourceimages/#windx11/face_srm.ftex",
    "sourceimages/#windx11/face_trm.ftex",
    "sourceimages/#windx11/hair_parts_bsm_alp.ftex",
    "sourceimages/#windx11/hair_parts_nrm.ftex",
    "sourceimages/#windx11/hair_parts_srm.ftex",
    "sourceimages/#windx11/hair_parts_trm.ftex",
    "sourceimages/#windx11/eye_occlusion_alp.ftex",
)


def _match_skin_ycbcr(src_rgb: np.ndarray, dst_rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Shift mean/std of src_rgb in YCbCr space to blend smoothly with dst_rgb skin tone."""
    def _rgb2ycbcr(a):
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        y = 0.299 * r + 0.587 * g + 0.114 * b
        cb = -0.168736 * r - 0.331264 * g + 0.5 * b + 128.0
        cr = 0.5 * r - 0.418688 * g - 0.081312 * b + 128.0
        return np.stack([y, cb, cr], axis=-1)

    def _ycbcr2rgb(a):
        y, cb, cr = a[..., 0], a[..., 1] - 128.0, a[..., 2] - 128.0
        r = y + 1.402 * cr
        g = y - 0.344136 * cb - 0.714136 * cr
        b = y + 1.772 * cb
        return np.clip(np.stack([r, g, b], axis=-1), 0, 255)

    sy = _rgb2ycbcr(src_rgb.astype(np.float32))
    dy = _rgb2ycbcr(dst_rgb.astype(np.float32))
    m = mask > 0.4
    if m.sum() < 64:
        return src_rgb
    for ch in range(3):
        sm, ss = sy[..., ch][m].mean(), sy[..., ch][m].std() + 1e-4
        dm, ds = dy[..., ch][m].mean(), dy[..., ch][m].std() + 1e-4
        # Partial match keeps natural contrast while harmonizing skin tone
        ratio = np.clip(ds / ss, 0.7, 1.35)
        sy[..., ch] = (sy[..., ch] - sm) * (0.65 * ratio + 0.35) + (0.65 * dm + 0.35 * sm)
    return _ycbcr2rgb(sy).astype(np.uint8)


def bake_face_texture(
    photo: Image.Image,
    donor_albedo: Image.Image,
    match_skin: bool = True,
) -> Image.Image:
    """Project a frontal portrait photo onto a Fox Engine face_bsm_alp.ftex UV texture."""
    base = donor_albedo.convert("RGBA")
    w, h = base.size

    # Crop central face region from portrait photo
    pw, ph = photo.size
    side = min(pw, ph)
    px0 = (pw - side) // 2
    py0 = max(0, int((ph - side) * 0.35))
    face_crop = photo.convert("RGB").crop((px0, py0, px0 + side, py0 + side))

    # Fox Engine face UV window (eyes/nose/mouth/cheeks center)
    ux0, uy0 = int(w * 0.25), int(h * 0.16)
    ux1, uy1 = int(w * 0.75), int(h * 0.78)
    uw, uh = ux1 - ux0, uy1 - uy0
    projected = face_crop.resize((uw, uh), Image.LANCZOS)

    # Soft elliptical alpha mask for seamless blending into temples/neck/ears
    mask_img = Image.new("L", (uw, uh), 0)
    md = ImageDraw.Draw(mask_img)
    md.ellipse((int(uw * 0.08), int(uh * 0.06), int(uw * 0.92), int(uh * 0.94)), fill=255)
    mask_img = mask_img.filter(ImageFilter.GaussianBlur(max(4, uw // 18)))

    mask_f = np.asarray(mask_img, np.float32) / 255.0
    dst_patch = np.asarray(base.crop((ux0, uy0, ux1, uy1)), np.uint8)
    src_patch = np.asarray(projected, np.uint8)

    if match_skin:
        src_patch = _match_skin_ycbcr(src_patch, dst_patch[..., :3], mask_f)

    blended_rgb = (
        src_patch.astype(np.float32) * mask_f[..., None]
        + dst_patch[..., :3].astype(np.float32) * (1.0 - mask_f[..., None])
    ).clip(0, 255).astype(np.uint8)
    out_patch = np.dstack([blended_rgb, dst_patch[..., 3]])
    result = base.copy()
    result.paste(Image.fromarray(out_patch, "RGBA"), (ux0, uy0))
    return result


def install_face_livecpk(
    session: FLSession,
    face_index: FaceIndex,
    target_player_id: int,
    new_albedo: Image.Image,
    donor_player_id: int | None = None,
) -> list[str]:
    """Install baked face_bsm_alp.ftex + donor FPK/FTEX files into SiderAddons\\livecpk\\FLOTPE."""
    donor_id = donor_player_id or target_player_id
    out_root = os.path.join(
        session.output_livecpk_dir,
        "Asset", "model", "character", "face", "real", str(target_player_id),
    )
    written: list[str] = []

    for sub in DONOR_FILES:
        dst = os.path.join(out_root, *sub.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if sub.endswith("face_bsm_alp.ftex"):
            if os.path.isfile(dst):
                backup.make_backup(dst)
            with open(dst, "wb") as fh:
                fh.write(ftex.from_image(new_albedo.convert("RGBA")))
            written.append(dst)
        else:
            raw = face_index.read_face_file(donor_id, sub)
            if raw:
                if os.path.isfile(dst):
                    backup.make_backup(dst)
                with open(dst, "wb") as fh:
                    fh.write(raw)
                written.append(dst)

    if session.sider_dir:
        ensure_sider_livecpk_root(session.sider_dir, LIVECPK_ROOT_NAME)
    face_index.rebuild()
    return written
