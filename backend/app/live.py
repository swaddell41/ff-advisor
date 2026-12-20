"""
Live scoreboard: this week's matchup in every in-season league, with each
starter's points so far and the state of their NFL game.

Sources
  * Sleeper — public /v1/league/{id}/matchups/{week}: live points per
    roster and per player (starters_points aligned to starters), refreshed
    through the client with a 20s TTL.
  * ESPN — league view mMatchupScore + mBoxscore for the scoring period:
    schedule[].home/away.totalPointsLive and rosterForCurrentScoringPeriod
    entries with appliedStatTotal.
  * NFL game state — ESPN's public scoreboard (state pre/in/post + clock),
    cached 30s, keyed by team so each starter carries its game status.
  * Projection for unplayed starters — the cached ESPN weekly projection,
    so "projected final" = points so far + projections of players who
    haven't kicked off.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import logging
import math
import requests

from app.db import get_connection
from app.lineup import LIVE_ROSTER_TTL, SLOT_ORDER, current_nfl_week
from app.playoffs import status_for as playoff_status
from app.redraft import (

    ESPN_POS,
    ESPN_SLOT,
    _slot_id,
    PRO_TEAM,
    _cache_get,
    _cache_set,
    _dst_espn_id_by_abbrev,
    _espn_to_sleeper,
    _sleeper_to_espn,
    fetch_auction_values,
)

logger = logging.getLogger(__name__)

STATUS_TTL = 30
MATCHUP_TTL = 20


def fetch_game_status(conn) -> dict[str, dict]:
    """team abbrev -> {state: pre|in|post, detail, opp} from ESPN's scoreboard."""
    key = "scoreboard://status/v4"
    cached = _cache_get(conn, key, STATUS_TTL)
    if cached is not None:
        return cached
    out: dict[str, dict] = {}
    try:
        resp = requests.get("https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard", timeout=15)
        resp.raise_for_status()
        for ev in resp.json().get("events") or []:
            comp = (ev.get("competitions") or [{}])[0]
            status_obj = ev.get("status") or {}
            st = status_obj.get("type") or {}
            state = st.get("state") or "pre"
            detail = st.get("shortDetail") or ""
            period = int(status_obj.get("period") or 0)
            clock = str(status_obj.get("displayClock") or "")
            frac = frac_remaining(state, period, clock, detail)
            sit = comp.get("situation") or {}
            poss_id = str(sit.get("possession") or "")
            red_zone = bool(sit.get("isRedZone"))
            lp = sit.get("lastPlay") or {}
            last_play = {
                "text": lp.get("text") or "",
                "type": ((lp.get("type") or {}).get("text")) or "",
                "score_value": int(lp.get("scoreValue") or 0),
                "athletes": [((a.get("athlete") or {}).get("displayName") or "") for a in (lp.get("athletesInvolved") or [])],
            } if lp else None
            teams = []
            for c in comp.get("competitors") or []:
                ab = ((c.get("team") or {}).get("abbreviation") or "").upper()
                teams.append(("WAS" if ab == "WSH" else ab, c.get("score"), str(c.get("id") or "")))
            for i, (ab, score, cid) in enumerate(teams):
                opp = teams[1 - i][0] if len(teams) == 2 else ""
                has_ball = state == "in" and poss_id and cid == poss_id
                out[ab] = {"state": state, "detail": detail, "opp": opp,
                           "score": score, "opp_score": teams[1 - i][1] if len(teams) == 2 else None,
                           "period": period, "clock": clock, "frac_remaining": frac,
                           "last_play": last_play,
                           "possession": bool(has_ball),
                           "red_zone": bool(has_ball and red_zone),
                           "situation": sit.get("downDistanceText") or ""}
        if out:
            _cache_set(conn, key, out)
    except Exception:
        logger.warning("soft failure", exc_info=True)
    return out


STAT_KEYS = ("pass_yd", "pass_td", "pass_int", "rush_yd", "rush_td", "rec", "rec_yd", "rec_td",
             "fum_lost", "pass_2pt", "rush_2pt", "rec_2pt", "fgm", "xpm", "def_td", "sack", "int", "fum_rec")
