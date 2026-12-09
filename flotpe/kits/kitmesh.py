"""3D player kit mesh mapped to the Football Life 2027 / PES 2021 2048x2048 UV layout.

Pure Python (no Qt/Blender dependencies) so it is shared by kit3d.py and blender_addon.py.
"""

import math


def point(angle: float, rx: float, ry: float, z: float, cx: float = 0.0):
    t = math.radians(angle)
    return (cx + rx * math.sin(t), -ry * math.cos(t), z)


def shirt_front(grid):
    # Front torso: angle -90..+90 mapped to x=635..1415, y=940 (neck)..1855 (waist)
    rows = (
        (940,  1.560, 0.080, 0.074),
        (1040, 1.515, 0.180, 0.105),
        (1170, 1.455, 0.222, 0.122),
        (1340, 1.370, 0.205, 0.130),
        (1550, 1.200, 0.180, 0.115),
        (1710, 1.060, 0.188, 0.120),
        (1855, 0.960, 0.196, 0.126),
    )
    n = 28
    xyz, uvs = [], []
    for y, z, rx, ry in rows:
        r_xyz, r_uv = [], []
        for i in range(n + 1):
            t = i / float(n)
            ang = -90.0 + 180.0 * t
            u = 635.0 + (1415.0 - 635.0) * t
            r_xyz.append(point(ang, rx, ry, z))
            r_uv.append((u, y))
        xyz.append(r_xyz)
        uvs.append(r_uv)
    grid(xyz, uvs)


def shirt_back(grid):
    # Back torso is upside down in PES 2021 UV: neck at y=925, waist at y=20, x=666..1382
    rows = (
        (925, 1.560, 0.080, 0.074),
        (820, 1.515, 0.180, 0.105),
        (690, 1.455, 0.222, 0.122),
        (520, 1.370, 0.205, 0.130),
        (310, 1.200, 0.180, 0.115),
        (150, 1.060, 0.188, 0.120),
        (20,  0.960, 0.196, 0.126),
    )
    n = 28
    xyz, uvs = [], []
    for y, z, rx, ry in rows:
        r_xyz, r_uv = [], []
        for i in range(n + 1):
            t = i / float(n)
            ang = 90.0 + 180.0 * t
            u = 1382.0 - (1382.0 - 666.0) * t
            r_xyz.append(point(ang, rx, ry, z))
            r_uv.append((u, y))
        xyz.append(r_xyz)
        uvs.append(r_uv)
    grid(xyz, uvs)


def collar(grid):
    n = 36
    rows = ((1880, 1.560, 0.078, 0.072), (2000, 1.585, 0.073, 0.068))
    grid(
        [[point(360.0 * i / n, rx, ry, z) for i in range(n + 1)] for _, z, rx, ry in rows],
        [[(780.0 + 488.0 * i / n, y) for i in range(n + 1)] for y, _, _, _ in rows],
    )


def _sleeve(sign: float):
    # Right sleeve (sign=-1): shoulder x=1400 -> cuff x=2020, y=180..560
    # Left sleeve  (sign=+1): shoulder x=648  -> cuff x=28,   y=180..560
    def build(grid):
        x0, x1 = (1400.0, 2020.0) if sign < 0 else (648.0, 28.0)
        steps = [(0.0, 0.0, 0.082), (0.33, 0.08, 0.073), (0.66, 0.16, 0.064), (1.0, 0.24, 0.056)]
        a = math.radians(50.0)
        dx, dz = sign * math.cos(a), -math.sin(a)
        ux, uz = sign * math.sin(a), math.cos(a)
        n = 28
        xyz, uvs = [], []
        for frac, s, r in steps:
            cx, cz = sign * 0.185 + dx * s, 1.452 + dz * s
            u = x0 + (x1 - x0) * frac
            r_xyz, r_uv = [], []
            for i in range(n + 1):
                t = i / float(n)
                phi = (t - 0.5) * 2.0 * math.pi
                up = math.cos(phi) * r
                r_xyz.append((cx + ux * up, -sign * math.sin(phi) * r, cz + uz * up))
                r_uv.append((u, 180.0 + 380.0 * t))
            xyz.append(r_xyz)
            uvs.append(r_uv)
        grid(xyz, uvs)
    return build


