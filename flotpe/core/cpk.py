"""CRI CPK archive reader (PES 2021 / Football Life): fast TOC parsing + CRILAYLA decompression."""

import struct


def _unmask(b: bytes) -> bytes:
    if b[:4] == b"@UTF":
        return b
    out = bytearray(b)
    m = 0x655F
    for i in range(len(out)):
        out[i] ^= m & 0xFF
        m = (m * 0x4115) & 0xFFFFFFFF
    return bytes(out)


_FMT = {0: ">B", 1: ">b", 2: ">H", 3: ">h", 4: ">I", 5: ">i", 6: ">Q", 7: ">q", 8: ">f"}


def read_utf(b: bytes) -> list[dict]:
    b = _unmask(b)
    if b[:4] != b"@UTF":
        raise ValueError("not an @UTF table")
    size = struct.unpack_from(">I", b, 4)[0]
    d = b[8:8 + size]
    _, rows_off, str_off, data_off = struct.unpack_from(">HHII", d, 0)
    _, ncol, row_len, nrows = struct.unpack_from(">IHHI", d, 12)

    def s(o: int) -> str:
        e = d.index(b"\0", str_off + o)
        return d[str_off + o:e].decode("utf-8", errors="replace")

    def val(p: int, typ: int):
        if typ in _FMT:
            n = struct.calcsize(_FMT[typ])
            return struct.unpack_from(_FMT[typ], d, p)[0], p + n
        if typ == 0xA:
            return s(struct.unpack_from(">I", d, p)[0]), p + 4
        if typ == 0xB:
            o, ln = struct.unpack_from(">II", d, p)
            return d[data_off + o:data_off + o + ln], p + 8
        raise ValueError(f"@UTF type {typ}")

    p = 24
    cols = []
    for _ in range(ncol):
        flags = d[p]
        name = s(struct.unpack_from(">I", d, p + 1)[0])
        p += 5
        storage, typ, const = flags & 0xF0, flags & 0x0F, None
        if storage == 0x30:
            const, p = val(p, typ)
        cols.append((name, storage, typ, const))

    rows = []
    for r in range(nrows):
        p = rows_off + r * row_len
        row = {}
        for name, storage, typ, const in cols:
            if storage == 0x50:
                row[name], p = val(p, typ)
            elif storage == 0x30:
                row[name] = const
            else:
                row[name] = None
        rows.append(row)
    return rows


class Cpk:
    """Opened .cpk archive: `files` maps 'dir/name' -> (offset, size, extract_size)."""

    def __init__(self, path: str):
        self.path = path
        self.files: dict[str, tuple[int, int, int]] = {}
        with open(path, "rb") as f:
            h = f.read(16)
            if h[:4] != b"CPK ":
                raise ValueError(f"{path} is not a CPK archive")
            hdr = read_utf(f.read(struct.unpack_from("<Q", h, 8)[0]))[0]
            toc = hdr.get("TocOffset")
            if not toc:
                return
            content = hdr.get("ContentOffset") or toc
            f.seek(toc)
            th = f.read(16)
            if th[:4] != b"TOC ":
                raise ValueError(f"{path}: no TOC")
            rows = read_utf(f.read(struct.unpack_from("<Q", th, 8)[0]))
        base = min(toc, content)
        for r in rows:
            dname = r.get("DirName") or ""
            fname = r.get("FileName") or ""
            name = (dname + "/" if dname else "") + fname
            self.files[name] = (
                r["FileOffset"] + base,
                r["FileSize"],
                r.get("ExtractSize") or r["FileSize"],
            )

    def read(self, name: str) -> bytes:
        off, size, _ = self.files[name]
        with open(self.path, "rb") as f:
            f.seek(off)
            b = f.read(size)
        if b[:8] == b"CRILAYLA":
            b = crilayla(b)
        return b


def crilayla(src: bytes) -> bytes:
    usize, hoff = struct.unpack_from("<II", src, 8)
    out = bytearray(usize + 0x100)
    out[:0x100] = src[hoff + 0x10:hoff + 0x10 + 0x100]
    pos = len(src) - 0x100 - 1
    out_end = 0x100 + usize - 1
    pool = 0
    left = 0

    def bits(n: int) -> int:
        nonlocal pos, pool, left
        v = 0
        got = 0
        while got < n:
            if left == 0:
                pool = src[pos]
                left = 8
                pos -= 1
            take = min(left, n - got)
            v = (v << take) | ((pool >> (left - take)) & ((1 << take) - 1))
            left -= take
            got += take
        return v

    done = 0
    lens = (2, 3, 5, 8)
    while done < usize:
        if bits(1):
            ref = out_end - done + bits(13) + 3
            length = 3
            level = 0
            while True:
                if level < len(lens):
                    t = bits(lens[level])
                    length += t
                    if t != (1 << lens[level]) - 1:
                        break
                    level += 1
                else:
                    t = bits(8)
                    length += t
                    if t != 255:
                        break
            for _ in range(length):
                out[out_end - done] = out[ref]
                ref -= 1
                done += 1
        else:
            out[out_end - done] = bits(8)
            done += 1
    return bytes(out)
