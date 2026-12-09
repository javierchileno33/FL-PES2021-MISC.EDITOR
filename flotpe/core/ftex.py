"""Fox Engine FTEX texture decoder & encoder (PES 2018-2021 / Football Life)."""

import io
import struct
import zlib

from PIL import Image


def mip0(b: bytes) -> tuple[int, int, int, bytes]:
    if b[:4] != b"FTEX":
        raise ValueError("not an FTEX texture")
    fmt, w, h = struct.unpack_from("<HHH", b, 8)
    off, size, packed, idx, ftexs, chunks = struct.unpack_from("<IIIBBH", b, 64)
    if ftexs != 0:
        raise ValueError("texture data is in a separate .ftexs file")
    out = bytearray()
    for c in range(max(chunks, 1)):
        if chunks == 0:
            out += b[off:off + packed]
            break
        cs, ds, co = struct.unpack_from("<HHI", b, off + 8 * c)
        start = off + (co & 0x7FFFFFFF)
        raw = b[start:start + cs]
        if co & 0x80000000:
            out += raw
        else:
            try:
                out += zlib.decompress(raw)
            except zlib.error:
                out += raw
    return fmt, w, h, bytes(out[:size])


def _dds(w: int, h: int, fourcc: bytes, data: bytes) -> bytes:
    pf = struct.pack("<II4sIIIII", 32, 4, fourcc, 0, 0, 0, 0, 0)
    head = struct.pack("<4sIIIIIII", b"DDS ", 124, 0x1007 | 0x80000, h, w, len(data), 0, 1)
    return head + b"\0" * 44 + pf + struct.pack("<IIIII", 0x1000, 0, 0, 0, 0) + data


def to_image(b: bytes) -> Image.Image:
    """Decode FTEX bytes to an RGBA PIL Image."""
    fmt, w, h, data = mip0(b)
    n = w * h
    if len(data) >= n * 4:
        return Image.frombytes("RGBA", (w, h), data[:n * 4], "raw", "BGRA")
    fourcc = b"DXT1" if len(data) * 2 <= n else b"DXT5"
    return Image.open(io.BytesIO(_dds(w, h, fourcc, data))).convert("RGBA")


def from_image(img: Image.Image) -> bytes:
    """Encode a PIL Image into a Fox Engine FTEX (format 0 = BGRA8888, zlib-chunked mip0)."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    raw_bgra = rgba.tobytes("raw", "BGRA")
    chunk_size = 0x8000  # 32 KB chunks (fits u16)
    chunks = []
    for pos in range(0, len(raw_bgra), chunk_size):
        block = raw_bgra[pos:pos + chunk_size]
        comp = zlib.compress(block, 6)
        if len(comp) < len(block) and len(comp) <= 0xFFFF:
            chunks.append((comp, len(block), False))
        else:
            chunks.append((block, len(block), True))

    mip_table_off = 64
    mip_data_off = mip_table_off + 16
    chunk_table = bytearray()
    chunk_body = bytearray()
    rel_off = 8 * len(chunks)
    for payload, real_len, stored in chunks:
        co = rel_off | (0x80000000 if stored else 0)
        chunk_table += struct.pack("<HHI", len(payload), real_len, co)
        chunk_body += payload
        rel_off += len(payload)

    mip_blob = bytes(chunk_table) + bytes(chunk_body)
    # FTEX 64-byte header:
    # 0: "FTEX", 4: version float 2.04, 8: fmt=0 (BGRA), 10: w, 12: h, 14: depth=1, 16: mip_count=1
    header = bytearray(64)
    struct.pack_into("<4sfHHHHB", header, 0, b"FTEX", 2.04, 0, w, h, 1, 1)
    # 16-byte mip0 descriptor
    mip_desc = struct.pack("<IIIBBH", mip_data_off, len(raw_bgra), len(mip_blob), 0, 0, len(chunks))
    return bytes(header) + mip_desc + mip_blob


def load_any_image(data: bytes) -> Image.Image:
    """Decode FTEX, DDS, or PNG/JPEG bytes into an RGBA PIL Image."""
    if data[:4] == b"FTEX":
        return to_image(data)
    return Image.open(io.BytesIO(data)).convert("RGBA")
