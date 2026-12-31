"""
Rookie draft planner: a consensus big board for the next rookie class, where
I pick in each of my dynasty leagues, and who to target at each of those picks.

Board
  boards/rookies_<season>.csv is a consensus of public rookie rankings
  (superflex and 1QB). Players with a consensus rank come first in that
  order; the rest follow by their average rank. The 1QB board ranks from the
  1QB consensus, then falls back to the superflex order with QBs pushed down.
  Each league uses the board that matches its lineup (SUPER_FLEX slot or two
  QB slots = superflex).

Pick slots (per league, from Sleeper)
  1. If Sleeper already has the rookie draft with an order set
     (slot_to_roster_id, or draft_order by user), that order is used: "set".
  2. Otherwise the order is projected as reverse finish: winners-bracket
     placements once the playoffs are decided, everyone else by record then
     points for, worst team picking first. "final" when the title game is
     decided, "projected" while it's still being played or before.
  Leagues that order non-playoff teams by max PF or by lottery will differ
  from the projection until the commissioner sets the order in Sleeper.
  Ownership comes from /traded_picks for the draft season: the pick of
  original roster X in round R belongs to X unless a traded-pick row says
  otherwise.

Targets
  Each prospect's draft position is modeled as Normal(rank, sd) with
  sd = 1.5 + 0.12 * rank + 0.5 * spread, where spread is how far apart the
  source boards have him (single-source players get a spread of 0.3 * rank).
  P(available at overall pick N) = P(position >= N). At each of my picks the
  targets are the best-ranked players with P >= TARGET_MIN_P, nudged up or
  down by my positional need in that league (need_score from roster values,
  +/- NEED_WEIGHT of his rank at most). My earlier picks' first choice is
  taken out of the pool for my later picks. Once the draft starts, drafted
  players drop off and ranks are re-based on who's left.
"""

from __future__ import annotations

import csv
import logging
import math
import re
from functools import lru_cache
from pathlib import Path
from sqlite3 import Connection

logger = logging.getLogger(__name__)

BOARD_DIR = Path(__file__).parent / "boards"
DEFAULT_SEASON = 2027
DEFAULT_ROUNDS = 4

TARGET_MIN_P = 0.35   # "likely there" floor for a target
FALLER_MIN_P = 0.12   # long shots worth watching for
NEED_WEIGHT = 0.3     # max share of a player's rank that positional need can move
NEED_CLIP = 0.5


# ---------------------------------------------------------------------------
# Board
# ---------------------------------------------------------------------------

def player_key(name: str) -> str:
    """Same key the consensus build uses, so Sleeper names join to the board."""
    n = name.lower().replace(" jr.", "").replace(" jr", "").replace(" sr.", "")
    n = n.replace(" iii", "").replace(" ii", "").replace(" iv", "")
    return re.sub(r"[^a-z0-9]", "", n)


def _num(v: str | None) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except ValueError:
        return None


BOARD_SUMMARY_COLS = {
    "sf_consensus_rank", "sf_avg", "sf_median", "sf_best", "sf_worst", "sf_spread", "sf_sources",
    "sf_unranked_by", "q_consensus_rank", "q_avg", "q_sources",
}


@lru_cache(maxsize=4)
def load_board(season: int = DEFAULT_SEASON) -> list[dict]:
    """Every prospect with a superflex board rank (sf_rank) and a 1QB board rank (q_rank)."""
    path = BOARD_DIR / f"rookies_{season}.csv"
    if not path.exists():
        return []
    with path.open(newline="") as f:
        raw = list(csv.DictReader(f))

    rows = []
    for r in raw:
        rows.append({
            "player": r["player"],
            "pos": r["pos"],
            "school": r["school"],
            "key": r.get("player_key") or player_key(r["player"]),
            "sf_consensus": _num(r.get("sf_consensus_rank")),
            "sf_avg": _num(r.get("sf_avg")),
            "sf_best": _num(r.get("sf_best")),
            "sf_worst": _num(r.get("sf_worst")),
            "spread": _num(r.get("sf_spread")),
            "sf_sources": int(_num(r.get("sf_sources")) or 0),
            "q_consensus": _num(r.get("q_consensus_rank")),
            "q_avg": _num(r.get("q_avg")),
            "q_sources": int(_num(r.get("q_sources")) or 0),
            # Each public board's rank (sf_<board> / q_<board> columns), for the profile card.
            "src": {
                k: int(v) for k, v in ((k, _num(r.get(k))) for k in r)
                if (k.startswith("sf_") or k.startswith("q_")) and k not in BOARD_SUMMARY_COLS and v is not None
            },
        })

    big = 10_000.0
    sf_order = sorted(
        rows, key=lambda r: (r["sf_consensus"] or big, r["sf_avg"] or big, r["q_avg"] or big)
    )
    for i, r in enumerate(sf_order, 1):
        r["sf_rank"] = i

    def q_sort(r: dict):
        if r["q_consensus"] is not None:
            return (0, r["q_consensus"], 0)
        # No 1QB rank: after the ranked group, QBs below everyone else.
        return (1 if r["pos"] != "QB" else 2, r["sf_rank"], 0)

    for i, r in enumerate(sorted(rows, key=q_sort), 1):
        r["q_rank"] = i

    return sf_order


