"""Uninstalled PES 2021 Option File (WEPES folder: .ted team exports + .png kits & emblems).

Reads .ted files directly with no game installation and no external decryption key:
PES 2021 .ted files (14,820 bytes, version 0x00010018) carry their 32-byte XOR key inside
the 80-byte header (bytes 48..80, rotated by 16 + 5 bytes; PES 2020 uses shift 0).

Layout of a decrypted 14,820-byte PES 2021 .ted file (from file start 0):
  0..80       header (80 B)
  80..668     team (588 B): id u32 @0, name UTF-8 70 B @104, short 4 B @174, emblem PNG 32 B @423
  668..756    coach (88 B)
  756..1040   squad (284 B): team id u32 @0, 40 player ids u32 @4, 40 shirt numbers u16 @164
  1040..1668  tactics (628 B)
  1668..2328  uniforms (5 x 132 B): uniformId u32 @0 (bit 0x80 = GK), imageFileName 32 B @98
  2328..14808 players (40 x 312 B): PES 2021 edit player records (id @0, country @8, h @10, w @11,
              stats/positions/skills bitfields in bytes 12..53, names 3 x 61 B @54/@115/@176)
"""

import os
import struct

from PIL import Image

from . import fl

TED_SIZE = 14820
TED_VER_2021 = 0x00010018

# Positions in fl.POS order: (GK, CB, LB, RB, DMF, CMF, LMF, RMF, AMF, LWF, RWF, SS, CF)
_POS_BIT = (
    40 * 8 + 13, 40 * 8 + 15, 40 * 8 + 17, 40 * 8 + 19,
    40 * 8 + 21, 40 * 8 + 23, 40 * 8 + 25, 40 * 8 + 27, 40 * 8 + 29,
    44 * 8 + 20, 44 * 8 + 0, 44 * 8 + 2, 44 * 8 + 4,
)

# Abilities in fl.ABIL order (25 abilities, 7 bits each, stored directly as 40..99)
_ABIL_BIT = (
    12 * 8 + 16,  # OA  Offensive Awareness
    12 * 8 + 23,  # BC  Ball Control
    40 * 8 + 0,   # DR  Dribbling
    16 * 8 + 0,   # TP  Tight Possession
    16 * 8 + 7,   # LP  Low Pass
    16 * 8 + 14,  # LOP Lofted Pass
    16 * 8 + 21,  # FIN Finishing
    36 * 8 + 14,  # HEAD Heading
    20 * 8 + 0,   # PK  Place Kicking
    20 * 8 + 7,   # CURL Curl
    20 * 8 + 14,  # SPD Speed
    20 * 8 + 21,  # ACC Acceleration
    44 * 8 + 13,  # KP  Kicking Power
    24 * 8 + 0,   # JUMP Jump
    24 * 8 + 7,   # PC  Physical Contact
    24 * 8 + 14,  # BAL Balance
    24 * 8 + 21,  # STA Stamina
    36 * 8 + 0,   # DA  Defensive Awareness
    28 * 8 + 0,   # BW  Ball Winning
    28 * 8 + 7,   # AGG Aggression
    28 * 8 + 14,  # GKA GK Awareness
    28 * 8 + 21,  # GKC GK Catching
    36 * 8 + 7,   # GKCL GK Clearing
    44 * 8 + 6,   # GKR GK Reflexes
    32 * 8 + 0,   # GKREACH GK Reach
)

# 48 skills in fl.SKILL order: 0..40 (Scissors Feint..Fighting Spirit) then 41..47 (Trickster..Long Ranger)
_SKILL_BIT = tuple(range(48 * 8 + 6, 52 * 8 + 15)) + tuple(range(44 * 8 + 31, 48 * 8 + 6))

