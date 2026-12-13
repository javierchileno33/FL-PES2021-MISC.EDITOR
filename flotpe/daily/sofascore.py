"""Sofascore source for the Daily Updater (squad, ratings, last XI / average of the last 5 matches).

Sofascore's API answers browsers, not scripts, so these functions download through `daily_sources._http_get`:
the embedded browser installs `daily_sources.HTTP_HOOK` (url -> text) and every request is made by it.
Field names follow Sofascore's public JSON; every access is defensive so a missing field never aborts a club.
"""

import datetime
import json
import os
import re
import time
import urllib.parse

from . import daily_sources as ds

API = "https://api.sofascore.com/api/v1"
_LINE_POS = {"G": "GK", "D": "CB", "M": "CM", "F": "ST"}
_LINE_OF = {"GK": "G", "CB": "D", "LB": "D", "RB": "D", "CDM": "M", "CM": "M", "CAM": "M", "LM": "M", "RM": "M",
            "LW": "F", "RW": "F", "SS": "F", "ST": "F"}


def parse_sofa_url(text):
    """'https://www.sofascore.com/team/football/palestino/2927', 'sofa:2927' -> team id, or None."""
    s = (text or "").strip()
    m = re.match(r"^sofa:(\d+)$", s, flags=re.I)
    if m:
        return int(m.group(1))
    if "sofascore." not in s.lower():
        return None
    # new form: /football/team/<slug>/<id>; old form: /team/football/<slug>/<id>
    m = re.search(r"/team/(?:football/)?[^/?#]+/(\d+)", s) or re.search(r"/team/(\d+)", s)
    return int(m.group(1)) if m else None


def _get(path):
    raw = ds._http_get(API + path, ds.HEADERS_JSON, timeout=25)
    raw = (raw or "").strip()
    if raw.startswith("<"):  # browser wrapped the JSON in a page
        m = re.search(r"<pre[^>]*>(.*?)</pre>", raw, flags=re.S)
        if not m:
            raise ValueError("Sofascore did not return JSON for " + path)
        import html as _h
        raw = _h.unescape(m.group(1))
    return json.loads(raw)


def _norm(s):
    return ds.steal.norm(s)


LAST_SEARCH_INFO = ""


def search_sofascore_team(query):
    """-> [(team_id, name, country)] best first. LAST_SEARCH_INFO describes what came back (for error messages)."""
    global LAST_SEARCH_INFO
    q = (query or "").strip()
    if not q:
        return []
    out, seen, info = [], set(), []
    for path in ("/search/all?q=%s", "/search/teams?q=%s"):
        try:
            data = _get(path % urllib.parse.quote(q))
        except Exception as exc:  # noqa: BLE001
            info.append(f"{path.split('?')[0]}: {str(exc)[:80]}")
            continue
        res_list = data.get("results") if isinstance(data, dict) else None
        info.append(f"{path.split('?')[0]}: {len(res_list or [])} results, keys={sorted(data)[:5] if isinstance(data, dict) else type(data).__name__}")
        for res in res_list or []:
            ent = res.get("entity") if isinstance(res, dict) and isinstance(res.get("entity"), dict) else res
            if not isinstance(ent, dict):
                continue
            kind = str(res.get("type") or ent.get("type") or "").lower()
            if kind and kind != "team":
                continue
            sport = ((ent.get("sport") or {}).get("slug")) or ""
            if sport and sport != "football":
                continue
            tid = ent.get("id")
            if not tid or tid in seen or not ent.get("name"):
                continue
            seen.add(tid)
            out.append((int(tid), str(ent.get("name") or ""), str(((ent.get("country") or {}).get("name")) or "")))
        if out:
            break
    LAST_SEARCH_INFO = "; ".join(info) + (f"; names={[o[1] for o in out[:4]]}" if out else "")
    return out


def best_match(club_name, hits):
    """Pick the hit whose name equals / contains the club name; None when unsure."""
    n = _norm(club_name)
    for tid, name, _ in hits:
        if _norm(name) == n:
            return tid
    for tid, name, _ in hits:
        nn = _norm(name)
        if n and (n in nn or nn in n):
            return tid
    return None


