"""
Play-by-play for the Live "Just happened" feed.

ESPN's core API lists every play of a game with a stable id, the real
time it happened (wallclock) and the ESPN ids of the players involved.
The feed is built from those plays — the last 20 minutes by wallclock —
matched to starters and priced with each league's own scoring. Nothing
is remembered between polls, so a deploy, a league leaving the feed or a
finished game can't invent a play, and a play ESPN reverses just drops.

parse_play() turns one raw play into per-athlete stat lines plus the
defense's line; points() prices a stat line under a league's scoring.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests

logger = logging.getLogger(__name__)

CORE = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl"
WINDOW = 20 * 60            # seconds of plays the feed shows
LIVE_TTL = 20               # re-pull an in-progress game's plays this often
FINAL_TTL = 15 * 60         # a finished game's plays barely change
MIN_POINTS = 2.0            # smaller plays stay out unless they score / turn over

_YARDS = re.compile(r"for (-?\d+) yards?|for no gain")
_FG = re.compile(r"(\d+) yard field goal")
_ATHLETE = re.compile(r"/athletes/(-?\d+)")
_TEAM = re.compile(r"/teams/(\d+)")

# Standard scoring, used when a league's settings can't be read.
DEFAULT_SCORING = {
    "pass_yd": 0.04, "pass_td": 4, "pass_int": -1, "pass_2pt": 2,
    "rush_yd": 0.1, "rush_td": 6, "rush_2pt": 2,
    "rec": 0.0, "rec_yd": 0.1, "rec_td": 6, "rec_2pt": 2,
    "fum_lost": -2, "xpm": 1,
    "fgm_0_19": 3, "fgm_20_29": 3, "fgm_30_39": 3, "fgm_40_49": 4, "fgm_50p": 5,
    "sack": 1, "int": 2, "fum_rec": 2, "def_td": 6,
}

# ESPN scoringItems statId -> our stat key.
ESPN_STAT = {
    3: "pass_yd", 4: "pass_td", 19: "pass_2pt", 20: "pass_int",
    24: "rush_yd", 25: "rush_td", 26: "rush_2pt",
    42: "rec_yd", 43: "rec_td", 44: "rec_2pt", 53: "rec",
    72: "fum_lost", 86: "xpm",
    99: "sack", 95: "int", 96: "fum_rec",
}
# ESPN field goals by distance: 80 = under 40, 77 = 40-49, 74 = 50+.
ESPN_FG = {80: ("fgm_0_19", "fgm_20_29", "fgm_30_39"), 77: ("fgm_40_49",), 74: ("fgm_50p",)}

TURNOVER_TYPES = ("Fumble Recovery (Opponent)", "Sack Opp Fumble Recovery", "Fumble Return Touchdown")


def _ids(play: dict, role: str) -> list[str]:
    out: list[str] = []
    for p in play.get("participants") or []:
        if p.get("type") == role:
            m = _ATHLETE.search(((p.get("athlete") or {}).get("$ref")) or "")
            if m and m.group(1) not in out:
                out.append(m.group(1))
    return out


def _yards(text: str) -> int:
    m = _YARDS.search(text)
    return int(m.group(1)) if m and m.group(1) is not None else 0


def _ts(wallclock: str | None) -> float | None:
    if not wallclock:
        return None
    try:
        return datetime.fromisoformat(wallclock.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _add(book: dict, who: str, stat: str, v: float = 1) -> None:
    line = book.setdefault(who, {})
    line[stat] = line.get(stat, 0) + v


def parse_play(play: dict, teams: tuple[str, str]) -> dict | None:
    """One raw core-API play → {id, ts, text, offense, defense, stats{athlete: line},
    def{line}, scoring, turnover}. None for plays that don't count (No Play,
    nullified) or carry no fantasy stats. `teams` is the game's two ESPN team ids."""
    text = play.get("text") or ""
    ptype = (play.get("type") or {}).get("text") or ""
    if "No Play" in text or "NULLIFIED" in text:
        return None
    ts = _ts(play.get("wallclock"))
    if ts is None:
        return None
    m = _TEAM.search(((play.get("start") or {}).get("team") or play.get("team") or {}).get("$ref") or "")
    offense = m.group(1) if m else ""
    defense = next((t for t in teams if t and t != offense), "") if offense else ""

    stats: dict[str, dict] = {}
    dline: dict[str, float] = {}
    low = text.lower()
    scorers = set(_ids(play, "scorer"))
    td = "TOUCHDOWN" in text and bool(play.get("scoringPlay"))
    y = _yards(text)

    passer, receiver, rusher = _ids(play, "passer"), _ids(play, "receiver"), _ids(play, "rusher")
    intercepted = "INTERCEPTED" in text
    sack = ptype.startswith("Sack")
    if passer and receiver and " pass " in f" {low} " and "incomplete" not in low and not intercepted and not sack:
        _add(stats, passer[0], "pass_yd", y)
        _add(stats, receiver[0], "rec")
        _add(stats, receiver[0], "rec_yd", y)
        if td and receiver[0] in scorers:
            _add(stats, passer[0], "pass_td")
            _add(stats, receiver[0], "rec_td")
    elif rusher and not sack and ptype not in ("Kickoff", "Punt"):
        _add(stats, rusher[0], "rush_yd", y)
        if td and rusher[0] in scorers:
            _add(stats, rusher[0], "rush_td")

    if intercepted and passer:
        _add(stats, passer[0], "pass_int")
        dline["int"] = 1
    if ptype in TURNOVER_TYPES:
        for f in _ids(play, "fumbler")[:1]:
            _add(stats, f, "fum_lost")
        dline["fum_rec"] = 1
    if sack:
        dline["sack"] = 1
    if td and ("Return" in ptype or "Blocked" in ptype) and defense:
        dline["def_td"] = 1

    if ptype == "Field Goal Good":
        fg = _FG.search(text)
        for k in _ids(play, "kicker")[:1]:
            _add(stats, k, "fg", int(fg.group(1)) if fg else 30)
    if "extra point is GOOD" in text:
        for k in (_ids(play, "kicker") or _ids(play, "patScorer"))[:1]:
            _add(stats, k, "xpm")
    if "ATTEMPT SUCCEEDS" in text:
        pp, pr, ps = _ids(play, "patPasser"), _ids(play, "patRusher"), _ids(play, "patScorer")
        if pp:
            _add(stats, pp[0], "pass_2pt")
            for s in ps:
                if s != pp[0]:
                    _add(stats, s, "rec_2pt")
        elif pr or ps:
            _add(stats, (pr or ps)[0], "rush_2pt")

    if not stats and not dline:
        return None
    clock = ((play.get("clock") or {}).get("displayValue")) or ""
    period = int(((play.get("period") or {}).get("number")) or 0)
    return {
        "id": str(play.get("id") or ""), "ts": ts, "text": text.strip(), "type": ptype,
        "clock": clock, "period": period, "offense": offense, "defense": defense,
        "stats": stats, "def": dline, "scoring": bool(play.get("scoringPlay")),
        "turnover": intercepted or ptype in TURNOVER_TYPES,
    }


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def sleeper_scoring(settings: dict | None) -> dict:
    """Sleeper's scoring_settings already uses our stat names; missing = 0."""
    if not settings:
        return dict(DEFAULT_SCORING)
    out = {k: float(settings.get(k) or 0) for k in DEFAULT_SCORING}
    for k in ("bonus_rec_te", "bonus_rec_rb", "bonus_rec_wr", "fgm_50_59", "fgm_60p", "fgm_yds"):
        if settings.get(k):
            out[k] = float(settings[k])
    return out


