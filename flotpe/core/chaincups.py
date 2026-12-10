"""Tell fl26chain.dll which leagues fill a national cup (what FL Mod Studio does with `cupall=1`).

FL 2027 fills the national cup of a region with the region's "first league" (the one with the LOWEST
regulation id) plus the league linked below it. A league added by the editor (Primera B, reg 11 < 67)
therefore takes the cup over or stays out of it. `fl26chain.lua` can be told the exact leagues:
`CUPS = { {cup_reg, upper_reg, lower_reg, both, max_clubs}, ... }` (all regulation ids, not comp ids).

The editor keeps a managed block in `modules\\fl26chain.lua`, right before the line that builds the
DLL config. It only applies when the world file `fl26world.txt` is absent (`#CUPS == 0`).
"""

import os
import re

from . import backup

BEGIN = "-- MEGA-CUPS BEGIN (managed by the editor)"
END = "-- MEGA-CUPS END"
_ANCHOR = re.compile(r'^[ \t]*cfg\s*=\s*ffi\.new\("fl26_chain_cfg_t\[\?\]"', re.M)
_ENTRY = re.compile(r"\{\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*true\s*,\s*(\d+)\s*\}")
# sizes the cup screen can draw (Mod Studio doc): 2-16, 18, 20, 24, 28, 30, 32 clubs
VALID_SIZES = tuple(range(2, 17)) + (18, 20, 24, 28, 30, 32)


def _path(sider_dir: str) -> str:
    return os.path.join(sider_dir, "modules", "fl26chain.lua")


def _block_span(text: str):
    a = text.find(BEGIN)
    if a < 0:
        return None
    b = text.find(END, a)
    if b < 0:
        return None
    return a, b + len(END)


def read_cups(sider_dir: str) -> list[tuple[int, int, int, int]]:
    """(cup_reg, upper_reg, lower_reg, max_clubs) of the managed block."""
    p = _path(sider_dir)
    if not os.path.isfile(p):
        return []
    with open(p, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    span = _block_span(text)
    if not span:
        return []
    return [tuple(int(x) for x in m.groups()) for m in _ENTRY.finditer(text[span[0]:span[1]])]


def fit_size(n: int) -> int:
    """Largest size the cup screen can draw that is <= n (min 2)."""
    return max((s for s in VALID_SIZES if s <= n), default=2)


def set_cup(sider_dir: str, cup_reg: int, upper_reg: int, lower_reg: int, max_clubs: int,
            backup_root: str | None = None) -> str:
    """Add or replace the entry of `cup_reg` in the managed block of fl26chain.lua. Returns the file path."""
    p = _path(sider_dir)
    if not os.path.isfile(p):
        raise FileNotFoundError(
            "fl26chain.lua not found in SiderAddons\\modules. Install the FL26 pack first (Tools menu)."
        )
    with open(p, encoding="utf-8", errors="replace", newline="") as fh:
        text = fh.read()
    nl = "\r\n" if "\r\n" in text else "\n"
    entries = {c[0]: c for c in read_cups(sider_dir)}
    entries[cup_reg] = (cup_reg, upper_reg, lower_reg, max_clubs)
    body = ", ".join("{ %d, %d, %d, true, %d }" % (c[0], c[1], c[2], c[3]) for c in entries.values())
    block = nl.join([
        BEGIN,
        "if #CUPS == 0 then CUPS = { %s } end" % body,
        END,
    ])
    span = _block_span(text)
    if span:
        new = text[:span[0]] + block + text[span[1]:]
    else:
        m = _ANCHOR.search(text)
        if not m:
            raise ValueError("fl26chain.lua has an unexpected layout (no 'cfg = ffi.new(...)' line).")
        new = text[:m.start()] + block + nl + text[m.start():]
    backup.make_backup(p, backup_root)
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(new)
    return p
