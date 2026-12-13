"""AI background removal for minifaces (small salient-object model through onnxruntime).

Same idea as the MiniFace Maker tool: crop the face area, then an AI model cuts the person out. The model
(`silueta`, 43 MB, from the rembg project releases) is downloaded once to %APPDATA%\\FLOTPE\\models.
If onnxruntime or the model is not available the caller falls back to the old flood-fill cut.
"""

import os
import urllib.request

import numpy as np
from PIL import Image, ImageFilter

MODEL_NAME = "silueta.onnx"
MODEL_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/silueta.onnx"
_session = None


def model_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "FLOTPE", "models")


def model_path() -> str:
    return os.path.join(model_dir(), MODEL_NAME)


def ensure_model(progress=None) -> str:
    """Return the model path, downloading it on first use."""
    path = model_path()
    if os.path.isfile(path) and os.path.getsize(path) > 1_000_000:
        return path
    os.makedirs(model_dir(), exist_ok=True)
    req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "EZ-MISC-EDITOR/0.1"})
    tmp = path + ".part"
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as fh:  # noqa: S310 - fixed https URL
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done, total)
    os.replace(tmp, path)
    return path


def _get_session(progress=None):
    global _session
    if _session is None:
        import onnxruntime as ort
        _session = ort.InferenceSession(ensure_model(progress), providers=["CPUExecutionProvider"])
    return _session


def available() -> bool:
    try:
        import onnxruntime  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def ai_cut(img: Image.Image, progress=None) -> Image.Image:
    """RGBA copy of img with the background made transparent by the AI model."""
    sess = _get_session(progress)
    rgb = img.convert("RGB")
    x = np.asarray(rgb.resize((320, 320), Image.LANCZOS), np.float32)
    x = x / max(float(x.max()), 1e-6)
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    pred = sess.run(None, {sess.get_inputs()[0].name: x})[0][0, 0]
    pred = (pred - pred.min()) / max(float(pred.max() - pred.min()), 1e-6)
    pred = np.clip((pred - 0.5) * 2.2 + 0.5, 0, 1)  # firmer edges
    mask = Image.fromarray((pred * 255).astype(np.uint8), "L").resize(rgb.size, Image.LANCZOS)
    mask = mask.filter(ImageFilter.GaussianBlur(0.8))
    out = img.convert("RGBA")
    a = np.minimum(np.asarray(out)[..., 3], np.asarray(mask))
    arr = np.asarray(out).copy()
    arr[..., 3] = a
    return Image.fromarray(arr, "RGBA")


def auto_head_box(cut: Image.Image) -> tuple[int, int, int, int]:
    """Square box (l, t, r, b) around head and shoulders from a cut-out image (alpha = person).

    Takes the person's bounding box; when the subject is much taller than wide (full body / torso) only the
    top part (head + shoulders, about the subject's width) is kept.
    """
    a = np.asarray(cut.convert("RGBA"))[..., 3] > 40
    ys, xs = np.where(a)
    if len(xs) == 0:
        return 0, 0, cut.width, cut.height
    l, r, t, b = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    w, h = r - l, b - t
    side = max(min(w, h) if h <= w * 1.15 else int(w * 1.05), 8)
    top = a[t:t + side]
    cx = int(np.median(np.where(top)[1])) if top.any() else (l + r) // 2
    left = max(0, min(cut.width - side, cx - side // 2))
    return left, t, min(cut.width, left + side), min(cut.height, t + side)
