"""FL 2027 Daily Updater engine: maps LiveSquad (FotMob/Transfermarkt/AI) natively to FL 2027 pesdb & EDIT00000000."""

from dataclasses import dataclass, field, replace
import json
import os
import re
import struct
import unicodedata
import zlib

from ..core.pesdb import ABIL_BITS, POS_BITS, POS_NAMES, AssignmentRecord, FormationSlot, PlayerRecord
from ..core.session import FLSession
from .daily_sources import LivePlayer, LiveSquad

_POS_CODE_TO_IDX = {
    "GK": 0, "CB": 1, "LB": 2, "RB": 3, "CDM": 4, "DMF": 4,
    "CM": 5, "CMF": 5, "LM": 6, "LMF": 6, "RM": 7, "RMF": 7,
    "CAM": 8, "AMF": 8, "LW": 9, "LWF": 9, "RW": 10, "RWF": 10,
    "SS": 11, "ST": 12, "CF": 12,
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _surname(s: str) -> str:
    parts = _norm(s).split()
    return parts[-1] if parts else ""


# ------------------------------------------------------------------ Rating model (calibrated 2026-12-14)
# 1) FIFA-scale overall from the Transfermarkt market value at prime age (log scale), corrected by age
#    and, when FotMob gives it, by the season rating. Checked on 33 EA FC 26 references sent by Javier
#    (Mbappe, Haaland, Kane, Pedri, Rodri, Van Dijk, Courtois...): mean error ~1.5.
# 2) FIFA scale -> FL 2027 scale. FL squeezes the range: its club players average 74.9 (FIFA ~66) and
#    the same references average 84.2 outfield (FIFA 88.8) and 90.8 keepers (FIFA 87.3).
_VALUE_TO_FIFA = (  # (market value in M EUR, FIFA overall of a 24-28 year old)
    (0.025, 52), (0.05, 55), (0.1, 58), (0.25, 62), (0.5, 65), (1, 68), (2, 71), (5, 75),
    (10, 78), (20, 81), (40, 84), (70, 87), (120, 89), (200, 91),
)


def fifa_from_value(value_eur: float, age: int = 0, is_gk: bool = False) -> float:
    """FIFA-scale overall a market value stands for (older players are worth less for the same level)."""
    import math
    v = max(value_eur / 1_000_000.0, _VALUE_TO_FIFA[0][0])
    lv = math.log10(v)
    ovr = _VALUE_TO_FIFA[-1][1] + (lv - math.log10(_VALUE_TO_FIFA[-1][0])) * 4
    for (v0, o0), (v1, o1) in zip(_VALUE_TO_FIFA, _VALUE_TO_FIFA[1:]):
        if v <= v1:
            l0, l1 = math.log10(v0), math.log10(v1)
            ovr = o0 + (o1 - o0) * (lv - l0) / (l1 - l0)
            break
    if age > 28:
        ovr += min(6.0, 1.2 * (age - 28))  # e.g. Kane 32 at 65M = 90, Van Dijk 34 at 20M = 88
    if is_gk:
        ovr += 2.5  # keepers are cheaper than outfielders of the same level (Courtois 20M = 90)
    return ovr


def fifa_to_fl(fifa: float, is_gk: bool = False) -> float:
    """FIFA overall -> FL 2027 overall (as the editor computes it)."""
    if is_gk:
        return 78.0 + 0.6 * (fifa - 66.0)
    return 74.9 + 0.40 * (fifa - 66.0)


def estimate_ovr(lp: LivePlayer, team_avg_ovr: int = 72) -> int:
    """Estimate a realistic FL 2027 OVR from the Transfermarkt value, age and FotMob rating."""
    is_gk = lp.position.upper() == "GK"
    if lp.transfer_value and lp.transfer_value > 0:
        fifa = fifa_from_value(lp.transfer_value, lp.age, is_gk)
        if lp.rating and lp.rating > 4.5:
            # FotMob season rating: ~7.0 is a regular starter; each point is worth ~3 FIFA points
            fifa += max(-4.0, min(4.0, (lp.rating - 7.0) * 3.0))
        base = int(round(fifa_to_fl(fifa, is_gk)))
    elif lp.rating and lp.rating > 4.5:
        base = int(round(team_avg_ovr + max(-4.0, min(4.0, (lp.rating - 7.0) * 2.5))))
    else:
        base = team_avg_ovr
        # Spread players around the team average when the source gives no rating/value
        # (lower leagues): playing time, output and age, plus a tiny stable per-name offset.
        base += min(4, lp.starts + lp.appearances // 5)
        base += min(3, (lp.goals + lp.assists) // 3)
        if lp.age:
            base += 1 if 22 <= lp.age <= 31 else (-3 if lp.age < 19 else (-1 if lp.age < 22 else -1))
        base += (zlib.crc32(_norm(lp.name).encode()) % 5) - 2
    return max(55, min(95, base))


# ------------------------------------------------------------------ Ability profiles
# A new player copies the ability profile of a real FL player with the same registered position,
# a similar level and height (and age, when known), moved up or down to the wanted overall. So a
# 1.70 m winger gets a winger's speed and dribbling and a 1.90 m centre-back gets heading and jump,
# in the proportions FL itself uses, instead of the same flat numbers for everybody.
_DONORS: dict = {}


def _donor_index(db):
    key = id(db)
    idx = _DONORS.get(key)
    if idx is not None and idx[0] == len(db.players):
        return idx[1]
    by_pos: dict[int, list] = {}
    seen: set[int] = set()
    for tid, sq in db.team_squads.items():
        if tid < 100:
            continue
        for a in sq:
            pid = a.player_id
            if pid in seen or pid not in db.players:
                continue
            seen.add(pid)
            p = db.players[pid]
            by_pos.setdefault(p.reg_pos, []).append((p.overall(), p.height, p.age, pid))
    _DONORS.clear()
    _DONORS[key] = (len(db.players), by_pos)
    return by_pos


def _shift_to_ovr(rec, abil: list[int], ovr: int) -> list[int]:
    """Move all abilities by the same amount until rec.overall() == ovr (rec is used as a scratch record)."""
    saved = rec.abil
    best = abil
    best_err = 99
    for _ in range(6):
        rec.abil = best
        err = ovr - rec.overall()
        if abs(err) < best_err:
            best_err = abs(err)
            out = best
        if err == 0:
            break
        best = [max(40, min(99, v + err)) for v in best]
    rec.abil = saved
    return out


def synth_abilities(db, pos_idx: int, ovr: int, height: int = 0, age: int = 0, name: str = "") -> list[int]:
    """25 abilities for a new player: a real FL profile of the same position, level and build."""
    try:
        cands = _donor_index(db).get(pos_idx, [])
    except Exception:
        cands = []
    if not cands:
        return synth_fl27_abilities(pos_idx, ovr)

    def score(c):
        c_ovr, c_h, c_age, _pid = c
        sc = abs(c_ovr - ovr) * 2.0
        if height:
            sc += abs(c_h - height) / 3.0
        if age:
            sc += abs(c_age - age) / 4.0
        return sc

    pool = sorted(cands, key=score)[:12]
    pick = pool[zlib.crc32(_norm(name).encode()) % len(pool)] if name else pool[0]
    donor = db.players[pick[3]]
    abil = list(donor.abil)
    if pos_idx != 0:
        for i in range(20, 25):  # outfield players keep the minimum goalkeeping
            abil[i] = 40
    return _shift_to_ovr(donor, abil, ovr)


def synth_fl27_abilities(pos_idx: int, ovr: int) -> list[int]:
    """Generate a balanced 25-ability vector matching PES 2021 / FL 2027's ABIL_BITS order."""
    # Order: OffAw, BallCtrl, Drib, TightPos, LowPass, LoftPass, Fin, Head, PlaceKick, Curl,
    #        Speed, Accel, KickPow, Jump, PhysCont, Bal, Stam, DefAw, BallWin, Aggr,
    #        GKAw, GKCatch, GKClear, GKRef, GKReach
    a = [max(45, min(95, ovr - 6))] * len(ABIL_BITS)
    if pos_idx == 0:  # GK
        for i in range(20):
            a[i] = max(40, min(72, ovr - 22))
        for i in range(20, 25):
            a[i] = max(55, min(96, ovr + 1))
        a[12] = max(55, min(85, ovr - 4))  # Kicking power
        a[13] = max(55, min(88, ovr - 2))  # Jump
    elif pos_idx in (1, 2, 3):  # CB / LB / RB
        for i in (17, 18, 19, 14, 13, 7):
            a[i] = max(55, min(96, ovr + 1))
        if pos_idx in (2, 3):
            for i in (10, 11, 16, 5):
                a[i] = max(55, min(95, ovr + 1))
        for i in range(20, 25):
            a[i] = 40
    elif pos_idx in (4, 5, 6, 7, 8):  # Midfield
        for i in (1, 2, 3, 4, 5, 16, 15):
            a[i] = max(55, min(96, ovr + 1))
        if pos_idx == 4:
            for i in (17, 18, 19):
                a[i] = max(55, min(94, ovr))
        for i in range(20, 25):
            a[i] = 40
    else:  # Wings / SS / CF
        for i in (0, 1, 2, 3, 6, 10, 11, 12):
            a[i] = max(55, min(96, ovr + 2))
        for i in (17, 18):
            a[i] = max(42, min(68, ovr - 20))
        for i in range(20, 25):
            a[i] = 40
    return a


MAX_SQUAD = 40  # PlayerAssignment / Game Plan squad record holds 40 player ids
MIN_SQUAD = 14  # never replace a squad with fewer players than this

# Country names as the sources write them -> the name the game's national team uses
_NAT_ALIASES = {
    "usa": "united states", "united states of america": "united states", "korea republic": "south korea",
    "republic of korea": "south korea", "korea south": "south korea", "cote d ivoire": "ivory coast",
    "turkiye": "turkey", "czechia": "czech republic", "bosnia herzegovina": "bosnia and herzegovina",
    "dr congo": "congo dr", "democratic republic of the congo": "congo dr", "ir iran": "iran",
    "china pr": "china", "north macedonia": "macedonia", "cape verde islands": "cape verde",
    "the gambia": "gambia", "curacao": "curacao", "holland": "netherlands",
}


def _nat_key(name: str) -> str:
    n = _norm(name)
    return _NAT_ALIASES.get(n, n)


def nation_index(session) -> dict[str, int]:
    """Country name -> the game's nation id, learned from the game's own national teams.

    A national team's squad shares one nation id, so for every team whose players (15+) almost all have the same
    nation, that id is filed under the team's name ("Argentina" -> id). Cached on the session.
    """
    cached = getattr(session, "_daily_nations", None)
    if cached is not None:
        return cached
    db = session.db
    out: dict[str, int] = {}
    for tid, squad in db.team_squads.items():
        team = db.teams.get(tid)
        if team is None or len(squad) < 15:
            continue
        counts: dict[int, int] = {}
        for a in squad:
            p = db.players.get(a.player_id)
            if p is not None:
                counts[p.nation] = counts.get(p.nation, 0) + 1
        if not counts:
            continue
        nid, n = max(counts.items(), key=lambda kv: kv[1])
        if n >= 0.9 * len(squad):
            key = _nat_key(team.name)
            # national teams (low ids) win over a club that happens to be all one country
            if key not in out or tid < 100:
                out[key] = nid
    session._daily_nations = out
    return out


# Bench the game uses for Daily Updater squads: 1 GK + 4 DEF + 3 MID + 3 FWD (11 subs).
BENCH_SHAPE = (("GK", 1), ("DEF", 4), ("MID", 3), ("FWD", 3))


def _line(pos_idx: int) -> str:
    if pos_idx == 0:
        return "GK"
    if pos_idx in (1, 2, 3):
        return "DEF"
    if pos_idx in (4, 5, 6, 7, 8):
        return "MID"
    return "FWD"


def _live_pos(lp: LivePlayer) -> int:
    return _POS_CODE_TO_IDX.get((lp.position or "").upper(), 5)


def _slot_cost(role: int, pos_idx: int) -> int:
    """How badly a player of `pos_idx` fits a formation slot with `role` (0 = perfect)."""
    if (role == 0) != (pos_idx == 0):
        return 100
    if role == pos_idx:
        return 0
    lr, lp_ = _line(role), _line(pos_idx)
    if lr != lp_:
        return 6
    pair = {role, pos_idx}
    if pair == {2, 3} or pair == {6, 7} or pair == {9, 10}:
        return 3  # left <-> right
    return 1 if lr == "DEF" or pair <= {4, 5, 8} else 2


def arrange_xi(starters: list[LivePlayer], slot_roles: list[int]) -> list[LivePlayer]:
    """Order the 11 starters so index i plays formation slot i (the game fields `order` 0..10 by slot)."""
    if len(starters) != 11 or len(slot_roles) != 11:
        return sorted(starters, key=lambda lp: (_live_pos(lp), lp.name.lower()))
    pairs = sorted(
        (_slot_cost(slot_roles[i], _live_pos(lp)), j, i)
        for i in range(11) for j, lp in enumerate(starters)
    )
    by_slot: dict[int, LivePlayer] = {}
    used: set[int] = set()
    for _, j, i in pairs:
        if i in by_slot or j in used:
            continue
        by_slot[i] = starters[j]
        used.add(j)
    return [by_slot[i] for i in range(11)]


def auto_xi(pool: list[LivePlayer], slot_roles: list[int], need: int, has_gk: bool = False) -> list[LivePlayer]:
    """Pick `need` players for the open XI places: exactly one GK overall, outfield by formation fit then form."""
    ranked = sorted(pool, key=_sub_rank)
    picked: list[LivePlayer] = []
    if not has_gk and need:
        gk = next((lp for lp in ranked if _live_pos(lp) == 0), None)
        if gk is not None:
            picked.append(gk)
    outfield = [lp for lp in ranked if _live_pos(lp) != 0 and lp not in picked]
    roles = [r for r in slot_roles if r != 0] or [1, 1, 2, 3, 5, 5, 4, 9, 10, 12]
    for role in roles:
        if len(picked) >= need:
            break
        cand = [lp for lp in outfield if lp not in picked]
        if not cand:
            break
        best = min(cand, key=lambda lp: (_slot_cost(role, _live_pos(lp)), outfield.index(lp)))
        picked.append(best)
    for lp in outfield:
        if len(picked) >= need:
            break
        if lp not in picked:
            picked.append(lp)
    return picked


# (depth 3..46 from own goal, width 0..100 from the left) per role, as the game's TacticsFormation stores them
_ROLE_PLACE = {
    0: (5, None), 1: (12, None), 2: (14, 12), 3: (14, 88), 4: (20, None), 5: (26, None), 6: (30, 12), 7: (30, 88),
    8: (34, None), 9: (38, 15), 10: (38, 85), 11: (40, None), 12: (44, None),
}
_SPREAD = {1: [50], 2: [36, 64], 3: [28, 50, 72], 4: [20, 40, 60, 80], 5: [14, 32, 50, 68, 86]}


def formation_from_xi(starters: list[LivePlayer]):
    """Formation slots from the positions the 11 actually played -> (xi in slot order, [FormationSlot])."""
    by_role: dict[int, list[LivePlayer]] = {}
    for lp in starters:
        by_role.setdefault(_live_pos(lp), []).append(lp)
    placed = []
    for role, lps in by_role.items():
        depth, width = _ROLE_PLACE.get(role, (26, None))
        widths = [width] * len(lps) if width is not None else _SPREAD.get(len(lps), [50] * len(lps))
        if width is not None and len(lps) > 1:  # two LBs etc.: nudge so they do not overlap
            widths = [max(5, min(95, width + (k - (len(lps) - 1) / 2) * 10)) for k in range(len(lps))]
        for lp, w in zip(lps, widths):
            placed.append((depth, int(w), role, lp))
    placed.sort(key=lambda t: (t[0], t[1]))
    xi = [t[3] for t in placed]
    slots = [FormationSlot(i, t[2], t[0], t[1]) for i, t in enumerate(placed)]
    return xi, slots


def _sub_rank(lp: LivePlayer):
    return (-(lp.starts + lp.bench_apps), -lp.rating, -lp.transfer_value, -lp.minutes, lp.name.lower())


def pick_bench(others: list[LivePlayer]) -> tuple[list[LivePlayer], list[LivePlayer]]:
    """Choose the 11 substitutes (1 GK, 4 DEF, 3 MID, 3 FWD, ordered by position) and return (bench, reserves).

    Within each line players are ranked by recent matchday involvement (starts + bench appearances),
    then rating and market value. If a line is short, the gap is filled by the best remaining outfielders.
    """
    pool = sorted(others, key=_sub_rank)
    bench: list[LivePlayer] = []
    for line, n in BENCH_SHAPE:
        bench += [lp for lp in pool if _line(_live_pos(lp)) == line and lp not in bench][:n]
    total = sum(n for _, n in BENCH_SHAPE)
    if len(bench) < total:
        fill = [lp for lp in pool if lp not in bench and _line(_live_pos(lp)) != "GK"]
        bench += fill[: total - len(bench)]
    line_order = {"GK": 0, "DEF": 1, "MID": 2, "FWD": 3}
    bench.sort(key=lambda lp: (line_order[_line(_live_pos(lp))], _sub_rank(lp)))
    reserves = sorted(
        (lp for lp in pool if lp not in bench),
        key=lambda lp: (line_order[_line(_live_pos(lp))], _sub_rank(lp)),
    )
    return bench, reserves


@dataclass
class DailyRow:
    slot: int
    is_starter: bool
    live: LivePlayer
    pos_idx: int
    shirt_num: int
    est_ovr: int
    target_pid: int | None
    status: str  # "matched" | "reuse" | "new"
    target_label: str


@dataclass
class DailyPlan:
    team_id: int
    team_name: str
    source_name: str
    formation: str
    rows: list[DailyRow] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    formation_slots: list | None = None  # written to the team's tactics when the XI came from a real lineup
    level_shift: int = 0  # added to every ability so the club's level fits its division
    level_note: str = ""


# ------------------------------------------------------------------ Division level
# The stars the game shows for a club follow its squad: the average overall of its 11 best players.
# FL rates many lower-division players like top-flight ones, so a matched squad can come out far
# too strong (Atletico Colina, Chilean third tier: 74.4, above almost all of Primera B).
# Measured on FL 2027 (2026-12-14): Primera 76.0-78.1 (avg 77.1), Primera B 71.4-74.6 (avg 73.1).
DIVISION_GAP = 4  # OVR points between two consecutive divisions


def _level_refs_path() -> str:
    from .daily_sources import _data_dir
    return os.path.join(_data_dir(), "division_levels.json")


def load_level_refs() -> dict:
    """{team_id: {"ref": comp_id, "below": n}} chosen in 'Level as' for clubs with no league."""
    try:
        with open(_level_refs_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_level_ref(team_id: int, ref: int, below: int) -> None:
    refs = load_level_refs()
    refs[str(team_id)] = {"ref": int(ref), "below": int(below)}
    try:
        with open(_level_refs_path(), "w", encoding="utf-8") as f:
            json.dump(refs, f, indent=2)
    except OSError:
        pass


def team_level(db, team_id: int) -> float:
    """Average overall of the club's 11 best players."""
    ovrs = sorted((db.players[a.player_id].overall() for a in db.team_squads.get(team_id, [])
                   if a.player_id in db.players), reverse=True)[:11]
    return sum(ovrs) / len(ovrs) if ovrs else 0.0


def division_range(db, team_id: int, ref_comp: int | None = None, below: int = 0):
    """`(low, high, label)` a club's level should stay in, from the other clubs of a league.

    `ref_comp` None = the club's own league. `below` = divisions under that league (DIVISION_GAP each).
    Returns None when there is no league with other clubs to compare with.
    """
    cid = ref_comp if ref_comp is not None else db.team_comp.get(team_id)
    comp = db.competitions.get(cid) if cid is not None else None
    if comp is None or not comp.is_league:
        return None
    levels = [team_level(db, t) for t in db.comp_teams.get(cid, []) if t != team_id and t in db.teams]
    levels = [lv for lv in levels if lv > 0]
    if len(levels) < 3:
        return None
    gap = DIVISION_GAP * max(0, below)
    name = comp.display_name("en") or comp.code
    label = name + (f", {below} division(s) below" if below else "")
    # A club placed under a league (no real league of its own) is capped at that division's average,
    # not at its strongest club: nothing in the game tells how good it is inside its division.
    if below:
        high = sum(levels) / len(levels)
        return min(levels) - gap, high - gap, label
    # Own league: only a club that is a whole division off is moved (PSG is 3.5 above the rest of
    # Ligue 1 and Bayern 3.2 above the Bundesliga in FL: they must stay as they are).
    return min(levels) - DIVISION_GAP, max(levels) + DIVISION_GAP, label


def _plan_level(rows) -> float:
    ovrs = sorted((r.est_ovr for r in rows), reverse=True)[:11]
    return sum(ovrs) / len(ovrs) if ovrs else 0.0


def fit_plan_to_division(db, plan: "DailyPlan", ref_comp: int | None = None, below: int = 0) -> None:
    """Shift the plan's ratings so the club's level (best-11 average) lands inside its division's range."""
    rng = division_range(db, plan.team_id, ref_comp, below)
    if rng is None:
        plan.level_note = "Ratings kept as they are: the club has no league to compare with (pick one in 'Level as')."
        return
    low, high, label = rng
    level = _plan_level(plan.rows)
    target = min(max(level, low), high)
    shift = int(round(target - level))
    if shift == 0:
        plan.level_note = f"Level {level:.1f} fits {label} ({low:.1f}-{high:.1f})."
        return
    for r in plan.rows:
        r.est_ovr = max(40, min(99, r.est_ovr + shift))
    plan.level_shift = shift
    plan.level_note = (f"Level {level:.1f} -> {_plan_level(plan.rows):.1f} to fit {label} "
                       f"({low:.1f}-{high:.1f}): every player {shift:+d} OVR.")


def _fuzzy_member(sn: str, members: list, seen: set[str]):
    """Find the squad member a lineup name refers to: same surname, or one name's words contained in the other's
    (e.g. lineup "Montreal" vs squad "Joaquin Montreal Soto"), best overlap first."""
    toks = set(sn.split())
    if not toks:
        return None
    best, best_sc = None, 0.0
    for x in members:
        nx = _norm(x.name)
        if nx in seen:
            continue
        xt = set(nx.split())
        inter = len(toks & xt)
        if not inter:
            continue
        sc = inter / len(toks | xt)
        if toks <= xt or xt <= toks:
            sc += 1.0
        if _surname(x.name) == sn.split()[-1]:
            sc += 0.5
        if sc > best_sc:
            best, best_sc = x, sc
    return best


def build_daily_plan(
    session: FLSession,
    team_id: int,
    live_squad: LiveSquad,
    claimed_pids: set[int] | None = None,
    level_ref: int | None = None,
    level_below: int = 0,
    fit_level: bool = True,
) -> DailyPlan:
    db = session.db
    team = db.teams[team_id]
    current_sq = db.team_squads.get(team_id, [])
    current_pids = {a.player_id for a in current_sq}
    ovrs = [db.players[a.player_id].overall() for a in current_sq if a.player_id in db.players]
    avg_ovr = int(sum(ovrs) / len(ovrs)) if ovrs else 72

    # Index players in DB
    by_full: dict[str, list[int]] = {}
    by_sur: dict[str, list[int]] = {}
    assigned: set[int] = set()
    for sq in db.team_squads.values():
        for a in sq:
            assigned.add(a.player_id)
    for pid, p in db.players.items():
        by_full.setdefault(_norm(p.name), []).append(pid)
        by_sur.setdefault(_surname(p.name), []).append(pid)
    free_agents = sorted(
        [pid for pid in db.players if pid not in assigned and pid > 100],
        key=lambda pid: db.players[pid].overall(),
    )

    # Order players: starters first (matching live_squad.starting_xi), then remaining squad
    members = list(getattr(live_squad, "members", None) or getattr(live_squad, "players", None) or [])
    raw_xi = list(getattr(live_squad, "starting_xi", None) or getattr(live_squad, "starters", None) or [])
    starters_norm = [
        _norm(s[0] if isinstance(s, (tuple, list)) and s else str(s))
        for s in raw_xi
    ]
    # Position the player actually played in that lineup (formation slot), when the source gives one
    xi_pos = {
        _norm(s[0]): str(s[1]).upper()
        for s in raw_xi
        if isinstance(s, (tuple, list)) and len(s) > 1 and str(s[1]).upper() in _POS_CODE_TO_IDX
    }
    by_live_norm = {_norm(lp.name): lp for lp in members}
    ordered_live: list[tuple[LivePlayer, bool]] = []
    seen_live: set[str] = set()
    unmatched_xi: list[str] = []
    placed_from_lineup = 0
    for sn in starters_norm[:11]:
        lp = by_live_norm.get(sn)
        if lp is None or _norm(lp.name) in seen_live:
            lp = _fuzzy_member(sn, members, seen_live)
        if lp is None and sn:
            unmatched_xi.append(sn)
        if lp is not None and _norm(lp.name) not in seen_live:
            if sn in xi_pos:
                lp = replace(lp, position=xi_pos[sn])
                placed_from_lineup += 1
            ordered_live.append((lp, True))
            seen_live.add(_norm(lp.name))
    rest = [lp for lp in members if _norm(lp.name) not in seen_live]
    if len(ordered_live) < 11:
        # No (complete) lineup from the source: build a balanced XI for the team's formation
        # (1 GK + best-fitting outfielders by recent starts, rating and value), never 3 keepers + defenders.
        try:
            roles = [sl.role for sl in session.team_formation(team_id, 0)[:11]]
        except Exception:
            roles = []
        for lp in auto_xi(rest, roles, 11 - len(ordered_live), has_gk=any(p[0].position.upper() == "GK" for p in ordered_live)):
            ordered_live.append((lp, True))
            rest.remove(lp)
    rest.sort(key=lambda x: (-x.starts, -x.bench_apps, -x.rating, _POS_CODE_TO_IDX.get(x.position.upper(), 5)))
    for lp in rest:
        ordered_live.append((lp, False))

    # Game order: XI in formation-slot order, then a balanced bench, then the rest of the squad.
    starters_list = [item for item in ordered_live if item[1]]
    others = [item[0] for item in ordered_live if not item[1]]
    formation_slots = None
    if placed_from_lineup >= 10 and len(starters_list) == 11:
        # Real lineup with positions: the team's formation becomes the one actually played
        xi_sorted, formation_slots = formation_from_xi([lp for lp, _ in starters_list])
    else:
        try:
            slot_roles = [sl.role for sl in session.team_formation(team_id, 0)[:11]]
        except Exception:
            slot_roles = []
        xi_sorted = arrange_xi([lp for lp, _ in starters_list], slot_roles)
    bench, reserves = pick_bench(others)
    ordered_live = [(lp, True) for lp in xi_sorted] + [(lp, False) for lp in bench + reserves]

    used_pids: set[int] = set(claimed_pids or ())
    used_nums: set[int] = set()
    free_idx = 0
    plan = DailyPlan(
        team_id=team_id,
        team_name=team.name,
        source_name=live_squad.source,
        formation=live_squad.formation or "4-3-3",
        formation_slots=formation_slots,
    )
    if unmatched_xi:
        plan.warnings.append(
            "Lineup players not found in the squad list (filled with another player): " + ", ".join(unmatched_xi)
        )

    if len(ordered_live) > MAX_SQUAD:
        left_out = [lp.name for lp, _ in ordered_live[MAX_SQUAD:]]
        plan.warnings.append(
            f"The source lists {len(ordered_live)} players but the game's squad format holds {MAX_SQUAD}: "
            f"left out ({len(left_out)}): " + ", ".join(left_out)
        )

    for i, (lp, is_st) in enumerate(ordered_live[:MAX_SQUAD]):
        pos_idx = _POS_CODE_TO_IDX.get(lp.position.upper(), 5)
        num = lp.shirt if (1 <= lp.shirt <= 99 and lp.shirt not in used_nums) else 0
        if not num:
            for c in range(1, 100):
                if c not in used_nums:
                    num = c
                    break
        used_nums.add(num)

        # Match existing player
        cands = list(by_full.get(_norm(lp.name), []))
        if not cands:
            cands = list(by_sur.get(_surname(lp.name), []))
        best_pid = None
        best_sc = -1
        for pid in cands:
            if pid in used_pids:
                continue
            p = db.players[pid]
            sc = 0
            if _norm(p.name) == _norm(lp.name):
                sc += 100
            if pid in current_pids:
                sc += 50
            if lp.age and abs(p.age - lp.age) <= 2:
                sc += 15
            if p.reg_pos == pos_idx:
                sc += 10
            if sc > best_sc and sc >= 40:
                best_sc = sc
                best_pid = pid

        est = estimate_ovr(lp, avg_ovr)
        if best_pid is not None:
            used_pids.add(best_pid)
            status = "matched"
            est = db.players[best_pid].overall()  # real FL 2027 rating of the matched player
            lbl = f"{db.players[best_pid].name} (ID {best_pid}, OVR {db.players[best_pid].overall()})"
        else:
            while free_idx < len(free_agents) and free_agents[free_idx] in used_pids:
                free_idx += 1
            if free_idx < len(free_agents):
                best_pid = free_agents[free_idx]
                free_idx += 1
                used_pids.add(best_pid)
                status = "reuse"
                lbl = f"Free agent ID {best_pid}"
            else:
                status = "new"
                lbl = "New FL 2027 player"

        plan.rows.append(DailyRow(
            slot=i + 1,
            is_starter=is_st,
            live=lp,
            pos_idx=pos_idx,
            shirt_num=num,
            est_ovr=est,
            target_pid=best_pid,
            status=status,
            target_label=lbl,
        ))
    if fit_level:
        fit_plan_to_division(db, plan, level_ref, level_below)
    return plan


def apply_daily_plan(
    session: FLSession,
    plan: DailyPlan,
    update_existing_stats: bool = False,
    save_now: bool = True,
) -> list[str]:
    """Write DailyPlan to FLSession (livecpk\\FLOTPE pesdb + EDIT00000000 Game Plan)."""
    if len(plan.rows) < MIN_SQUAD:
        raise ValueError(
            f"{plan.team_name}: the source gave only {len(plan.rows)} player(s) (a squad needs at least {MIN_SQUAD}); "
            "nothing was changed. Try another source (Sofascore / Manual browser)."
        )
    db = session.db
    tid = plan.team_id
    next_row_id = max((a.row_id for a in db.assignments), default=100000) + 1
    next_pid = max(db.players.keys(), default=200000) + 1
    template_raw = next(iter(db.players.values())).raw if db.players else bytes(312)

    new_squad: list[AssignmentRecord] = []
    matched = reused = created = 0
    nations = nation_index(session)
    no_nation: set[str] = set()
    nat_fixed = 0

    for idx, row in enumerate(plan.rows):
        pid = row.target_pid
        if pid is None:
            pid = next_pid
            next_pid += 1
            prec = PlayerRecord.from_bytes(bytes(template_raw))
            prec.player_id = pid
            struct.pack_into("<I", prec.raw, 4, 0)  # callname_id 0 = use own id (do not inherit the template's commentary name)
            db.players[pid] = prec
            created += 1
            write_full = True
        else:
            prec = db.players[pid]
            if row.status == "matched":
                matched += 1
                write_full = update_existing_stats
                if not write_full and plan.level_shift:
                    # keep the player's own profile, moved to the division's level
                    prec.abilities = [max(40, min(99, v + plan.level_shift)) for v in prec.abilities]
                    session.mark_player_modified(pid)
            else:
                reused += 1
                write_full = True

        if write_full:
            prec.name = row.live.name
            prec.shirt_name = re.sub(r"[^A-Za-z0-9 .'-]", "", row.live.name).upper()[:16] or "PLAYER"
            prec.reg_pos = row.pos_idx
            if row.live.age:
                prec.age = max(15, min(55, row.live.age))
            if row.live.height_cm:
                prec.height = max(150, min(215, row.live.height_cm))
            if row.live.foot:
                prec.foot = 1 if row.live.foot.lower().startswith("l") else 0
            pr = [0] * len(POS_BITS)
            pr[row.pos_idx] = 2
            for ep in row.live.extra_positions:
                ei = _POS_CODE_TO_IDX.get(str(ep).upper())
                if ei is not None and pr[ei] == 0:
                    pr[ei] = 1
            prec.pos_ratings = pr
            prec.abilities = synth_abilities(db, row.pos_idx, row.est_ovr, prec.height, prec.age, row.live.name)
            session.mark_player_modified(pid)

        # Nationality from the source, always (players created earlier kept the template's, e.g. Afghanistan)
        nat = _nat_key(row.live.nationality)
        if nat:
            nid = nations.get(nat)
            if nid is None:
                no_nation.add(row.live.nationality)
            elif prec.nation != nid:
                prec.nation = nid
                session.mark_player_modified(pid)
                nat_fixed += 1

        # Remove from previous club (never national teams id < 100)
        for other_tid, other_sq in list(db.team_squads.items()):
            if other_tid == tid or other_tid < 100:
                continue
            filtered = [a for a in other_sq if a.player_id != pid]
            if len(filtered) != len(other_sq):
                db.team_squads[other_tid] = filtered
                session.mark_squad_modified(other_tid)

        pack = ((idx & 63) << 10) | ((row.shirt_num - 1) & 1023)
        new_squad.append(AssignmentRecord(
            row_id=next_row_id,
            player_id=pid,
            team_id=tid,
            pack=pack,
        ))
        next_row_id += 1

    db.team_squads[tid] = new_squad
    db.assignments = [a for sq in db.team_squads.values() for a in sq]
    session.mark_squad_modified(tid)

    formation_note = ""
    if plan.formation_slots:
        for variant in range(3):
            session.update_formation(tid, variant, plan.formation_slots)
        formation_note = f" Formation set to {plan.formation} as played."

    log = [
        f"Updated {plan.team_name} ({tid}) from {plan.source_name} ({plan.formation}): "
        f"{len(new_squad)} players ({matched} matched, {reused} reused, {created} new)."
        + formation_note
        + (f" Nationality set for {nat_fixed} player(s)." if nat_fixed else "")
    ]
    if plan.level_note:
        log.append(plan.level_note)
    if no_nation:
        log.append("[WARN] Countries not found in the game's national teams (nationality left as it was): "
                   + ", ".join(sorted(no_nation)))
    if save_now:
        saved = session.save()
        log.append(f"Saved {len(saved)} file(s).")
    return log