def _short_leg(sign: float):
    # Right leg (sign=-1): x=1460..2010, y=1260..1840; Left leg (sign=+1): x=38..588, y=1260..1840
    def build(grid):
        x0, x1 = (1460.0, 2010.0) if sign < 0 else (588.0, 38.0)
        rows = (
            (0.0, 0.985, 0.095, 0.115, 0.132),
            (0.4, 0.840, 0.105, 0.106, 0.124),
            (0.7, 0.710, 0.115, 0.098, 0.112),
            (1.0, 0.590, 0.122, 0.092, 0.100),
        )
        n = 28
        xyz, uvs = [], []
        for frac, z, cx, rx, ry in rows:
            u = x0 + (x1 - x0) * frac
            r_xyz, r_uv = [], []
            for i in range(n + 1):
                t = i / float(n)
                ang = (t - 0.5) * 360.0
                r_xyz.append(point(ang, rx, ry, z, sign * cx))
                r_uv.append((u, 1260.0 + 580.0 * t))
            xyz.append(r_xyz)
            uvs.append(r_uv)
        grid(xyz, uvs)
    return build


def _sock(sign: float):
    def build(grid):
        x0, x1 = (1480.0, 1990.0) if sign < 0 else (50.0, 560.0)
        rows = (
            (620,  0.470, 0.062, 0.066),
            (760,  0.400, 0.065, 0.070),
            (940,  0.250, 0.052, 0.056),
            (1100, 0.130, 0.043, 0.047),
            (1180, 0.070, 0.046, 0.062),
        )
        n = 24
        xyz, uvs = [], []
        for y, z, rx, ry in rows:
            r_xyz, r_uv = [], []
            for i in range(n + 1):
                t = i / float(n)
                ang = (t - 0.25) * 360.0
                if sign < 0:
                    ang = -ang
                r_xyz.append(point(ang, rx, ry, z, sign * 0.122))
                r_uv.append((x0 + (x1 - x0) * t, y))
            xyz.append(r_xyz)
            uvs.append(r_uv)
        grid(xyz, uvs)
    return build


def body(grid):
    """Unpainted mannequin."""
    n = 20

    def tube(p0, p1, r0, r1):
        grid(
            [[(p[0] + r * math.cos(2 * math.pi * i / n), p[1] + r * math.sin(2 * math.pi * i / n), p[2])
              for i in range(n + 1)] for p, r in ((p0, r0), (p1, r1))],
            [[(0, 0)] * (n + 1)] * 2,
        )

    tube((0, 0, 1.54), (0, 0, 1.66), 0.052, 0.052)
    tube((0, 0, 1.66), (0, 0, 1.74), 0.065, 0.095)
    tube((0, 0, 1.74), (0, 0, 1.84), 0.095, 0.02)
    for s in (-1, 1):
        tube((s * 0.33, 0, 1.29), (s * 0.55, 0, 1.02), 0.04, 0.028)
        tube((s * 0.122, 0, 0.60), (s * 0.122, 0, 0.46), 0.062, 0.055)
        tube((s * 0.122, -0.03, 0.07), (s * 0.122, -0.04, 0.0), 0.06, 0.07)


PARTS = (
    ("Shirt Front", shirt_front),
    ("Shirt Back", shirt_back),
    ("Collar", collar),
    ("Sleeve Right", _sleeve(-1.0)),
    ("Sleeve Left", _sleeve(1.0)),
    ("Shorts Right", _short_leg(-1.0)),
    ("Shorts Left", _short_leg(1.0)),
    ("Sock Right", _sock(-1.0)),
    ("Sock Left", _sock(1.0)),
)


def grids(builder):
    out = []
    builder(lambda xyz, uvs: out.append((xyz, uvs)))
    return out