_STATS_MEMO: dict[str, tuple[float, dict]] = {}


def fetch_live_stats(season: int, week: int) -> dict[str, dict]:
    """sleeper player_id -> live stat line (STAT_KEYS only). In-process memo,
    25s — never written to the database (it's a per-poll feed)."""
    import time as _t
    key = f"{season}/{week}"
    memo = _STATS_MEMO.get(key)
    if memo and _t.time() - memo[0] <= 25:
        return memo[1]
    out: dict[str, dict] = {}
    try:
        resp = requests.get(
            f"https://api.sleeper.app/stats/nfl/{season}/{week}?season_type=regular"
            "&position[]=QB&position[]=RB&position[]=WR&position[]=TE&position[]=K&position[]=DEF",
            timeout=15,
        )
        resp.raise_for_status()
        for row in resp.json() or []:
            st = row.get("stats") or {}
            out[str(row.get("player_id"))] = {k: float(st[k]) for k in STAT_KEYS if st.get(k)}
        _STATS_MEMO[key] = (_t.time(), out)
    except Exception:
        logger.warning("soft failure", exc_info=True)
    return out


def describe_delta(prev: dict | None, cur: dict | None) -> str:
    """'TD catch · +23 rec yds · +2 rec' from two stat lines."""
    if cur is None:
        return ""
    prev = prev or {}
    d = {k: cur.get(k, 0.0) - prev.get(k, 0.0) for k in STAT_KEYS}
    parts: list[str] = []
    n = lambda x: int(round(x))
    if d["rec_td"] > 0: parts.append(f"{n(d['rec_td'])} TD catch" + ("es" if d["rec_td"] > 1 else ""))
    if d["rush_td"] > 0: parts.append(f"{n(d['rush_td'])} rush TD" + ("s" if d["rush_td"] > 1 else ""))
    if d["pass_td"] > 0: parts.append(f"{n(d['pass_td'])} pass TD" + ("s" if d["pass_td"] > 1 else ""))
    if d["def_td"] > 0: parts.append("defensive TD")
    for k in ("pass_2pt", "rush_2pt", "rec_2pt"):
        if d[k] > 0: parts.append("2-pt conversion"); break
    if d["fgm"] > 0: parts.append(f"{n(d['fgm'])} FG" + ("s" if d["fgm"] > 1 else ""))
    if d["xpm"] > 0: parts.append(f"{n(d['xpm'])} XP")
    for k, label in (("rec_yd", "rec yds"), ("rush_yd", "rush yds"), ("pass_yd", "pass yds")):
        if abs(d[k]) >= 1: parts.append(f"{'+' if d[k] > 0 else ''}{n(d[k])} {label}")
    if d["rec"] > 0: parts.append(f"+{n(d['rec'])} rec")
    if d["sack"] > 0: parts.append(f"{n(d['sack'])} sack" + ("s" if d["sack"] > 1 else ""))
    if d["int"] > 0: parts.append(f"{n(d['int'])} INT")
    if d["fum_rec"] > 0: parts.append("fumble recovery")
    if d["fum_lost"] > 0: parts.append("fumble lost")
    if d["pass_int"] > 0: parts.append("INT thrown")
    return " · ".join(parts)


def match_last_play(status: dict, team: str, name: str) -> str | None:
    """ESPN's last play for the player's game, if it names the player."""
    g = status.get(team) or {}
    lp = g.get("last_play")
    if not lp or not lp.get("text"):
        return None
    last = name.split()[-1].lower().rstrip(".")
    hay = (lp["text"] + " " + " ".join(lp.get("athletes") or [])).lower()
    return lp["text"] if last and last in hay else None