def espn_scoring(settings: dict | None) -> dict:
    """From ESPN settings.scoringSettings.scoringItems (statId → points)."""
    items = ((settings or {}).get("scoringSettings") or {}).get("scoringItems") or []
    if not items:
        return dict(DEFAULT_SCORING)
    out = {k: 0.0 for k in DEFAULT_SCORING}
    for it in items:
        sid, pts = int(it.get("statId", -1)), float(it.get("points") or 0)
        if sid in ESPN_STAT:
            out[ESPN_STAT[sid]] = pts
        for k in ESPN_FG.get(sid, ()):
            out[k] = pts
    # ESPN scores a defensive TD under several return-type ids; use the default.
    out["def_td"] = DEFAULT_SCORING["def_td"]
    return out


def _fg_points(dist: int, sc: dict) -> float:
    if dist >= 60 and "fgm_60p" in sc:
        base = sc["fgm_60p"]
    elif dist >= 50:
        base = sc.get("fgm_50_59", sc.get("fgm_50p", 0))
    elif dist >= 40:
        base = sc.get("fgm_40_49", 0)
    elif dist >= 30:
        base = sc.get("fgm_30_39", 0)
    elif dist >= 20:
        base = sc.get("fgm_20_29", 0)
    else:
        base = sc.get("fgm_0_19", 0)
    return base + sc.get("fgm_yds", 0) * dist


