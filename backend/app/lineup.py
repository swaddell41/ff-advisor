"""
Start/sit engine: the user's CURRENT lineup vs the optimal one for this
NFL week. Methodology follows current start/sit best practice — a point
projection is the baseline, not the whole answer:

  * CONSENSUS projections — ESPN weekly (cached kona sheet, split-1 rows)
    blended with Sleeper's own weekly projections (public
    api.sleeper.app/projections). Two independent sources beat one; their
    disagreement is surfaced as an uncertainty signal.
  * VEGAS game environment — over/under and spread per game from ESPN's
    public scoreboard, turned into implied team totals (the strongest
    single predictor of weekly scoring environment).
  * CROWD — percentStarted from ESPN ownership (what managers actually do).
  * INJURY/AVAILABILITY — designations flagged; OUT/IR/etc zeroed by the
    projections themselves.

Both platforms expose the currently set lineup, so this is true start/sit:
Sleeper rosters carry `starters`; ESPN roster entries carry lineupSlotId
(bench 20, IR 21). The optimizer ranks by the blended projection; every
row carries the full signal set so close calls can be judged in context.
NFL week comes from Sleeper's public /v1/state/nfl.
"""

import logging
import requests

from app.redraft import _cache_get, _cache_set


from app.db import get_connection
from app.redraft import (
    ESPN_POS,
    ESPN_SLOT,
    SLOT_ELIGIBILITY,
    _slot_id,
    _dst_espn_id_by_abbrev,
    _espn_to_sleeper,
    _sleeper_to_espn,
    fetch_auction_values,
    optimal_lineup,
)

logger = logging.getLogger(__name__)

BAD_INJURY = {"OUT", "INJURY_RESERVE", "SUSPENSION", "DOUBTFUL"}
# Rosters hold the set lineup: a lineup change should show up on the next
# refresh, not an hour later (the ingestion cache default).
LIVE_ROSTER_TTL = 30


def fetch_vegas(conn, week: int) -> dict:
    """
    Team abbrev -> {opp, ou, spread, implied, kickoff} from ESPN's public
    scoreboard. spread is team-relative (negative = favored); implied is the
    team's implied point total: (over/under - spread) / 2. Cached 1h.
    """
    key = f"vegas://nfl/{week}"
    cached = _cache_get(conn, key, 3600)
    if cached is not None:
        return cached
    out: dict[str, dict] = {}
    try:
        resp = requests.get(
            "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard",
            timeout=15,
        )
        resp.raise_for_status()
        for ev in resp.json().get("events") or []:
            comp = (ev.get("competitions") or [{}])[0]
            comps = comp.get("competitors") or []
            if len(comps) != 2:
                continue
            abbrevs = {}
            for c in comps:
                ab = ((c.get("team") or {}).get("abbreviation") or "").upper()
                abbrevs[ab if ab != "WSH" else "WAS"] = c
            odds = (comp.get("odds") or [{}])[0]
            ou = odds.get("overUnder")
            details = str(odds.get("details") or "")  # e.g. "SEA -3"
            fav, spread = None, 0.0
            parts = details.split()
            if len(parts) == 2:
                fav = parts[0].upper()
                fav = "WAS" if fav == "WSH" else fav
                try:
                    spread = float(parts[1])
                except ValueError:
                    spread = 0.0
            names = list(abbrevs)
            for ab in names:
                other = names[1] if ab == names[0] else names[0]
                team_spread = spread if ab == fav else (-spread if fav else 0.0)
                implied = round((float(ou) - team_spread) / 2, 1) if ou else None
                out[ab] = {
                    "opp": other,
                    "ou": ou,
                    "spread": team_spread,
                    "implied": implied,
                    "kickoff": ev.get("date"),
                }
        if out:
            _cache_set(conn, key, out)
    except Exception:
        logger.warning("soft failure", exc_info=True)  # vegas is enrichment, never a blocker
    return out


def fetch_sleeper_projections(conn, season: int, week: int) -> dict:
    """sleeper player_id -> {ppr, half_ppr, std} weekly projection. Cached 6h."""
    key = f"sleeperproj://{season}/{week}"
    cached = _cache_get(conn, key, 6 * 3600)
    if cached is not None:
        return cached
    out: dict[str, dict] = {}
    try:
        resp = requests.get(
            f"https://api.sleeper.app/projections/nfl/{season}/{week}"
            "?season_type=regular"
            "&position[]=QB&position[]=RB&position[]=WR&position[]=TE&position[]=K&position[]=DEF",
            timeout=20,
        )
        resp.raise_for_status()
        for row in resp.json() or []:
            st = row.get("stats") or {}
            out[str(row.get("player_id"))] = {
                "ppr": round(float(st.get("pts_ppr") or 0), 1),
                "half_ppr": round(float(st.get("pts_half_ppr") or 0), 1),
                "std": round(float(st.get("pts_std") or 0), 1),
            }
        if out:
            _cache_set(conn, key, out)
    except Exception:
        logger.warning("soft failure", exc_info=True)  # second opinion only — ESPN weekly proj still stands alone
    return out