def frac_remaining(state: str, period: int, clock: str, detail: str = "") -> float:
    """
    Share of the game still to be played, for scaling a player's projection:
    pre 1.0 · post 0.0 · in-progress from quarter + clock (halftime 0.5,
    overtime a sliver). Regulation = 4 × 15 min.
    """
    if state == "pre":
        return 1.0
    if state == "post":
        return 0.0
    d = (detail or "").lower()
    if "half" in d:
        return 0.5
    if period >= 5 or "ot" in d.split():
        return 0.08
    try:
        mm, ss = clock.split(":")
        secs = int(mm) * 60 + int(ss)
    except Exception:
        secs = 0
    if period <= 0:
        return 1.0
    remaining = max(0, 4 - period) * 900 + secs
    return round(min(1.0, max(0.0, remaining / 3600)), 3)


def _game(status: dict, team: str) -> dict:
    g = status.get(team)
    if not g:
        return {"state": "bye", "detail": "bye", "frac": 0.0}
    frac = g.get("frac_remaining")
    if frac is None:
        frac = 1.0 if g["state"] == "pre" else 0.5 if g["state"] == "in" else 0.0
    return {"state": g["state"], "detail": g["detail"], "frac": frac}


def _remaining(s: dict) -> float:
    """Projection still on the table for one starter: full before kickoff,
    scaled by game clock while playing, nothing when final/bye."""
    g = s["game"]
    if g["state"] == "pre":
        return float(s["proj"])
    if g["state"] == "in":
        return float(s["proj"]) * float(g.get("frac", 0.5))
    return 0.0


# Points-variance per projected point still to come. Calibrated against
# Sleeper's own in-game win odds across a Sunday of Sam's leagues (they land
# within a few points of each other at c=10): a team with 130 projected
# points left has a spread of about 36, with 12 left about 11.
VAR_PER_PROJ_PT = 10.0


def win_prob(me: dict | None, opp: dict | None) -> int | None:
    """Chance my side finishes ahead, from the live score plus what's left.
    Each side's remaining points ~ N(proj_remaining, VAR_PER_PROJ_PT × proj_remaining);
    once nobody has anything left, it's simply who's ahead."""
    if not me or not opp:
        return None
    diff = (me["points"] + me["proj_remaining"]) - (opp["points"] + opp["proj_remaining"])
    var = VAR_PER_PROJ_PT * (me["proj_remaining"] + opp["proj_remaining"])
    if var <= 0:
        return 100 if diff > 0 else (0 if diff < 0 else 50)
    z = diff / math.sqrt(var)
    p = 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))
    return int(min(99, max(1, round(100 * p))))


def _side(name: str, owner: str, starters: list[dict], total: float | None = None, record: str | None = None) -> dict:
    pts = round(sum(s["points"] for s in starters), 2) if total is None else round(float(total), 2)
    for s in starters:
        s["proj_live"] = round(float(s["points"]) + _remaining(s), 1)
    return {
        "name": name,
        "owner": owner,
        "record": record,
        "points": pts,
        "proj_remaining": round(sum(_remaining(s) for s in starters), 1),
        "yet_to_play": sum(1 for s in starters if s["game"]["state"] == "pre"),
        "in_play": sum(1 for s in starters if s["game"]["state"] == "in"),
        "starters": starters,
    }


