"""PES 2021 / Football Life 2027 2048x2048 kit UV layout, plain kit generator, and UV test kit."""

from PIL import Image, ImageDraw

W, H = 2048, 2048

# Verified 2048x2048 UV regions (FL-PES-2021-CONOCIMIENTO doc 04)
REGIONS = {
    "front":        (635,  940, 1415, 1855),
    "back":         (666,   20, 1382,  925),   # upside down (neck at bottom y=925)
    "sleeve_right": (1400, 180, 2020,  560),   # shoulder at x=1400
    "sleeve_left":  (28,   180,  648,  560),   # shoulder at x=648
    "shorts_right": (1460, 1260, 2010, 1840),
    "shorts_left":  (38,   1260,  588, 1840),
    "sock_right":   (1480, 620, 1990, 1180),
    "sock_left":    (50,   620,  560, 1180),
    "collar":       (780, 1870, 1268, 2020),
}


def plain_kit(
    shirt_rgb=(200, 30, 35),
    shorts_rgb=(240, 240, 245),
    socks_rgb=(200, 30, 35),
    accent_rgb=(255, 255, 255),
) -> Image.Image:
    """Create a clean 2048x2048 RGBA kit texture with base colours for shirt, shorts, socks, and collar."""
    img = Image.new("RGBA", (W, H), (*shirt_rgb, 255))
    d = ImageDraw.Draw(img)
    for k in ("shorts_right", "shorts_left"):
        d.rectangle(REGIONS[k], fill=(*shorts_rgb, 255))
    for k in ("sock_right", "sock_left"):
        d.rectangle(REGIONS[k], fill=(*socks_rgb, 255))
    d.rectangle(REGIONS["collar"], fill=(*accent_rgb, 255))
    # Subtle cuff trim on sleeves
    sr = REGIONS["sleeve_right"]
    d.rectangle((sr[2] - 48, sr[1], sr[2], sr[3]), fill=(*accent_rgb, 255))
    sl = REGIONS["sleeve_left"]
    d.rectangle((sl[0], sl[1], sl[0] + 48, sl[3]), fill=(*accent_rgb, 255))
    return img


def uv_test_kit() -> Image.Image:
    """Generate a labelled 2048x2048 UV test kit to verify region alignment in-game or in Blender."""
    palette = {
        "front":        (220, 60, 60),
        "back":         (60, 120, 220),
        "sleeve_right": (230, 160, 40),
        "sleeve_left":  (180, 200, 50),
        "shorts_right": (50, 180, 120),
        "shorts_left":  (40, 150, 170),
        "sock_right":   (150, 70, 200),
        "sock_left":    (190, 80, 160),
        "collar":       (240, 240, 240),
    }
    img = Image.new("RGBA", (W, H), (45, 48, 54, 255))
    d = ImageDraw.Draw(img)
    for name, box in REGIONS.items():
        col = palette.get(name, (120, 120, 120))
        d.rectangle(box, fill=(*col, 255), outline=(255, 255, 255, 255), width=4)
        cx = (box[0] + box[2]) // 2
        cy = (box[1] + box[3]) // 2
        d.text((cx - 40, cy - 8), name.upper(), fill=(0, 0, 0, 255))
    return img