def board_for(fmt: str, season: int = DEFAULT_SEASON) -> list[dict]:
    """Board rows in draft order for 'sf' or '1qb', each with 'rank' set."""
    key = "sf_rank" if fmt == "sf" else "q_rank"
    out = []
    for r in sorted(load_board(season), key=lambda r: r[key]):
        out.append({**r, "rank": r[key]})
    return out


# ---------------------------------------------------------------------------
# League settings
# ---------------------------------------------------------------------------

def league_format(league: dict) -> str:
    positions = league.get("roster_positions") or []
    if "SUPER_FLEX" in positions or positions.count("QB") >= 2:
        return "sf"
    return "1qb"


def _owns(roster: dict, uid: str) -> bool:
    return str(roster.get("owner_id")) == str(uid) or str(uid) in [
        str(x) for x in (roster.get("co_owners") or [])
    ]


def _record_key(roster: dict) -> tuple:
    s = roster.get("settings") or {}
    pf = float(s.get("fpts") or 0) + float(s.get("fpts_decimal") or 0) / 100
    games = int(s.get("wins") or 0) + int(s.get("losses") or 0) + int(s.get("ties") or 0)
    win_pct = (int(s.get("wins") or 0) + 0.5 * int(s.get("ties") or 0)) / games if games else 0
    return (win_pct, pf)


def finish_order(rosters: list[dict], bracket: list[dict] | None) -> tuple[list[int], bool]:
    """
    Roster ids from champion to last place, and whether the title is decided.

    Placed teams (title game, 3rd/5th-place games) come first in place
    order; other bracket teams next (a later-round exit ranks higher, then
    record); non-playoff teams last by record then points for.
    """
    by_id = {r["roster_id"]: r for r in rosters}
    games = [g for g in (bracket or []) if isinstance(g, dict)]
    placed: dict[int, int] = {}
    for g in games:
        p = g.get("p")
        if p and g.get("w") is not None and g.get("l") is not None:
            placed[g["w"]] = p
            placed[g["l"]] = p + 1
    final = next((g for g in games if g.get("p") == 1), None)
    decided = bool(final and final.get("w") is not None)

    in_bracket: dict[int, int] = {}  # roster → furthest round reached
    for g in games:
        for t in (g.get("t1"), g.get("t2")):
            if isinstance(t, int):
                in_bracket[t] = max(in_bracket.get(t, 0), int(g.get("r") or 0))

    def key(rid: int):
        rec = _record_key(by_id.get(rid, {}))
        if rid in placed:
            return (0, placed[rid], 0, 0)
        if rid in in_bracket:
            return (1, -in_bracket[rid], -rec[0], -rec[1])
        return (2, 0, -rec[0], -rec[1])

    ids = sorted(by_id, key=key)
    return ids, decided


def _find_draft(drafts: list[dict], season: int) -> dict | None:
    for d in drafts or []:
        if str(d.get("season")) == str(season):
            return d
    return None


def draft_slots(
    rosters: list[dict],
    draft: dict | None,
    bracket: list[dict] | None,
    standings: list[dict] | None = None,
) -> tuple[dict[int, int], str]:
    """
    slot → original roster_id, plus the basis: 'set' | 'final' | 'projected'.
    `standings` are the rosters of the season that just ended (same roster
    ids), used for the projection; defaults to `rosters`.
    """
    if draft:
        s2r = draft.get("slot_to_roster_id") or {}
        if s2r:
            return {int(k): int(v) for k, v in s2r.items() if v is not None}, "set"
        order = draft.get("draft_order") or {}
        if order:
            uid_to_roster = {}
            for r in rosters:
                if r.get("owner_id") is not None:
                    uid_to_roster[str(r["owner_id"])] = r["roster_id"]
            slots = {int(slot): uid_to_roster[str(u)] for u, slot in order.items()
                     if str(u) in uid_to_roster}
            if len(slots) == len(rosters):
                return slots, "set"

    ids, decided = finish_order(standings or rosters, bracket)
    # Worst finisher picks first.
    return {i + 1: rid for i, rid in enumerate(reversed(ids))}, ("final" if decided else "projected")


def overall_pick(rnd: int, slot: int, teams: int, snake: bool) -> int:
    s = (teams + 1 - slot) if (snake and rnd % 2 == 0) else slot
    return (rnd - 1) * teams + s