def live_sleeper(league_id: str, week: int, user_id: str, season: int = 2026) -> dict:
    from app.ingestion.sleeper import SleeperClient

    conn = get_connection()
    try:
        client = SleeperClient(conn)
        league = client.get_league(league_id)
        users = {u["user_id"]: u for u in client.get_league_users(league_id)}
        rosters = client.get_league_rosters(league_id, ttl=LIVE_ROSTER_TTL)
        matchups = client.get_matchups(league_id, week, ttl=MATCHUP_TTL)
        all_players = client.get_players_slim()
        values = fetch_auction_values(conn, season)
        xwalk = _sleeper_to_espn(conn)
        dst = _dst_espn_id_by_abbrev()
        status = fetch_game_status(conn)
        slots = [s for s in (league.get("roster_positions") or []) if s != "BN"]

        by_roster = {r["roster_id"]: r for r in rosters}

        def team_name(rid: int) -> tuple[str, str]:
            r = by_roster.get(rid) or {}
            u = users.get(r.get("owner_id") or "", {})
            return ((u.get("metadata") or {}).get("team_name") or u.get("display_name") or f"Roster {rid}",
                    u.get("display_name") or "")

        def record(rid: int) -> str:
            rs = (by_roster.get(rid) or {}).get("settings") or {}
            t = int(rs.get("ties") or 0)
            return f"{int(rs.get('wins') or 0)}-{int(rs.get('losses') or 0)}" + (f"-{t}" if t else "")

        def starters_of(m: dict) -> list[dict]:
            rows = []
            pts = m.get("starters_points") or []
            for i, sid in enumerate(m.get("starters") or []):
                if not sid or sid == "0":
                    continue
                meta = all_players.get(str(sid)) or {}
                eid = xwalk.get(str(sid)) or dst.get(str(sid))
                v = values.get(eid) if eid else None
                team = (meta.get("team") or (v or {}).get("team") or "").upper()
                pos = meta.get("position") or (v or {}).get("pos") or "?"
                name = (v or {}).get("name") or f"{meta.get('first_name', '')} {meta.get('last_name', '')}".strip() or str(sid)
                rows.append({
                    "sid": str(sid),
                    "name": name, "pos": "DST" if pos == "DEF" else pos,
                    "slot": slots[i] if i < len(slots) else "?",
                    "team": team,
                    "points": round(float(pts[i]) if i < len(pts) and pts[i] is not None else 0.0, 2),
                    "proj": float(((v or {}).get("weeks") or {}).get(str(week)) or 0.0),
                    "game": _game(status, team),
                })
            return rows

        mine = next((m for m in matchups if str((by_roster.get(m["roster_id"]) or {}).get("owner_id")) == str(user_id)), None)
        opp = next((m for m in matchups if mine and m["matchup_id"] == mine["matchup_id"] and m["roster_id"] != mine["roster_id"]), None)
        me_side = _side(*team_name(mine["roster_id"]), starters_of(mine), mine.get("points"), record(mine["roster_id"])) if mine else None
        opp_side = _side(*team_name(opp["roster_id"]), starters_of(opp), opp.get("points"), record(opp["roster_id"])) if opp else None

        board = []
        seen = set()
        for m in matchups:
            mid = m.get("matchup_id")
            if mid in seen or mid is None:
                continue
            pair = [x for x in matchups if x.get("matchup_id") == mid]
            if len(pair) == 2:
                seen.add(mid)
                a, b = pair
                board.append({"a": {"name": team_name(a["roster_id"])[0], "points": float(a.get("points") or 0)},
                              "b": {"name": team_name(b["roster_id"])[0], "points": float(b.get("points") or 0)}})
        all_sides = [_side(*team_name(m["roster_id"]), starters_of(m), m.get("points")) for m in matchups]
        return {"platform": "sleeper", "league_id": league_id, "league": league.get("name"),
                "week": week, "me": me_side, "opp": opp_side, "scoreboard": board,
                "median_auto": int((league.get("settings") or {}).get("league_average_match") or 0) == 1,
                "_all_sides": all_sides}
    finally:
        conn.close()