def blend(espn: float, sleeper: float | None) -> float:
    """Consensus value: mean of the sources that exist."""
    if sleeper is None:
        return round(espn, 1)
    return round((espn + sleeper) / 2, 1)


_WEEK_MEMO: dict[str, float | int] = {}


def current_nfl_week() -> int:
    """NFL week from Sleeper's public state, memoized an hour; on a network
    blip the last good value wins rather than silently rendering week 1."""
    import time as _t
    if "week" in _WEEK_MEMO and _t.time() - float(_WEEK_MEMO.get("at", 0)) <= 3600:
        return int(_WEEK_MEMO["week"])
    try:
        st = requests.get("https://api.sleeper.app/v1/state/nfl", timeout=10).json()
        wk = max(1, min(18, int(st.get("week") or 1)))
        _WEEK_MEMO.update(week=wk, at=_t.time())
        return wk
    except Exception:
        logger.warning("could not fetch NFL week; using last known", exc_info=True)
        return int(_WEEK_MEMO.get("week", 1))


def _healthy_wk(v: dict | None, espn_proj: float, slpr_proj: float | None) -> float:
    """What this player projects to in a week he's healthy: the best weekly
    projection on the sheet (ESPN zeroes the injured weeks but keeps the
    later ones), floored at this week's consensus. A player projected to
    nothing all season isn't coming back, and that's the right answer."""
    weeks = (v or {}).get("weeks") or {}
    best = max((float(x or 0) for x in weeks.values()), default=0.0)
    return round(max(best, blend(espn_proj, slpr_proj)), 1)


def _wk_proj(v: dict | None, week: int) -> float:
    if not v:
        return 0.0
    return float((v.get("weeks") or {}).get(str(week)) or 0.0)


# Display order for the optimal lineup: positional slots first, flexes after
# TE, then K/DEF — how lineups read on the platforms themselves.
SLOT_ORDER = ["QB", "RB", "WR", "TE", "WRRB_FLEX", "REC_FLEX", "FLEX", "SUPER_FLEX", "K", "DEF"]


def _now_key() -> str:
    """Now, in the same shape as ESPN's kickoff stamps ('2026-09-20T17:00Z'),
    so the two compare as plain strings."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def flex_late(starters: list[dict], now: str | None = None) -> list[dict]:
    """
    Same starters, better seats: the latest kickoffs go in the broadest slots.

    A late scratch is only survivable if the seat it empties accepts more than
    one position, so whenever two starters could legally trade seats and the
    one in the narrower seat kicks off later, they trade. Points are untouched.
    Players whose game has started (or has no kickoff: bye, unknown) stay put -
    the platforms lock them, so advice to move them is advice you can't take.
    """
    now = now or _now_key()
    rows = [dict(p) for p in starters]

    def breadth(p: dict) -> int:
        return len(SLOT_ELIGIBILITY.get(p.get("slot") or "", ()))

    def movable(p: dict) -> bool:
        return bool(p.get("kickoff")) and p["kickoff"] > now

    for _ in range(len(rows) * len(rows) + 1):   # each swap is strict progress; this is just a fuse
        swapped = False
        for a in rows:
            for b in rows:
                if (
                    breadth(a) < breadth(b)
                    and movable(a) and movable(b)
                    and a["kickoff"] > b["kickoff"]
                    and a["pos"] in SLOT_ELIGIBILITY.get(b["slot"], ())
                    and b["pos"] in SLOT_ELIGIBILITY.get(a["slot"], ())
                ):
                    a["slot"], b["slot"] = b["slot"], a["slot"]
                    swapped = True
        if not swapped:
            break
    return rows


def flex_tips(current: list[dict], now: str | None = None) -> list[dict]:
    """Seat swaps worth making in the lineup as it is SET right now: every
    seat whose occupant changes when flex_late is applied, reported from the
    broader seat's point of view."""
    seated = [p for p in current if p.get("slot") in SLOT_ELIGIBILITY]
    after = {p["name"]: p["slot"] for p in flex_late(seated, now)}
    tips, used = [], set()
    for p in seated:
        new = after[p["name"]]
        if new == p["slot"] or len(SLOT_ELIGIBILITY[new]) <= len(SLOT_ELIGIBILITY[p["slot"]]):
            continue   # only narrate the player moving INTO the broader seat
        # His partner vacated a seat of that kind - ideally straight into the
        # seat he left. Leagues with several FLEX seats need each partner once.
        leaving = [q for q in seated if q["slot"] == new and after[q["name"]] != new and q["name"] not in used]
        out = next((q for q in leaving if after[q["name"]] == p["slot"]), leaving[0] if leaving else None)
        if out:
            used.add(out["name"])
        tips.append({
            "slot": new,
            "move_in": p["name"], "move_in_pos": p["pos"], "move_in_kickoff": p.get("kickoff"),
            "from_slot": p["slot"],
            "move_out": out["name"] if out else None,
            "move_out_kickoff": out.get("kickoff") if out else None,
        })
    return tips


