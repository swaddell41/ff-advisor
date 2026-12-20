"""
Playoff status per league: am I still alive to win the title?

Consolation and toilet-bowl games don't count — once a team drops out of
the winners bracket (or never made it), the league is "out" and the views
push it aside.

    {"phase": "regular" | "playoffs" | "done",
     "alive": bool,          # still able to win the championship
     "label": str}           # short tag for the UI

Before the playoffs start every league is alive. When the data can't
settle it (bracket not published yet), we stay alive rather than hide a
league that matters.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)

BRACKET_TTL = 15 * 60

ALIVE_REGULAR = {"phase": "regular", "alive": True, "label": "Regular season"}


def sleeper_status(bracket: list[dict] | None, me: int, week: int, playoff_week_start: int,
                   league_status: str | None = None) -> dict:
    """From Sleeper's /winners_bracket. Byes show up as a direct t1/t2 in round 2;
    a loss in any winners-bracket game (incl. the 3rd/5th-place games it
    feeds) means the title is gone."""
    in_playoffs = week >= playoff_week_start or league_status == "complete"
    if not in_playoffs:
        return dict(ALIVE_REGULAR)
    games = [g for g in (bracket or []) if isinstance(g, dict)]
    if not games:
        return {"phase": "playoffs", "alive": True, "label": "Playoffs"}
    final = next((g for g in games if g.get("p") == 1), None)
    if final and final.get("w") is not None:
        if final["w"] == me:
            return {"phase": "done", "alive": False, "label": "Champion"}
        return {"phase": "done", "alive": False, "label": "Season over"}
    seeded = any(me in (g.get("t1"), g.get("t2")) for g in games)
    if not seeded:
        return {"phase": "playoffs", "alive": False, "label": "Missed playoffs"}
    if any(g.get("l") == me for g in games):
        return {"phase": "playoffs", "alive": False, "label": "Eliminated"}
    return {"phase": "playoffs", "alive": True, "label": "Alive in playoffs"}


def espn_status(data: dict, team_id: int, week: int) -> dict:
    """From an ESPN league payload with mSettings + mTeam + mMatchupScore.
    Schedule rows carry playoffTierType: WINNERS_BRACKET is the title path;
    the *_CONSOLATION_LADDER tiers don't count."""
    ss = ((data.get("settings") or {}).get("scheduleSettings") or {})
    reg_end = int(ss.get("matchupPeriodCount") or 14)
    period = int(((data.get("status") or {}).get("currentMatchupPeriod")) or week)
    sched = data.get("schedule") or []

    def side(m: dict) -> str | None:
        for k in ("home", "away"):
            if (m.get(k) or {}).get("teamId") == team_id:
                return k.upper()
        return None

    if period <= reg_end:
        return dict(ALIVE_REGULAR)
    winners = [m for m in sched if m.get("playoffTierType") == "WINNERS_BRACKET"]
    final_period = max((int(m.get("matchupPeriodId") or 0) for m in winners), default=0)
    finals = [m for m in winners if int(m.get("matchupPeriodId") or 0) == final_period]
    if finals and all(m.get("winner") not in (None, "UNDECIDED") for m in finals) and period >= final_period:
        champ = any(side(m) and side(m) == m.get("winner") for m in finals)
        return {"phase": "done", "alive": False, "label": "Champion" if champ else "Season over"}
    for m in winners:
        s = side(m)
        if s and m.get("winner") not in (None, "UNDECIDED", "TIE") and m["winner"] != s:
            return {"phase": "playoffs", "alive": False, "label": "Eliminated"}
    # Playing a non-title playoff game this period → out.
    for m in sched:
        tier = m.get("playoffTierType")
        if tier and tier not in ("NONE", "WINNERS_BRACKET") and side(m):
            return {"phase": "playoffs", "alive": False, "label": "Eliminated"}
    team = next((t for t in data.get("teams") or [] if t.get("id") == team_id), None)
    seed = (team or {}).get("playoffSeed")
    n = int(ss.get("playoffTeamCount") or 0)
    if seed and n and int(seed) > n:
        return {"phase": "playoffs", "alive": False, "label": "Missed playoffs"}
    return {"phase": "playoffs", "alive": True, "label": "Alive in playoffs"}


def status_sleeper(league_id: str, uid: str, week: int | None = None) -> dict:
    from app.db import get_connection
    from app.ingestion.sleeper import SleeperClient
    from app.lineup import current_nfl_week

    conn = get_connection()
    try:
        client = SleeperClient(conn)
        week = week or current_nfl_week()
        league = client.get_league(league_id)
        s = league.get("settings") or {}
        start = int(s.get("playoff_week_start") or 15)
        if week < start and league.get("status") != "complete":
            return dict(ALIVE_REGULAR)
        rosters = client.get_league_rosters(league_id, ttl=BRACKET_TTL)
        mine = next((r for r in rosters if str(r.get("owner_id")) == str(uid)
                     or str(uid) in [str(x) for x in (r.get("co_owners") or [])]), None)
        if not mine:
            return dict(ALIVE_REGULAR)
        bracket = client._get(f"/v1/league/{league_id}/winners_bracket", ttl=BRACKET_TTL)
        return sleeper_status(bracket, mine["roster_id"], week, start, league.get("status"))
    finally:
        conn.close()


def status_espn(league_id: str, season: int, team_id: int, week: int | None = None) -> dict:
    from app.api.espn import fetch_espn_league
    from app.lineup import current_nfl_week

    data = fetch_espn_league(league_id, season, "view=mSettings&view=mTeam&view=mMatchupScore")
    return espn_status(data, team_id, week or current_nfl_week())


def status_for(uid: str, lg: dict, season: int, week: int | None = None) -> dict:
    """Never raises: an unknown status keeps the league visible."""
    try:
        if lg.get("platform") == "espn":
            tid = int(lg.get("team_id") or 0)
            return status_espn(lg["league_id"], season, tid, week) if tid else dict(ALIVE_REGULAR)
        return status_sleeper(lg["league_id"], uid, week)
    except Exception:
        logger.warning("playoff status failed for %s", lg.get("league_id"), exc_info=True)
        return {"phase": "unknown", "alive": True, "label": ""}


def status_map(uid: str, leagues: list[dict], season: int) -> dict[str, dict]:
    from app.lineup import current_nfl_week

    week = current_nfl_week()
    with ThreadPoolExecutor(max_workers=6) as ex:
        out = list(ex.map(lambda lg: status_for(uid, lg, season, week), leagues))
    return {f"{lg['platform']}:{lg['league_id']}": s for lg, s in zip(leagues, out)}