def live_espn(league_id: str, week: int, team_id: int, season: int = 2026, name: str | None = None) -> dict:
    from app.api.espn import LM_API, _espn_cookies

    conn = get_connection()
    try:
        values = fetch_auction_values(conn, season)
        status = fetch_game_status(conn)
        rev = _espn_to_sleeper(conn)
        url = (f"{LM_API}/seasons/{season}/segments/0/leagues/{league_id}"
               f"?view=mMatchupScore&view=mBoxscore&view=mTeam&scoringPeriodId={week}")
        resp = requests.get(url, cookies=_espn_cookies(), timeout=20)
        resp.raise_for_status()
        data = resp.json()
        names = {t["id"]: (t.get("name") or f"Team {t['id']}") for t in data.get("teams") or []}
        records = {}
        for t in data.get("teams") or []:
            rec = (t.get("record") or {}).get("overall") or {}
            ties = int(rec.get("ties") or 0)
            records[t["id"]] = f"{int(rec.get('wins') or 0)}-{int(rec.get('losses') or 0)}" + (f"-{ties}" if ties else "")
        sched = [m for m in data.get("schedule") or [] if m.get("matchupPeriodId") == week]

        def total(s: dict) -> float:
            return float(s.get("totalPointsLive") if s.get("totalPointsLive") is not None else (s.get("totalPoints") or 0))

        def starters_of(s: dict) -> list[dict]:
            rows = []
            for e in ((s.get("rosterForCurrentScoringPeriod") or {}).get("entries")) or []:
                slot = ESPN_SLOT.get(_slot_id(e))
                if not slot:
                    continue
                ppe = e.get("playerPoolEntry") or {}
                p = ppe.get("player") or {}
                eid = str(p.get("id"))
                v = values.get(eid)
                team = PRO_TEAM.get(p.get("proTeamId"), (v or {}).get("team") or "")
                rows.append({
                    "sid": rev.get(eid),
                    "name": p.get("fullName") or eid,
                    "pos": (v or {}).get("pos") or ESPN_POS.get(p.get("defaultPositionId"), "?"),
                    "slot": "DEF" if slot == "DEF" else slot,
                    "team": team,
                    "points": round(float(ppe.get("appliedStatTotal") or 0), 2),
                    "proj": float(((v or {}).get("weeks") or {}).get(str(week)) or 0.0),
                    "game": _game(status, team),
                })
            rows.sort(key=lambda r: SLOT_ORDER.index(r["slot"]) if r["slot"] in SLOT_ORDER else 99)
            return rows

        mine = next((m for m in sched if team_id in ((m.get("home") or {}).get("teamId"), (m.get("away") or {}).get("teamId"))), None)
        me_side = opp_side = None
        if mine:
            me_raw = mine["home"] if (mine.get("home") or {}).get("teamId") == team_id else mine.get("away")
            opp_raw = mine["away"] if me_raw is mine.get("home") else mine.get("home")
            me_side = _side(names.get(me_raw.get("teamId"), ""), "", starters_of(me_raw), total(me_raw), records.get(me_raw.get("teamId"))) if me_raw else None
            opp_side = _side(names.get(opp_raw.get("teamId"), ""), "", starters_of(opp_raw), total(opp_raw), records.get(opp_raw.get("teamId"))) if opp_raw else None
        board = [{"a": {"name": names.get((m.get("home") or {}).get("teamId"), "?"), "points": total(m.get("home") or {})},
                  "b": {"name": names.get((m.get("away") or {}).get("teamId"), "?"), "points": total(m.get("away") or {})}}
                 for m in sched if m.get("home") and m.get("away")]
        all_sides = []
        for m in sched:
            for side_key in ("home", "away"):
                raw = m.get(side_key)
                if raw:
                    all_sides.append(_side(names.get(raw.get("teamId"), ""), "", starters_of(raw), total(raw)))
        return {"platform": "espn", "league_id": league_id, "league": name or (data.get("settings") or {}).get("name") or "ESPN League",
                "week": week, "me": me_side, "opp": opp_side, "scoreboard": board,
                "median_auto": False, "_all_sides": all_sides}
    finally:
        conn.close()


OFFENSE = {"QB", "RB", "WR", "TE", "K"}