def _build_result(
    name: str, week: int, players: list[dict], current_names: set[str], slots: list[str],
    current_slots: dict[str, str] | None = None,
) -> dict:
    optimal, bench = optimal_lineup(players, slots)
    optimal = flex_late(optimal)
    optimal.sort(key=lambda p: (
        SLOT_ORDER.index(p["slot"]) if p["slot"] in SLOT_ORDER else len(SLOT_ORDER),
        -(p["aav"] or 0),
    ))
    optimal_names = {p["name"] for p in optimal}
    current = [p for p in players if p["name"] in current_names]
    current_total = round(sum(p["aav"] or 0 for p in current), 1)
    optimal_total = round(sum(p["aav"] or 0 for p in optimal), 1)
    return {
        "team": name,
        "week": week,
        "current_total": current_total,
        "optimal_total": optimal_total,
        "delta": round(optimal_total - current_total, 1),
        "start": sorted(
            [p for p in optimal if p["name"] not in current_names],
            key=lambda p: -(p["aav"] or 0),
        ),
        "sit": sorted(
            [p for p in current if p["name"] not in optimal_names],
            key=lambda p: -(p["aav"] or 0),
        ),
        "optimal": optimal,
        "bench": bench,
        "slots": slots,
        "flex_tips": flex_tips(
            [{**p, "slot": (current_slots or {}).get(p["name"])} for p in current]
        ),
        "flags": [
            {"name": p["name"], "why": (p.get("injury") or ("no projection" if not p["aav"] else ""))}
            for p in current
            if (p.get("injury") in BAD_INJURY) or not p["aav"]
        ],
    }


def sleeper_week_starters(client, league_id: str, week: int, roster: dict) -> list:
    """The lineup set for THIS week. It lives on the week's matchup entry;
    the roster's own `starters` list lags it (a lineup set for the coming
    week shows up there only later), so that is only the fallback."""
    try:
        for m in client.get_matchups(league_id, week, ttl=LIVE_ROSTER_TTL) or []:
            if m.get("roster_id") == roster.get("roster_id") and m.get("starters"):
                return list(m["starters"])
    except Exception:
        logger.warning("matchup starters unavailable; using roster starters", exc_info=True)
    return list(roster.get("starters") or [])


