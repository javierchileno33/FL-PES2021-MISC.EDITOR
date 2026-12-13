"""Shared preview helper for the Minifaces tab (the single-player tab was removed in 0.1.7)."""

from PIL import Image
from PySide6.QtGui import QImage, QPixmap


def _pix(img: Image.Image, size: int = 256, bg=(255, 0, 255, 255)) -> QPixmap:
    base = Image.new("RGBA", img.size, bg)
    base.alpha_composite(img.convert("RGBA"))
    base = base.resize((size, size), Image.NEAREST if img.size[0] < size else Image.LANCZOS)
    data = base.tobytes("raw", "RGBA")
    return QPixmap.fromImage(QImage(data, size, size, QImage.Format_RGBA8888).copy())