# Standard PES 2021 country IDs -> English names (for standalone WEPES without Country.bin)
COUNTRIES = {
    1: "AFGHANISTAN", 2: "BAHRAIN", 3: "BANGLADESH", 4: "BHUTAN", 5: "BRUNEI DARUSSALAM", 6: "CAMBODIA",
    7: "CHINA", 8: "HONG KONG", 9: "INDIA", 10: "INDONESIA", 11: "IRAN", 12: "IRAQ", 13: "JAPAN",
    14: "JORDAN", 15: "KOREA DPR", 16: "REPUBLIC OF KOREA", 17: "KUWAIT", 18: "LAOS", 19: "LEBANON",
    20: "MACAU", 21: "MALAYSIA", 22: "MALDIVES", 23: "MONGOLIA", 24: "MYANMAR", 25: "NEPAL", 26: "OMAN",
    27: "PAKISTAN", 28: "PALESTINE", 29: "PHILIPPINES", 30: "QATAR", 31: "SAUDI ARABIA", 32: "SINGAPORE",
    33: "SRI LANKA", 34: "SYRIA", 36: "THAILAND", 37: "UNITED ARAB EMIRATES", 38: "VIETNAM", 39: "YEMEN",
    40: "KYRGYZSTAN", 41: "TAJIKISTAN", 42: "TURKMENISTAN", 43: "TIMOR-LESTE", 44: "ALGERIA", 45: "ANGOLA",
    46: "BENIN", 47: "BOTSWANA", 48: "BURKINA FASO", 49: "BURUNDI", 50: "CAMEROON", 51: "CABO VERDE",
    52: "CENTRAL AFRICAN REP.", 53: "CHAD", 54: "COMOROS", 55: "CONGO DR", 56: "CÔTE D'IVOIRE",
    57: "DJIBOUTI", 58: "EGYPT", 59: "EQUATORIAL GUINEA", 60: "ERITREA", 61: "ETHIOPIA", 62: "GABON",
    63: "GAMBIA", 64: "GHANA", 65: "GUINEA", 66: "GUINEA-BISSAU", 67: "KENYA", 68: "LESOTHO", 69: "LIBERIA",
    70: "LIBYA", 71: "MADAGASCAR", 72: "MALAWI", 73: "MALI", 74: "MAURITANIA", 75: "MAURITIUS",
    76: "MOROCCO", 77: "MOZAMBIQUE", 78: "NAMIBIA", 79: "NIGER", 80: "NIGERIA", 81: "RWANDA",
    82: "SAO TOME AND PRINCIPE", 83: "SENEGAL", 84: "SEYCHELLES", 85: "SIERRA LEONE", 86: "SOMALIA",
    87: "SOUTH AFRICA", 88: "SUDAN", 89: "ESWATINI", 90: "TANZANIA", 91: "TOGO", 92: "TUNISIA", 93: "UGANDA",
    94: "ZAMBIA", 95: "ZIMBABWE", 98: "CONGO", 103: "ANGUILLA", 104: "ANTIGUA AND BARBUDA", 105: "ARUBA",
    106: "BAHAMAS", 107: "BARBADOS", 108: "BELIZE", 109: "BERMUDA", 110: "CANADA", 111: "CAYMAN ISLANDS",
    112: "COSTA RICA", 113: "CUBA", 114: "DOMINICA", 115: "DOMINICAN REPUBLIC", 116: "EL SALVADOR",
    117: "GRENADA", 119: "GUATEMALA", 120: "HAITI", 121: "HONDURAS", 122: "JAMAICA", 124: "MEXICO",
    125: "MONTSERRAT", 127: "NICARAGUA", 128: "PANAMA", 129: "PUERTO RICO", 130: "SAINT KITTS AND NEVIS",
    131: "SAINT LUCIA", 132: "ST VINCENT & GRENADINES", 133: "TRINIDAD AND TOBAGO",
    134: "TURKS AND CAICOS IS.", 135: "USA", 136: "BRITISH VIRGIN ISLANDS", 137: "US VIRGIN ISLANDS",
    139: "SURINAME", 140: "CURAÇAO", 144: "ARGENTINA", 145: "BOLIVIA", 146: "BRAZIL", 147: "CHILE",
    148: "COLOMBIA", 149: "ECUADOR", 150: "PARAGUAY", 151: "PERU", 152: "URUGUAY", 153: "VENEZUELA",
    159: "GUYANA", 161: "AMERICAN SAMOA", 162: "AUSTRALIA", 163: "COOK ISLANDS", 164: "FIJI",
    165: "NEW CALEDONIA", 166: "NEW ZEALAND", 167: "PAPUA NEW GUINEA", 168: "SAMOA", 169: "SOLOMON ISLANDS",
    170: "TAHITI", 171: "TONGA", 172: "VANUATU", 176: "GUAM", 184: "PALAU", 189: "ISRAEL", 190: "TURKEY",
    191: "ALBANIA", 192: "ANDORRA", 193: "ARMENIA", 194: "AUSTRIA", 195: "AZERBAIJAN", 196: "BELARUS",
    197: "BELGIUM", 198: "BOSNIA AND HERZEGOVINA", 199: "BULGARIA", 200: "CROATIA", 201: "CYPRUS",
    202: "CZECH REPUBLIC", 203: "DENMARK", 204: "ENGLAND", 205: "ESTONIA", 206: "FAROE ISLANDS",
    207: "FINLAND", 208: "FRANCE", 209: "GEORGIA", 210: "GERMANY", 211: "GREECE", 212: "HUNGARY",
    213: "ICELAND", 214: "IRELAND", 215: "ITALY", 216: "KAZAKHSTAN", 217: "LATVIA", 218: "LIECHTENSTEIN",
    219: "LITHUANIA", 220: "LUXEMBOURG", 221: "NORTH MACEDONIA", 222: "MALTA", 223: "MOLDOVA",
    224: "NETHERLANDS", 225: "NORTHERN IRELAND", 226: "NORWAY", 227: "POLAND", 228: "PORTUGAL",
    229: "ROMANIA", 230: "RUSSIA", 231: "SAN MARINO", 232: "SCOTLAND", 234: "SLOVAKIA", 235: "SLOVENIA",
    236: "SPAIN", 237: "SWEDEN", 238: "SWITZERLAND", 239: "UKRAINE", 240: "UZBEKISTAN", 241: "WALES",
    245: "GIBRALTAR", 250: "MONACO", 260: "Others", 298: "CHINESE TAIPEI", 303: "SERBIA", 304: "MONTENEGRO",
    311: "KOSOVO", 312: "SOUTH SUDAN",
}