def _player_from(pl):
    p = pl.get("player") if isinstance(pl.get("player"), dict) else pl
    name = str(p.get("name") or "").strip()
    if not name:
        return None
    det = [str(x) for x in (p.get("positionsDetailed") or []) if x]
    letter = str(p.get("position") or "").upper()
    parts = [ds.norm_pos(x) for x in det] or ([_LINE_POS[letter]] if letter in _LINE_POS else ["CM"])
    age = 0
    ts = p.get("dateOfBirthTimestamp")
    if ts:
        try:
            age = max(0, int((datetime.datetime.utcnow() - datetime.datetime.utcfromtimestamp(int(ts))).days // 365.25))
        except (TypeError, ValueError, OverflowError, OSError):
            age = 0
    try:
        shirt = int(p.get("jerseyNumber") or p.get("shirtNumber") or pl.get("jerseyNumber") or pl.get("shirtNumber") or 0)
    except (TypeError, ValueError):
        shirt = 0
    if not 1 <= shirt <= 99:
        shirt = 0
    try:
        height = int(p.get("height") or 0)
    except (TypeError, ValueError):
        height = 0
    if not 148 <= height <= 215:
        height = 0
    foot = str(p.get("preferredFoot") or "")
    try:
        value = int(p.get("proposedMarketValue") or (p.get("proposedMarketValueRaw") or {}).get("value") or 0)
    except (TypeError, ValueError, AttributeError):
        value = 0
    return ds.LivePlayer(
        name=name, position=parts[0], extra_positions=parts[1:], shirt=shirt, age=age, height_cm=height,
        nationality=str(((p.get("country") or {}).get("name")) or ""), foot=foot.capitalize() if foot else "",
        transfer_value=value,
    )


def _match_lineup(event, team_id, use_cache=True):
    """One finished event -> {formation, starters[(name,pos)], captain, subs[names], ratings{norm:rating}} or None."""
    eid = event.get("id")
    cpath = os.path.join(ds._cache_dir(), "sofa_lineup_%s.json" % eid)
    data = None
    if use_cache and os.path.isfile(cpath):
        try:
            with open(cpath, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = None
    if data is None:
        data = _get("/event/%s/lineups" % eid)
        try:
            with open(cpath, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except OSError:
            pass
    side = "home" if int(((event.get("homeTeam") or {}).get("id")) or 0) == int(team_id) else "away"
    t = data.get(side)
    if not isinstance(t, dict):
        return None
    formation = str(t.get("formation") or "")
    if not re.fullmatch(r"\d+(?:-\d+){2,3}", formation):
        formation = ""
    starters, subs, ratings, captain = [], [], {}, ""
    lines = []
    for pl in t.get("players") or []:
        if not isinstance(pl, dict) or not isinstance(pl.get("player"), dict):
            continue
        name = str(pl["player"].get("name") or "").strip()
        if not name:
            continue
        rt = ((pl.get("statistics") or {}).get("rating"))
        if rt:
            try:
                ratings[_norm(name)] = float(rt)
            except (TypeError, ValueError):
                pass
        if pl.get("substitute"):
            subs.append(name)
            continue
        letter = str(pl.get("position") or pl["player"].get("position") or "").upper()
        starters.append([name, letter])
        if pl.get("captain"):
            captain = name
    if len(starters) < 11:
        return None
    starters = starters[:11]
    # Give each starter the formation slot of his place (GK, defenders, midfield, attack), when the shape fits
    slots = ds._AVG_SLOTS.get(formation)
    out = []
    for i, (name, letter) in enumerate(starters):
        pos = "GK" if i == 0 else _LINE_POS.get(letter, "CM")
        if slots and i < len(slots) and (i == 0 or _LINE_OF.get(slots[i]) == letter or not letter):
            pos = slots[i]
        out.append((name, pos))
    return {"formation": formation, "starters": out, "captain": captain, "subs": subs, "ratings": ratings}


def fetch_sofascore_team(team_id, use_cache=True, lineup_mode=ds.LINEUP_LAST):
    team = _get("/team/%d" % int(team_id)).get("team") or {}
    club = str(team.get("name") or "").strip()
    sq = _get("/team/%d/players" % int(team_id))
    members, seen = [], set()
    for pl in sq.get("players") or []:
        if not isinstance(pl, dict):
            continue
        lp = _player_from(pl)
        if lp is None or _norm(lp.name) in seen:
            continue
        seen.add(_norm(lp.name))
        members.append(lp)
    if len(members) < 11:
        raise ValueError("Sofascore squad for team %s has only %d players" % (team_id, len(members)))

    events = []
    for page in (0, 1):
        try:
            ev = _get("/team/%d/events/last/%d" % (int(team_id), page)).get("events") or []
        except Exception:
            ev = []
        events += [e for e in ev if isinstance(e, dict) and ((e.get("status") or {}).get("type") == "finished")]
        if len(events) >= ds.LINEUP_MATCHES:
            break
    events.sort(key=lambda e: e.get("startTimestamp") or 0)
    n = ds.LINEUP_MATCHES if ds.is_avg_mode(lineup_mode) else 1
    lineups = []
    for e in events[-n:]:
        try:
            ml = _match_lineup(e, team_id, use_cache=use_cache)
        except Exception:
            ml = None
        if ml:
            lineups.append(ml)

    formation, xi, captain = "", [], ""
    src = "Sofascore"
    if lineups:
        formation, xi, captain, starts, bench = ds._build_avg_lineup(lineups, members)
        by = {_norm(m.name): m for m in members}
        for m in members:
            k = _norm(m.name)
            m.starts, m.bench_apps = starts.get(k, 0), bench.get(k, 0)
        acc = {}
        for ml in lineups:
            for k, r in ml["ratings"].items():
                acc.setdefault(k, []).append(r)
        for k, rs in acc.items():
            if k in by and not by[k].rating:
                by[k].rating = round(sum(rs) / len(rs), 2)
        src = "Sofascore (Avg %d matches)" % len(lineups) if ds.is_avg_mode(lineup_mode) else "Sofascore (Last XI)"
    return ds.LiveSquad(
        club_name=club, source=src, source_id="sofa:%d" % int(team_id), formation=formation or "4-3-3",
        starting_xi=xi, captain=captain, squad_complete=len(members) >= 11, members=members,
    )