def lineup_sleeper(league_id: str, season: int, user_id: str, roster_id: int | None = None) -> dict:
    from app.ingestion.sleeper import SleeperClient

    conn = get_connection()
    try:
        week = current_nfl_week()
        values = fetch_auction_values(conn, season)
        xwalk = _sleeper_to_espn(conn)
        dst = _dst_espn_id_by_abbrev()
        client = SleeperClient(conn)
        league = client.get_league(league_id)
        rosters = client.get_league_rosters(league_id, ttl=LIVE_ROSTER_TTL)
        users = {u["user_id"]: u for u in client.get_league_users(league_id)}
        all_players = client.get_players_slim()

        mine = None
        for r in rosters:
            if roster_id is not None and r.get("roster_id") == roster_id:
                mine = r
                break
            if roster_id is None and str(r.get("owner_id")) == str(user_id):
                mine = r
                break
        if mine is None:
            raise ValueError("no roster for this user in that league (pass roster_id)")

        slots = [s for s in (league.get("roster_positions") or []) if s != "BN"]
        starter_ids = sleeper_week_starters(client, league_id, week, mine)
        starters = set(str(s) for s in starter_ids if s and s != "0")

        vegas = fetch_vegas(conn, week)
        sproj = fetch_sleeper_projections(conn, season, week)
        rec = float((league.get("scoring_settings") or {}).get("rec") or 0)
        skey = "ppr" if rec >= 1 else ("half_ppr" if rec >= 0.5 else "std")

        def prow(sid: str) -> dict:
            eid = xwalk.get(str(sid)) or dst.get(str(sid))
            v = values.get(eid) if eid else None
            meta = all_players.get(str(sid)) or {}
            pos = (v or {}).get("pos") or meta.get("position") or "?"
            pname = (v or {}).get("name") or (
                f"{meta.get('first_name', '')} {meta.get('last_name', '')}".strip() or str(sid)
            )
            team = (v or {}).get("team") or (meta.get("team") or "")
            sp = sproj.get(str(sid))
            espn_proj = _wk_proj(v, week)
            slpr_proj = sp.get(skey) if sp else None
            return {
                "name": pname,
                "pos": "DST" if pos == "DEF" else pos,
                "aav": blend(espn_proj, slpr_proj),
                "espn_proj": espn_proj,
                "slpr_proj": slpr_proj,
                "start_pct": (v or {}).get("start_pct"),
                "team": team,
                "injury": (v or {}).get("injury") or (meta.get("injury_status") or ""),
                "season": (v or {}).get("proj"),
                "healthy_wk": _healthy_wk(v, espn_proj, slpr_proj),
                **(vegas.get(team) or {}),
            }

        players = [prow(sid) for sid in (mine.get("players") or [])]
        current_names = {prow(sid)["name"] for sid in starters}
        # Sleeper's `starters` is index-aligned with the non-bench roster_positions.
        current_slots = {
            prow(str(sid))["name"]: slot
            for slot, sid in zip(slots, starter_ids)
            if sid and str(sid) != "0"
        }
        u = users.get(mine.get("owner_id") or "", {})
        tname = (u.get("metadata") or {}).get("team_name") or u.get("display_name") or "My team"
        out = _build_result(tname, week, players, current_names, slots, current_slots)
        out["league"] = league.get("name")
        return out
    finally:
        conn.close()


def lineup_espn(league_id: str, season: int, team_id: int) -> dict:
    from app.api.espn import espn_slots, fetch_espn_league

    conn = get_connection()
    try:
        week = current_nfl_week()
        values = fetch_auction_values(conn, season)
        data = fetch_espn_league(league_id, season, "view=mSettings&view=mTeam&view=mRoster")
        settings = data.get("settings") or {}
        slots = espn_slots(settings)

        team = next((t for t in data.get("teams") or [] if t.get("id") == team_id), None)
        if team is None:
            raise ValueError(f"team {team_id} not in league")

        vegas = fetch_vegas(conn, week)
        sproj = fetch_sleeper_projections(conn, season, week)
        espn_to_sleeper = _espn_to_sleeper(conn)

        players, current_names, current_slots = [], set(), {}
        for entry in ((team.get("roster") or {}).get("entries")) or []:
            p = (entry.get("playerPoolEntry") or {}).get("player") or {}
            eid = str(p.get("id"))
            v = values.get(eid)
            tm = (v or {}).get("team") or ""
            sp = sproj.get(espn_to_sleeper.get(eid) or "")
            espn_proj = _wk_proj(v, week)
            # ESPN leagues get the PPR sheet as the second opinion; ESPN's own
            # projection already matches the league's real scoring.
            slpr_proj = sp.get("ppr") if sp else None
            row = {
                "name": p.get("fullName") or eid,
                "pos": (v or {}).get("pos") or ESPN_POS.get(p.get("defaultPositionId"), "?"),
                "aav": blend(espn_proj, slpr_proj),
                "espn_proj": espn_proj,
                "slpr_proj": slpr_proj,
                "start_pct": (v or {}).get("start_pct"),
                "team": tm,
                "injury": (v or {}).get("injury") or p.get("injuryStatus") or "",
                "season": (v or {}).get("proj"),
                "healthy_wk": _healthy_wk(v, espn_proj, slpr_proj),
                **(vegas.get(tm) or {}),
            }
            players.append(row)
            if _slot_id(entry) in ESPN_SLOT:
                current_names.add(row["name"])
                current_slots[row["name"]] = ESPN_SLOT[_slot_id(entry)]
        tname = team.get("name") or f"Team {team_id}"
        out = _build_result(tname, week, players, current_names, slots, current_slots)
        out["league"] = settings.get("name") or "ESPN League"
        return out
    finally:
        conn.close()