_PLAYER_KINDS = (("1st", "Home"), ("2nd", "Away"), ("3rd", "Third"), ("4th", "Fourth"), ("5th", "Fifth"))
_GK_KINDS = (("GK1st", "Goalkeeper"), ("GK2nd", "Goalkeeper 2"), ("GK3rd", "Goalkeeper 3"))


def decrypt_ted(raw):
    """Decrypts a PES 2021/2020 .ted file using the 32-byte key in its 80-byte header."""
    if len(raw) < 80:
        raise ValueError("not a .ted file (too short)")
    if raw[48:80] == bytes(32):
        return raw
    ver = struct.unpack_from("<I", raw, 0)[0]
    shift = 5 if ver == TED_VER_2021 else 0
    key = raw[64 + shift:80] + raw[48:64 + shift]
    body = bytes(raw[80 + i] ^ key[i & 31] for i in range(len(raw) - 80))
    return raw[:48] + bytes(32) + body


def _parse_player(rec):
    pid = struct.unpack_from("<I", rec, 0)[0]
    if not pid:
        return None
    v = int.from_bytes(rec[:54], "little")
    p = fl.FLPlayer()
    p.id = pid
    pname = fl.cstr(rec, 54, 61)
    club_shirt = fl.cstr(rec, 115, 61)
    nt_shirt = fl.cstr(rec, 176, 61)
    p.names = [pname, club_shirt, nt_shirt, pname]
    p.nation = struct.unpack_from("<H", rec, 8)[0]
    p.height = rec[10]
    p.weight = rec[11]
    p.age = fl.bits(v, 32 * 8 + 7, 6)
    p.reg_pos = fl.bits(v, 32 * 8 + 13, 4)
    p.foot = fl.bits(v, 44 * 8 + 29, 1)
    p.weak_use = fl.bits(v, 12 * 8 + 30, 2)
    p.weak_acc = fl.bits(v, 36 * 8 + 30, 2)
    p.form = fl.bits(v, 28 * 8 + 28, 3)
    p.injury = fl.bits(v, 40 * 8 + 7, 2)
    p.style = fl.bits(v, 32 * 8 + 18, 5)
    p.pos_rating = [fl.bits(v, b, 2) for b in _POS_BIT]
    p.abil = [fl.bits(v, b, 7) for b in _ABIL_BIT]
    p.skill = [fl.bits(v, b, 1) == 1 for b in _SKILL_BIT]
    p._ovr = None
    return p


def has_teds(folder):
    """True when folder (or any subfolder) contains at least one .ted file."""
    if not folder or not os.path.isdir(folder):
        return False
    for _, _, files in os.walk(folder):
        if any(fn.lower().endswith(".ted") for fn in files):
            return True
    return False


def default_folder():
    """Common locations for an uninstalled WEPES option file folder, or None."""
    home = os.path.expanduser("~")
    candidates = (
        os.path.join(home, "Downloads", "WEPES"),
        os.path.join(home, "Documents", "KONAMI", "eFootball PES 2021 SEASON UPDATE", "WEPES"),
    )
    for c in candidates:
        if has_teds(c):
            return c
    return None


def _infer_league(root, asset_path, ted_path):
    """Infers a league name from the asset's folder structure relative to the WEPES root."""
    skip = {"teds", "ted", "wepes", "kits", "emblems", "images", "png"}
    for path in (asset_path, ted_path):
        if not path:
            continue
        rel = os.path.relpath(os.path.dirname(path), root)
        if rel in (".", ""):
            continue
        parts = [p for p in rel.split(os.sep) if p and p != "."]
        # Skip single wrapper folder like "Option general 26-27" when there are deeper folders
        if len(parts) >= 2 and parts[0].lower().startswith(("option", "of ", "wepes")):
            parts = parts[1:]
        if parts and parts[0].lower() not in skip:
            return parts[0]
    return "Other teams"


