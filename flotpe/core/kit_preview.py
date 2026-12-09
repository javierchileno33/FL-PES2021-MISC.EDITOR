"""2D Front & Back kit renderer from PES 2021 / Football Life 2048x2048 UV kit textures."""

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def _crop_norm(im: Image.Image, x0: float, y0: float, x1: float, y1: float) -> Image.Image:
    w, h = im.size
    box = (
        int(round(x0 / 2048.0 * w)),
        int(round(y0 / 2048.0 * h)),
        int(round(x1 / 2048.0 * w)),
        int(round(y1 / 2048.0 * h)),
    )
    return im.crop(box)


def _apply_vertical_shading(img: Image.Image, strength: float = 0.16) -> Image.Image:
    """Subtle cylindrical shading across width so jersey/shorts look like fabric, not flat boxes."""
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32)
    h, w = arr.shape[:2]
    xs = np.linspace(-1.0, 1.0, w, dtype=np.float32)
    shade = 1.0 - strength * (xs * xs)
    arr[:, :, :3] = np.clip(arr[:, :, :3] * shade[None, :, None], 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def _render_single_kit(
    torso_src: Image.Image,
    sleeve_left_src: Image.Image,
    sleeve_right_src: Image.Image,
    shorts_left_src: Image.Image,
    shorts_right_src: Image.Image,
    is_front: bool,
) -> Image.Image:
    """Compose one 2D kit figure (jersey + sleeves + collar + shorts) on a 320x440 transparent canvas."""
    cw, ch = 320, 440
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    # --- Sleeves (drawn slightly behind torso edges) ---
    sw, sh = 76, 112
    # Viewer's left sleeve (angled down-left)
    sl = sleeve_left_src.resize((sw, sh), Image.Resampling.LANCZOS)
    sl = _apply_vertical_shading(sl, 0.14)
    sl_mask = Image.new("L", (sw, sh), 0)
    d = ImageDraw.Draw(sl_mask)
    d.polygon([(8, 0), (sw - 1, 0), (sw - 1, sh - 1), (0, sh - 10)], fill=255)
    sl.putalpha(sl_mask)
    sl_rot = sl.rotate(-26, resample=Image.Resampling.BICUBIC, expand=True)
    canvas.alpha_composite(sl_rot, (18, 22))

    # Viewer's right sleeve (angled down-right)
    sr = sleeve_right_src.resize((sw, sh), Image.Resampling.LANCZOS)
    sr = _apply_vertical_shading(sr, 0.14)
    sr_mask = Image.new("L", (sw, sh), 0)
    d = ImageDraw.Draw(sr_mask)
    d.polygon([(0, 0), (sw - 9, 0), (sw - 1, sh - 10), (0, sh - 1)], fill=255)
    sr.putalpha(sr_mask)
    sr_rot = sr.rotate(26, resample=Image.Resampling.BICUBIC, expand=True)
    canvas.alpha_composite(sr_rot, (cw - 18 - sr_rot.width, 22))

    # --- Torso ---
    tw, th = 166, 232
    torso = torso_src.resize((tw, th), Image.Resampling.LANCZOS)
    torso = _apply_vertical_shading(torso, 0.16)

    t_mask = Image.new("L", (tw, th), 0)
    td = ImageDraw.Draw(t_mask)
    # Natural jersey body silhouette with tapered waist
    td.polygon(
        [
            (18, 4),
            (tw - 19, 4),
            (tw - 1, 22),
            (tw - 6, th - 14),
            (tw - 14, th - 1),
            (13, th - 1),
            (5, th - 14),
            (0, 22),
        ],
        fill=255,
    )
    # Neckline cutout (deeper on front, shallower on back)
    neck_h = 26 if is_front else 14
    td.ellipse((tw // 2 - 30, -neck_h, tw // 2 + 30, neck_h), fill=0)
    torso.putalpha(t_mask)

    tx = (cw - tw) // 2
    ty = 18
    canvas.alpha_composite(torso, (tx, ty))

    # Subtle collar rim
    draw = ImageDraw.Draw(canvas)
    draw.arc(
        (tx + tw // 2 - 30, ty - neck_h, tx + tw // 2 + 30, ty + neck_h),
        start=5,
        end=175,
        fill=(220, 228, 238, 160),
        width=2,
    )

    # --- Shorts ---
    sh_w, sh_h = 158, 148
    leg_w = sh_w // 2
    leg_l = shorts_left_src.resize((leg_w, sh_h), Image.Resampling.LANCZOS)
    leg_r = shorts_right_src.resize((leg_w, sh_h), Image.Resampling.LANCZOS)
    shorts = Image.new("RGBA", (sh_w, sh_h), (0, 0, 0, 0))
    shorts.paste(leg_l, (0, 0))
    shorts.paste(leg_r, (leg_w, 0))
    shorts = _apply_vertical_shading(shorts, 0.16)

    s_mask = Image.new("L", (sh_w, sh_h), 0)
    sd = ImageDraw.Draw(s_mask)
    # Two-leg shorts polygon with center gap
    sd.polygon(
        [
            (12, 0),
            (sh_w - 13, 0),
            (sh_w - 1, sh_h - 6),
            (sh_w // 2 + 10, sh_h - 1),
            (sh_w // 2 + 3, sh_h // 2 + 12),
            (sh_w // 2 - 3, sh_h // 2 + 12),
            (sh_w // 2 - 10, sh_h - 1),
            (0, sh_h - 6),
        ],
        fill=255,
    )
    shorts.putalpha(s_mask)
    sx = (cw - sh_w) // 2
    sy = ty + th + 12
    canvas.alpha_composite(shorts, (sx, sy))

    # Soft drop shadow behind the whole kit so white kits stand out cleanly on dark bg
    alpha = canvas.getchannel("A")
    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    shadow_alpha = alpha.filter(ImageFilter.GaussianBlur(4))
    shadow.paste((0, 0, 0, 110), mask=shadow_alpha)
    out = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    out.alpha_composite(shadow, (0, 4))
    out.alpha_composite(canvas, (0, 0))
    return out


def render_front_back(kit_img: Image.Image, lang: str = "es") -> Image.Image:
    """Render a 2D side-by-side Front & Back preview from a PES 2021/FL kit texture."""
    # Strip FTEX alpha (BC7 kits often store alpha=0 on fabric pixels, which causes PIL LANCZOS to turn RGB black)
    im = kit_img.convert("RGB").convert("RGBA")

    # PES 2021 UV coordinates (2048x2048):
    # Front chest: x 635..1415, y 940..1855 (right side up)
    front_torso = _crop_norm(im, 635, 940, 1415, 1855)
    # Back: x 666..1382, y 20..925 (stored upside-down -> rotate 180°)
    back_torso = _crop_norm(im, 666, 20, 1382, 925).rotate(180)

    # Sleeves:
    # Right sleeve on texture (x 1390..2040, y 165..575): shoulder at left (1390), cuff at right (2040)
    # PIL rotate(-90) = 90° clockwise -> left edge (shoulder) goes to TOP, right edge (cuff) goes to BOTTOM!
    sleeve_r_front = _crop_norm(im, 1400, 180, 2020, 560).rotate(-90, expand=True)
    # Left sleeve on texture (x 8..658, y 165..575): cuff at left (8), shoulder at right (658)
    # PIL rotate(90) = 90° counter-clockwise -> right edge (shoulder) goes to TOP, left edge (cuff) goes to BOTTOM!
    sleeve_l_front = _crop_norm(im, 28, 180, 648, 560).rotate(90, expand=True)

    # Back sleeves (swapped sides + flipped horizontally)
    sleeve_l_back = sleeve_l_front.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    sleeve_r_back = sleeve_r_front.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

    # Shorts:
    # Right leg (x 1460..2020, y 1240..1860): waist at left (1460), hem at right (2020) -> rotate -90 puts waist at top
    # Left leg  (x 28..588, y 1240..1860): hem at left (28), waist at right (588) -> rotate 90 puts waist at top
    short_r = _crop_norm(im, 1460, 1260, 2010, 1840).rotate(-90, expand=True)
    short_l = _crop_norm(im, 38, 1260, 588, 1840).rotate(90, expand=True)

    front_fig = _render_single_kit(
        front_torso, sleeve_r_front, sleeve_l_front, short_r, short_l, is_front=True
    )
    back_fig = _render_single_kit(
        back_torso,
        sleeve_l_back,
        sleeve_r_back,
        short_l.transpose(Image.Transpose.FLIP_LEFT_RIGHT),
        short_r.transpose(Image.Transpose.FLIP_LEFT_RIGHT),
        is_front=False,
    )

    # Compose side-by-side card (680x476)
    card_w, card_h = 680, 476
    card = Image.new("RGBA", (card_w, card_h), (15, 20, 26, 255))
    card.alpha_composite(front_fig, (16, 28))
    card.alpha_composite(back_fig, (344, 28))

    # Divider & labels
    d = ImageDraw.Draw(card)
    d.line([(card_w // 2, 18), (card_w // 2, card_h - 18)], fill=(43, 52, 65, 255), width=1)
    lbl_front = "FRENTE" if lang == "es" else "FRONT"
    lbl_back = "ESPALDA" if lang == "es" else "BACK"
    d.text((176 - len(lbl_front) * 3, 10), lbl_front, fill=(154, 167, 184, 255))
    d.text((504 - len(lbl_back) * 3, 10), lbl_back, fill=(154, 167, 184, 255))
    return card