def aggregate(results: list[dict], status: dict) -> dict:
    """
    Cross-league views: starters in the red zone right now (mine vs my
    opponents'), top performers (mine vs opponents'), and conflicts —
    players I start in one league while facing them in another.
    """
    mine: dict[str, dict] = {}
    theirs: dict[str, dict] = {}
    my_rz, opp_rz = [], []

    def key(s: dict) -> str:
        return f"{s['name']}|{s['pos']}"

    for m in results:
        league = m.get("league") or ""
        for side, book, rz in ((m.get("me"), mine, my_rz), (m.get("opp"), theirs, opp_rz)):
            if not side:
                continue
            for s in side.get("starters") or []:
                k = key(s)
                row = book.setdefault(k, {"name": s["name"], "pos": s["pos"], "team": s["team"],
                                          "points": 0.0, "leagues": [], "game": s["game"]})
                row["points"] = max(row["points"], float(s["points"]))
                row["leagues"].append(league)
                g = status.get(s["team"]) or {}
                if g.get("red_zone") and s["pos"] in OFFENSE and league not in [r["league"] for r in rz if r["name"] == s["name"]]:
                    rz.append({"name": s["name"], "pos": s["pos"], "team": s["team"], "league": league,
                               "situation": g.get("situation") or "", "detail": g.get("detail") or "",
                               "vs": side.get("name") if side is m.get("opp") else None})

    def top(book: dict, n: int = 8) -> list[dict]:
        rows = [r for r in book.values() if r["points"] > 0]
        rows.sort(key=lambda r: -r["points"])
        return rows[:n]

    conflicts = []
    for k in mine.keys() & theirs.keys():
        conflicts.append({
            "name": mine[k]["name"], "pos": mine[k]["pos"], "team": mine[k]["team"],
            "points": mine[k]["points"], "game": mine[k]["game"],
            "have_in": mine[k]["leagues"], "face_in": theirs[k]["leagues"],
        })
    conflicts.sort(key=lambda c: -c["points"])
    return {
        "red_zone": {"mine": my_rz, "opp": opp_rz},
        "top": {"mine": top(mine), "opp": top(theirs)},
        "conflicts": conflicts,
    }


EVENT_TTL = 20 * 60        # a scoring burst stays in the feed this long, fading
EVENT_MIN_DELTA = 2.0      # points jump between polls that counts as "something happened"


def _load_events(conn, uid: str) -> tuple[dict, list, dict]:
    state = _cache_get(conn, f"live://state/{uid}", EVENT_TTL) or {}
    return state.get("snap") or {}, state.get("events") or [], state.get("stats") or {}


def median_pref_key(uid: str) -> str:
    return f"pref://median/{uid}"


def median_verdict(mine_now: float, mine_proj: float, med_now: float, med_proj: float,
                   any_left: bool, avg_remaining: float) -> str:
    """won/lost once nobody has players left; else likely/close against the
    projected median, with a cushion that scales with what's still to play."""
    if not any_left:
        return "won" if mine_now > med_now else "lost" if mine_now < med_now else "tied"
    margin = mine_proj - med_proj
    cushion = 5.0 + 0.25 * avg_remaining
    if abs(margin) > cushion:
        return "likely win" if margin > 0 else "likely loss"
    return "close"


def median_block(sides: list[dict], mine: dict | None) -> dict | None:
    """sides: every team's {name, points, proj_remaining, in_play, yet_to_play}."""
    import statistics
    if not sides or not mine:
        return None
    now = [float(x["points"]) for x in sides]
    proj = [float(x["points"]) + float(x.get("proj_remaining") or 0) for x in sides]
    left = [int(x.get("in_play") or 0) + int(x.get("yet_to_play") or 0) for x in sides]
    med_now, med_proj = statistics.median(now), statistics.median(proj)
    mine_now = float(mine["points"]); mine_proj = mine_now + float(mine.get("proj_remaining") or 0)
    avg_rem = sum(float(x.get("proj_remaining") or 0) for x in sides) / len(sides)
    return {
        "now": round(med_now, 2), "proj": round(med_proj, 1),
        "mine_now": round(mine_now, 2), "mine_proj": round(mine_proj, 1),
        "margin_now": round(mine_now - med_now, 1), "margin_proj": round(mine_proj - med_proj, 1),
        "teams_left": sum(1 for n in left if n > 0), "teams": len(sides),
        "verdict": median_verdict(mine_now, mine_proj, med_now, med_proj, any(n > 0 for n in left), avg_rem),
    }