def pick_owners(
    slots: dict[int, int],
    n_rounds: int,
    traded: list[dict],
    season: int,
    snake: bool = False,
) -> list[dict]:
    """Every pick of the draft with its original and current owner (roster ids)."""
    teams = len(slots)
    moved: dict[tuple[int, int], int] = {}
    for p in traded or []:
        if str(p.get("season")) != str(season):
            continue
        try:
            moved[(int(p["round"]), int(p["roster_id"]))] = int(p["owner_id"])
        except (KeyError, TypeError, ValueError):
            continue

    picks = []
    for rnd in range(1, n_rounds + 1):
        for slot, orig in slots.items():
            picks.append({
                "round": rnd,
                "slot": (teams + 1 - slot) if (snake and rnd % 2 == 0) else slot,
                "overall": overall_pick(rnd, slot, teams, snake),
                "original_roster_id": orig,
                "owner_roster_id": moved.get((rnd, orig), orig),
            })
    picks.sort(key=lambda p: p["overall"])
    return picks


# ---------------------------------------------------------------------------
# Availability + targets
# ---------------------------------------------------------------------------

def _phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def availability(rank: float, spread: float | None, overall: int, picks_made: int = 0) -> float:
    """P(a prospect expected at `rank` among those left is still there at `overall`)."""
    if overall <= picks_made + 1:
        return 1.0
    if spread is None:
        spread = 0.3 * rank
    sd = 1.5 + 0.12 * rank + 0.5 * spread
    expected = picks_made + rank
    return max(0.0, min(1.0, 1 - _phi((overall - 0.5 - expected) / sd)))


def _need_mult(pos: str, needs: dict[str, float]) -> float:
    n = max(-NEED_CLIP, min(NEED_CLIP, needs.get(pos, 0.0)))
    return 1 - NEED_WEIGHT * n


def plan_targets(
    board: list[dict],
    my_picks: list[dict],
    needs: dict[str, float] | None = None,
    drafted_keys: set[str] | None = None,
    picks_made: int = 0,
    n_targets: int = 3,
    n_available: int = 8,
) -> list[dict]:
    """
    For each of my picks (overall order), who's likely there and who to take.
    `board` must be in draft order for the league's format.
    """
    needs = needs or {}
    drafted_keys = drafted_keys or set()
    pool = [r for r in board if r["key"] not in drafted_keys]
    for i, r in enumerate(pool, 1):
        r["live_rank"] = i  # rank among players still on the board

    claimed: set[str] = set()
    out = []
    for pick in sorted(my_picks, key=lambda p: p["overall"]):
        n = pick["overall"]
        if n <= picks_made:
            out.append({**pick, "made": True, "targets": [], "available": [], "fallers": []})
            continue
        scored = []
        for r in pool:
            if r["key"] in claimed:
                continue
            p = availability(r["live_rank"], r.get("spread"), n, picks_made)
            if p < FALLER_MIN_P:
                continue
            scored.append({
                "key": r["key"], "player": r["player"], "pos": r["pos"], "school": r["school"],
                "rank": r["rank"], "live_rank": r["live_rank"],
                "p_available": round(p, 2),
                "fit": round(r["live_rank"] * _need_mult(r["pos"], needs), 1),
            })
        likely = [s for s in scored if s["p_available"] >= TARGET_MIN_P]
        targets = sorted(likely, key=lambda s: s["fit"])[:n_targets]
        best_target_rank = min((t["live_rank"] for t in targets), default=10_000)
        fallers = sorted(
            (s for s in scored if s["p_available"] < TARGET_MIN_P
             and s["live_rank"] < best_target_rank),
            key=lambda s: s["live_rank"],
        )[:2]
        available = sorted(
            (s for s in scored if s["p_available"] >= 0.5), key=lambda s: s["live_rank"]
        )[:n_available]
        if targets:
            claimed.add(targets[0]["key"])
        out.append({**pick, "made": False, "targets": targets,
                    "available": available, "fallers": fallers})
    return out


# ---------------------------------------------------------------------------
# Sleeper assembly
# ---------------------------------------------------------------------------

def _drafted_keys(picks: list[dict]) -> set[str]:
    keys = set()
    for p in picks or []:
        md = p.get("metadata") or {}
        name = f"{md.get('first_name', '')} {md.get('last_name', '')}".strip()
        if name:
            keys.add(player_key(name))
    return keys


def _user_needs(conn: Connection, uid: str, league_id: str) -> tuple[dict[str, float], dict[str, str]]:
    try:
        from app.profiles.engine import compute_positional_needs

        needs = compute_positional_needs(conn, uid, league_id).get("needs") or {}
        return (
            {p: float(v.get("need_score") or 0) for p, v in needs.items()},
            {p: v.get("label") for p, v in needs.items()},
        )
    except Exception:  # needs are a nudge, never a blocker
        logger.exception("positional needs failed for %s", league_id)
        return {}, {}


