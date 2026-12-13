"""Crop editor: drag a square over the face (wheel or bottom-right corner to resize), then OK."""

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class _CropArea(QWidget):
    def __init__(self, img: Image.Image, box):
        super().__init__()
        self.img = img.convert("RGB")
        self.pm = QPixmap.fromImage(QImage(self.img.tobytes("raw", "RGB"), self.img.width, self.img.height,
                                           self.img.width * 3, QImage.Format_RGB888).copy())
        w, h = self.img.size
        side = min(w, h)
        self.box = list(box) if box else [(w - side) / 2, 0, (w + side) / 2, side]  # image coords (square)
        self.setMinimumSize(640, 480)
        self.setMouseTracking(True)
        self._mode = None
        self._grab = QPointF()

    def _scale(self):
        k = min(self.width() / self.img.width, self.height() / self.img.height)
        ox = (self.width() - self.img.width * k) / 2
        oy = (self.height() - self.img.height * k) / 2
        return k, ox, oy

    def _rect(self) -> QRectF:
        k, ox, oy = self._scale()
        l, t, r, b = self.box
        return QRectF(ox + l * k, oy + t * k, (r - l) * k, (b - t) * k)

    def paintEvent(self, _e):
        k, ox, oy = self._scale()
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#222"))
        p.drawPixmap(QRectF(ox, oy, self.img.width * k, self.img.height * k).toRect(), self.pm)
        r = self._rect()
        pen = QPen(QColor("#33ff99"), 2, Qt.DashLine)
        p.setPen(pen)
        p.drawRect(r)
        p.fillRect(QRectF(r.right() - 9, r.bottom() - 9, 18, 18), QColor("#33ff99"))

    def _clamp(self):
        w, h = self.img.size
        l, t, r, b = self.box
        side = max(16.0, min(r - l, w, h))
        l = max(0.0, min(w - side, l))
        t = max(0.0, min(h - side, t))
        self.box = [l, t, l + side, t + side]

    def mousePressEvent(self, e):
        r = self._rect()
        pos = e.position()
        if QRectF(r.right() - 16, r.bottom() - 16, 32, 32).contains(pos):
            self._mode = "size"
        elif r.contains(pos):
            self._mode = "move"
            self._grab = pos - r.topLeft()
        else:
            self._mode = None

    def mouseMoveEvent(self, e):
        if not self._mode:
            return
        k, ox, oy = self._scale()
        pos = e.position()
        if self._mode == "move":
            l = (pos.x() - self._grab.x() - ox) / k
            t = (pos.y() - self._grab.y() - oy) / k
            side = self.box[2] - self.box[0]
            self.box = [l, t, l + side, t + side]
        else:
            side = max((pos.x() - ox) / k - self.box[0], (pos.y() - oy) / k - self.box[1])
            self.box[2] = self.box[0] + side
            self.box[3] = self.box[1] + side
        self._clamp()
        self.update()

    def mouseReleaseEvent(self, _e):
        self._mode = None

    def wheelEvent(self, e):
        side = self.box[2] - self.box[0]
        cx, cy = (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2
        side *= 0.92 if e.angleDelta().y() > 0 else 1.08
        side = max(16.0, min(side, min(self.img.size)))
        self.box = [cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2]
        self._clamp()
        self.update()


class CropDialog(QDialog):
    def __init__(self, parent, path: str, title: str, box=None):
        super().__init__(parent)
        self.setWindowTitle(f"Crop - {title}")
        self.resize(900, 700)
        self.area = _CropArea(Image.open(path), box)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Drag the square over the head and shoulders; mouse wheel or the corner square resizes it."))
        v.addWidget(self.area, 1)
        row = QHBoxLayout()
        b_ok = QPushButton("OK")
        b_ok.clicked.connect(self.accept)
        b_auto = QPushButton("Automatic (no manual crop)")
        b_auto.clicked.connect(self._auto)
        b_cancel = QPushButton("Cancel")
        b_cancel.clicked.connect(self.reject)
        for b in (b_ok, b_auto, b_cancel):
            row.addWidget(b)
        v.addLayout(row)
        self.auto = False

    def _auto(self) -> None:
        self.auto = True
        self.accept()

    def result_box(self):
        """(l, t, r, b) in image pixels, or None for automatic."""
        if self.auto:
            return None
        return tuple(int(round(x)) for x in self.area.box)