def build_feed(results: list[dict], status: dict, extras: dict, prev: dict, events: list, now: float,
               prev_stats: dict | None = None, live_stats: dict | None = None) -> tuple[list[dict], dict, list, dict]:
    """
    Rank everything on the page by how much it matters RIGHT NOW.
    Returns (feed items sorted by score desc, new points snapshot, event log).
    """
    feed: list[dict] = []

    # Who is mine / against me, per player key, for labeling events.
    mine_in: dict[str, list[str]] = {}
    opp_in: dict[str, list[str]] = {}
    snapshot: dict[str, float] = {}
    stats_now: dict[str, dict] = {}
    prev_stats = prev_stats or {}
    live_stats = live_stats or {}
    # Points are snapshotted per league ("lg|<platform>:<league_id>|<name>|<pos>"):
    # leagues score differently, so a per-player max would jump whenever
    # the set of leagues changes and invent "plays" from finished games.
    for m in results:
        lg = m.get("league") or ""
        lkey = f"{m.get('platform')}:{m.get('league_id')}"
        for side, book in ((m.get("me"), mine_in), (m.get("opp"), opp_in)):
            for st in (side or {}).get("starters") or []:
                k = f"{st['name']}|{st['pos']}"
                book.setdefault(k, []).append(lg)
                snapshot[f"lg|{lkey}|{k}"] = float(st["points"])
                snapshot.setdefault(f"meta|{k}", {"name": st["name"], "pos": st["pos"], "team": st["team"], "game": st["game"]})  # type: ignore[arg-type]
                if st.get("sid") and st["sid"] in live_stats:
                    stats_now[k] = live_stats[st["sid"]]

    # 1. Red zone — top of the page whenever it's live.
    rz = extras.get("red_zone") or {}
    if rz.get("mine") or rz.get("opp"):
        feed.append({"kind": "redzone", "score": 100 + 3 * (len(rz.get("mine") or []) + len(rz.get("opp") or [])),
                     "mine": rz.get("mine") or [], "opp": rz.get("opp") or []})

    # 2. Scoring bursts since the last poll (kept ~20 min, fading).
    new_events = []
    deltas: dict[str, list[float]] = {}
    now_pts: dict[str, float] = {}
    for sk, pts in snapshot.items():
        if not sk.startswith("lg|"):
            continue
        k = sk.split("|", 2)[2]
        now_pts[k] = max(now_pts.get(k, 0.0), float(pts))
        before = prev.get(sk) if prev else None
        if isinstance(before, (int, float)):
            deltas.setdefault(k, []).append(float(pts) - float(before))
    if prev:
        for k, ds in deltas.items():
            # Same league, same scoring: the biggest swing is the play.
            delta = round(max(ds, key=abs), 1)
            if abs(delta) >= EVENT_MIN_DELTA:
                meta = snapshot.get(f"meta|{k}") or {}
                pts = now_pts[k]
                # A game that was already final last poll has no new plays —
                # a change there is a stat correction, not "just happened".
                prev_game = (prev.get(f"meta|{k}") or {}).get("game") or {}
                if (meta.get("game") or {}).get("state") == "post" and prev_game.get("state") == "post":
                    continue
                # Only describe when we hold the player's stat line from the
                # previous poll — otherwise the "diff" would be his whole game.
                why = describe_delta(prev_stats[k], stats_now[k]) if (k in stats_now and k in prev_stats) else ""
                play = match_last_play(status, meta.get("team") or "", meta.get("name") or "")
                new_events.append({"key": k, "name": meta.get("name"), "pos": meta.get("pos"), "team": meta.get("team"),
                                   "delta": delta, "points": pts, "game": meta.get("game"),
                                   "why": why, "play": play,
                                   "mine": mine_in.get(k, []), "opp": opp_in.get(k, []), "ts": now})
    events = [e for e in events if now - e.get("ts", 0) < EVENT_TTL] + new_events
    for e in events:
        age_min = (now - e.get("ts", now)) / 60
        feed.append({"kind": "score", "score": 82 + min(abs(e["delta"]), 15) - age_min * 3, **e})

    # 3. Matchups — close + live floats up, decided/dormant sinks.
    for m in results:
        me, opp = m.get("me") or {}, m.get("opp") or {}
        live_players = (me.get("in_play") or 0) + (opp.get("in_play") or 0)
        margin = abs((me.get("points") or 0) - (opp.get("points") or 0))
        remaining = (me.get("proj_remaining") or 0) + (opp.get("proj_remaining") or 0)
        if m.get("error"):
            score = 0
        elif live_players > 0:
            closeness = max(0.0, 1 - margin / max(remaining, 1.0))
            score = 50 + 25 * closeness + min(live_players, 10)
        elif (me.get("yet_to_play") or 0) + (opp.get("yet_to_play") or 0) > 0:
            score = 20 + max(0.0, 8 - margin / 5)      # undecided, nobody on the field yet
        else:
            score = 5                                   # done for the week
        feed.append({"kind": "matchup", "score": round(score, 1), "platform": m["platform"], "league_id": m["league_id"],
                     "live_players": live_players, "margin": round(margin, 1)})

    # 4. Conflicts — interesting while those players are on the field.
    conflicts = extras.get("conflicts") or []
    if conflicts:
        live_c = [c for c in conflicts if (c.get("game") or {}).get("state") == "in"]
        feed.append({"kind": "conflicts", "score": 45 if live_c else 12, "live": len(live_c)})

    # 5. Leaderboards — always there, never first.
    if (extras.get("top") or {}).get("mine") or (extras.get("top") or {}).get("opp"):
        feed.append({"kind": "top", "score": 15})

    feed.sort(key=lambda x: -x["score"])
    return feed, snapshot, events, stats_now