def _renewed_league(client, uid: str, league_id: str, season: int) -> dict | None:
    """The season-`season` league that continues `league_id`, if Sleeper has renewed it."""
    try:
        leagues = client._get(f"/v1/user/{uid}/leagues/nfl/{season}", ttl=3600) or []
    except Exception:
        return None
    return next((lg for lg in leagues if str(lg.get("previous_league_id")) == str(league_id)), None)


def league_plan(conn: Connection, client, uid: str, league_id: str,
                season: int = DEFAULT_SEASON) -> dict:
    league = client.get_league(league_id)
    settings = league.get("settings") or {}
    base = {"league_id": league_id, "name": league.get("name") or league_id}
    if settings.get("type") == 0:
        return {**base, "skipped": "redraft league — no rookie draft"}

    # The draft lives in the season-`season` league once Sleeper renews it.
    draft_league = league
    if str(league.get("season")) != str(season):
        renewed = _renewed_league(client, uid, league_id, season)
        if renewed:
            draft_league = renewed
    draft_lid = str(draft_league.get("league_id") or league_id)

    rosters = client.get_league_rosters(draft_lid)
    users = client.get_league_users(draft_lid)
    names = {str(u["user_id"]): (u.get("metadata") or {}).get("team_name") or u.get("display_name")
             for u in users or []}
    roster_name = {r["roster_id"]: names.get(str(r.get("owner_id")), f"Team {r['roster_id']}")
                   for r in rosters}
    mine = next((r for r in rosters if _owns(r, uid)), None)
    if mine is None:
        return {**base, "skipped": "you don't have a team in this league"}

    drafts = client.get_league_drafts(draft_lid)
    draft = _find_draft(drafts, season)
    # A projection uses the season that just finished: the stored league, or
    # its predecessor when the stored league is already the draft season's.
    finished_lid = str(league.get("league_id") or league_id)
    if str(draft_league.get("season")) == str(season) and draft_league is league:
        finished_lid = str(league.get("previous_league_id") or finished_lid)
    standings = rosters if finished_lid == draft_lid else client.get_league_rosters(finished_lid)
    try:
        bracket = client._get(f"/v1/league/{finished_lid}/winners_bracket", ttl=900)
    except Exception:
        bracket = None

    slots, basis = draft_slots(rosters, draft, bracket, standings)
    snake = bool(draft and draft.get("type") == "snake")
    n_rounds = int(((draft or {}).get("settings") or {}).get("rounds")
                   or (draft_league.get("settings") or {}).get("draft_rounds")
                   or DEFAULT_ROUNDS)
    traded = client.get_traded_picks(draft_lid)
    picks = pick_owners(slots, n_rounds, traded, season, snake)

    picks_made, drafted = 0, set()
    status = (draft or {}).get("status") or "not created"
    if draft and status in ("drafting", "paused", "complete"):
        made = client._get(f"/v1/draft/{draft['draft_id']}/picks", ttl=60)
        drafted = _drafted_keys(made)
        picks_made = len(made or [])

    fmt = league_format(draft_league)
    my_rid = mine["roster_id"]
    my_picks = [
        {**p, "via": None if p["original_roster_id"] == my_rid
         else roster_name.get(p["original_roster_id"])}
        for p in picks if p["owner_roster_id"] == my_rid
    ]
    need_scores, need_labels = _user_needs(conn, uid, league_id)
    planned = plan_targets(board_for(fmt, season), my_picks, need_scores, drafted, picks_made)

    return {
        **base,
        "draft_league_id": draft_lid,
        "season": season,
        "format": fmt,
        "teams": len(slots),
        "rounds": n_rounds,
        "draft_type": "snake" if snake else "linear",
        "draft_status": status,
        "order_basis": basis,
        "picks_made": picks_made,
        "needs": need_labels,
        "my_picks": planned,
        "pick_count_by_round": {r: sum(1 for p in my_picks if p["round"] == r)
                                for r in range(1, n_rounds + 1)},
    }


def rookie_plan(conn: Connection, uid: str, season: int = DEFAULT_SEASON) -> dict:
    from app.ingestion.sleeper import SleeperClient

    client = SleeperClient(conn)
    league_ids = [r["league_id"] for r in conn.execute(
        "SELECT league_id FROM user_leagues WHERE sleeper_user_id = ?", (uid,)
    ).fetchall()]
    leagues = []
    for lid in league_ids:
        try:
            leagues.append(league_plan(conn, client, uid, str(lid), season))
        except Exception as e:
            logger.exception("rookie plan failed for %s", lid)
            leagues.append({"league_id": str(lid), "name": str(lid), "error": str(e)})
    return {"season": season, "leagues": leagues}