class WepesDatabase:
    """Reads all .ted files and matches .png kits & emblems inside a WEPES folder."""

    def __init__(self, folder):
        if not os.path.isdir(folder):
            raise OSError("Folder not found: %s" % folder)
        self.folder = os.path.abspath(folder)
        self.players = {}
        self.teams = {}
        self.countries = {cid: ["", "", name] for cid, name in COUNTRIES.items()}
        self.leagues = []
        self.team_kits = {}     # team_id -> list of (kind, label, ted_path, png_path)
        self.team_emblems = {}  # team_id -> png_path
        self.ted_count = 0
        self.errors = []

        # 1. Index all PNGs by lowercase filename
        pngs = {}
        ted_paths = []
        for dirpath, _, files in os.walk(self.folder):
            for fn in files:
                low = fn.lower()
                full = os.path.join(dirpath, fn)
                if low.endswith(".png"):
                    pngs.setdefault(low, full)
                elif low.endswith(".ted"):
                    ted_paths.append(full)
        ted_paths.sort()
        if not ted_paths:
            raise OSError("No .ted files found in %s" % folder)

        # 2. Parse every .ted
        league_names = set()
        for tp in ted_paths:
            try:
                with open(tp, "rb") as fh:
                    d = decrypt_ted(fh.read())
                if len(d) < TED_SIZE:
                    continue
                tid = struct.unpack_from("<I", d, 80)[0]
                tname = fl.cstr(d, 80 + 104, 70)
                if not tid or not tname:
                    continue
                emb_fn = fl.cstr(d, 80 + 423, 32)
                emb_path = pngs.get(emb_fn.lower()) if emb_fn else None
                if emb_path:
                    self.team_emblems[tid] = emb_path

                # Uniforms (5 x 132 B starting at 1668)
                t_kits = []
                p_idx = g_idx = 0
                first_kit_path = None
                for k in range(5):
                    u_off = 1668 + k * 132
                    uid = struct.unpack_from("<I", d, u_off)[0]
                    kfn = fl.cstr(d, u_off + 98, 32)
                    if not kfn:
                        continue
                    kpath = pngs.get(kfn.lower())
                    if not kpath:
                        continue
                    if first_kit_path is None:
                        first_kit_path = kpath
                    is_gk = bool(uid & 0x80) or "gk" in os.path.splitext(kfn)[0].lower().split()
                    if is_gk:
                        kind, label = _GK_KINDS[min(g_idx, len(_GK_KINDS) - 1)]
                        g_idx += 1
                    else:
                        kind, label = _PLAYER_KINDS[min(p_idx, len(_PLAYER_KINDS) - 1)]
                        p_idx += 1
                    t_kits.append((kind, label, tp, kpath))
                if t_kits:
                    self.team_kits[tid] = t_kits

                # Players (40 x 312 B starting at 2328)
                local_players = {}
                for i in range(40):
                    p = _parse_player(d[2328 + i * 312:2328 + (i + 1) * 312])
                    if p is not None:
                        local_players[p.id] = p
                        self.players[p.id] = p

                # Squad (284 B starting at 756)
                sq_ids = struct.unpack_from("<40I", d, 756 + 4)
                sq_nums = struct.unpack_from("<40H", d, 756 + 164)
                team = fl.FLTeam(tid, tname)
                team.league = _infer_league(self.folder, emb_path or first_kit_path, tp)
                if team.league != "Other teams":
                    league_names.add(team.league)
                for slot, (pid, num) in enumerate(zip(sq_ids, sq_nums)):
                    if pid and pid in local_players:
                        team.squad.append((slot, (num - 1) & 1023, pid))
                self.teams[tid] = team
                self.ted_count += 1
            except (OSError, ValueError, struct.error) as e:
                self.errors.append("%s: %s" % (os.path.basename(tp), e))

        self.leagues = sorted(league_names) + (["Other teams"] if any(
            t.league == "Other teams" for t in self.teams.values()) else [])

    def country(self, cid):
        n = self.countries.get(cid)
        return n[2] if n and len(n) > 2 else ""

    def describe(self):
        return "WEPES (%d .ted files)" % self.ted_count

    def teams_of(self, league=None):
        l = [t for t in self.teams.values() if league is None or t.league == league]
        return sorted(l, key=lambda t: t.name.lower())


class WepesFiles:
    """Adapter exposing a WepesDatabase's .png kits and emblems to kits.py."""

    def __init__(self, db):
        self.db = db
        self.game = db.folder
        self.cpks = []
        self.errors = db.errors

    def wepes_kits(self, team_id):
        return self.db.team_kits.get(team_id, [])

    def wepes_texture(self, path):
        if not path or not os.path.isfile(path):
            return None
        return Image.open(path).convert("RGBA")

    def wepes_emblem(self, team_id):
        p = self.db.team_emblems.get(team_id)
        if not p or not os.path.isfile(p):
            return None
        with open(p, "rb") as fh:
            return fh.read()