def build_live(uid: str, leagues: list[dict], season: int = 2026) -> dict:
    week = current_nfl_week()

    def one(lg: dict) -> dict | None:
        try:
            if lg["platform"] == "espn":
                tid = int(lg.get("team_id") or 0)
                if not tid:
                    return None
                return live_espn(lg["league_id"], week, tid, season, name=lg.get("name"))
            return live_sleeper(lg["league_id"], week, uid, season)
        except Exception as e:
            return {"platform": lg["platform"], "league_id": lg["league_id"], "league": lg.get("name"),
                    "week": week, "me": None, "opp": None, "scoreboard": [], "error": str(e)}

    def with_status(lg: dict) -> dict | None:
        r = one(lg)
        if r is not None:
            r["playoffs"] = playoff_status(uid, lg, season, week)
        return r

    with ThreadPoolExecutor(max_workers=6) as ex:
        everything = [r for r in ex.map(with_status, leagues) if r and (r.get("me") or r.get("error"))]
    # Leagues where the title is gone still come back (the page files them
    # under "out"), but they don't feed the cross-league exposure or the feed.
    results = [r for r in everything if (r.get("playoffs") or {}).get("alive", True)]
    out_results = [r for r in everything if not (r.get("playoffs") or {}).get("alive", True)]
    conn = get_connection()
    try:
        prefs = set(_cache_get(conn, median_pref_key(uid), 10**9) or [])
        for r in everything:
            key = f"{r['platform']}:{r['league_id']}"
            r["win_prob"] = win_prob(r.get("me"), r.get("opp"))
            r["median_on"] = key in prefs or bool(r.get("median_auto"))
            r["median"] = median_block(r.pop("_all_sides", []), r.get("me")) if r["median_on"] else None
        status = fetch_game_status(conn)
        extras = aggregate(results, status)
        prev, events, prev_stats = _load_events(conn, uid)
        now = datetime.now(timezone.utc).timestamp()
        live_stats = fetch_live_stats(season, week)
        feed, snapshot, events, stats_now = build_feed(results, status, extras, prev, events, now, prev_stats, live_stats)
        _cache_set(conn, f"live://state/{uid}", {"snap": snapshot, "events": events, "stats": stats_now})
    finally:
        conn.close()
    extras["feed"] = feed
    counts: dict[str, int] = {}
    seen_games = set()
    for ab, g in status.items():
        key = tuple(sorted([ab, g.get("opp") or ""]))
        if key in seen_games:
            continue
        seen_games.add(key)
        counts[g["state"]] = counts.get(g["state"], 0) + 1
    return {
        "week": week,
        "games": [{"state": k, "count": v} for k, v in counts.items()],
        "matchups": results + out_results,
        **extras,
        "updated": datetime.now(timezone.utc).isoformat(),
    }