def points(line: dict, sc: dict, pos: str = "") -> float:
    total = 0.0
    for stat, v in line.items():
        if stat == "fg":
            total += _fg_points(int(v), sc)
        else:
            total += sc.get(stat, 0) * v
    if line.get("rec"):
        bonus = {"TE": "bonus_rec_te", "RB": "bonus_rec_rb", "WR": "bonus_rec_wr"}.get(pos)
        if bonus:
            total += sc.get(bonus, 0) * line["rec"]
    return round(total, 2)


def describe(line: dict) -> str:
    """'TD catch · 11-yd catch' style summary of one player's share of a play."""
    bits = []
    if line.get("rec_td"):
        bits.append("TD catch")
    elif line.get("rec"):
        bits.append(f"{int(line.get('rec_yd', 0))}-yd catch")
    if line.get("pass_td"):
        bits.append("TD pass")
    elif line.get("pass_yd") and not line.get("rec"):
        bits.append(f"{int(line['pass_yd'])}-yd completion")
    if line.get("rush_td"):
        bits.append("TD run")
    elif "rush_yd" in line:
        bits.append(f"{int(line['rush_yd'])}-yd run")
    if line.get("pass_int"):
        bits.append("INT thrown")
    if line.get("fum_lost"):
        bits.append("fumble lost")
    if line.get("fg"):
        bits.append(f"{int(line['fg'])}-yd FG")
    if line.get("xpm"):
        bits.append("XP")
    if line.get("pass_2pt") or line.get("rush_2pt") or line.get("rec_2pt"):
        bits.append("2-pt conversion")
    if line.get("def_td"):
        bits.append("defensive TD")
    if line.get("int"):
        bits.append("interception")
    if line.get("fum_rec"):
        bits.append("fumble recovery")
    if line.get("sack"):
        bits.append("sack")
    return " · ".join(bits)


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------

def fetch_game_plays(event_id: str, teams: tuple[str, str], final: bool, now: float) -> list[dict]:
    """Parsed plays from the last WINDOW of one game, cached per game. Opens
    its own connection: it runs on a worker thread."""
    from app.db import get_connection

    conn = get_connection()
    try:
        return _game_plays(conn, event_id, teams, final, now)
    finally:
        conn.close()


def _game_plays(conn, event_id: str, teams: tuple[str, str], final: bool, now: float) -> list[dict]:
    from app.redraft import _cache_get, _cache_set

    key = f"plays://{event_id}"
    hit = _cache_get(conn, key, FINAL_TTL if final else LIVE_TTL)
    if hit is None:
        url = f"{CORE}/events/{event_id}/competitions/{event_id}/plays?limit=500"
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        parsed = []
        for raw in resp.json().get("items") or []:
            p = parse_play(raw, teams)
            if p and p["ts"] >= now - 2 * WINDOW:
                parsed.append(p)
        _cache_set(conn, key, parsed)
        hit = parsed
    return [p for p in hit if p["ts"] >= now - WINDOW]


def recent_plays(status: dict, teams_needed: set[str], now: float) -> list[dict]:
    """Plays from the last WINDOW in every game one of `teams_needed` is in
    (team abbrevs). Games come from the scoreboard status; finished games
    that kicked off more than 5 hours ago can't have recent plays and are
    skipped without a request."""
    games: dict[str, tuple[tuple[str, str], bool]] = {}
    for ab, g in status.items():
        if ab not in teams_needed or not g.get("event_id"):
            continue
        if g.get("state") == "pre":
            continue
        if g.get("state") == "post":
            kick = _ts(g.get("kickoff"))
            if kick is None or now - kick > 5 * 3600:
                continue
        opp = status.get(g.get("opp") or "") or {}
        games[g["event_id"]] = ((str(g.get("team_id") or ""), str(opp.get("team_id") or "")), g.get("state") == "post")

    def one(item):
        eid, (teams, final) = item
        try:
            return fetch_game_plays(eid, teams, final, now)
        except Exception:
            logger.warning("plays fetch failed for %s", eid, exc_info=True)
            return []

    with ThreadPoolExecutor(max_workers=8) as ex:
        out = [p for chunk in ex.map(one, games.items()) for p in chunk]
    out.sort(key=lambda p: -p["ts"])
    return out


# ---------------------------------------------------------------------------
# Matching plays to starters
# ---------------------------------------------------------------------------

def feed_items(plays: list[dict], results: list[dict], team_ids: dict[str, str], now: float) -> list[dict]:
    """One feed item per (play, starter of mine or an opponent's), priced in
    every league that starter matters in. `team_ids`: abbrev → ESPN team id
    (for team defenses). Items below MIN_POINTS drop unless they score or
    are a turnover."""
    # who: ESPN athlete id or "DST:<team id>" → list of (league result, side, starter)
    index: dict[str, list[tuple[dict, str, dict]]] = {}
    for r in results:
        for side_key, side in (("mine", r.get("me")), ("opp", r.get("opp"))):
            for st in (side or {}).get("starters") or []:
                if st.get("pos") == "DST":
                    tid = team_ids.get(st.get("team") or "")
                    who = f"DST:{tid}" if tid else None
                else:
                    who = st.get("eid")
                if who:
                    index.setdefault(str(who), []).append((r, side_key, st))

    items = []
    for p in plays:
        lines = dict(p["stats"])
        if p["def"] and p["defense"]:
            lines[f"DST:{p['defense']}"] = p["def"]
        for who, line in lines.items():
            hits = index.get(who)
            if not hits:
                continue
            by_league, mine, opp = [], [], []
            st0 = hits[0][2]
            for r, side_key, st in hits:
                pts = points(line, r.get("scoring") or DEFAULT_SCORING, st.get("pos") or "")
                lg = r.get("league") or ""
                by_league.append({"league": lg, "side": side_key, "pts": pts})
                (mine if side_key == "mine" else opp).append(lg)
            delta = max((b["pts"] for b in by_league), key=abs)
            big = p["scoring"] or p["turnover"] or any(k in line for k in ("def_td", "fum_rec", "int"))
            if abs(delta) < MIN_POINTS and not big:
                continue
            items.append({
                "key": f"{p['id']}|{who}", "name": st0.get("name"), "pos": st0.get("pos"), "team": st0.get("team"),
                "delta": round(delta, 1), "points": float(st0.get("points") or 0), "game": st0.get("game"),
                "why": describe(line), "play": p["text"], "mine": mine, "opp": opp,
                "by_league": by_league, "ts": p["ts"],
                "when": f"Q{p['period']} {p['clock']}".strip() if p.get("period") else "",
            })
    return items
