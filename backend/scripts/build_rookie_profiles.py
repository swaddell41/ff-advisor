"""
Build boards/rookie_profiles_<season>.json: college production, usage and
recruiting data for every prospect on the rookie board.

Data comes from the CollegeFootballData API (https://collegefootballdata.com),
which needs a free API key sent as a Bearer token. Get one at
https://collegefootballdata.com/key, then run from the backend folder:

    CFBD_API_KEY=... python scripts/build_rookie_profiles.py            # 2027 class
    CFBD_API_KEY=... python scripts/build_rookie_profiles.py --season 2028

The script pulls whole-country tables once per season (stats per category,
usage, recruiting classes) instead of one call per player, so a run is about
30 calls; the free tier allows 1,000 a month. Players it can't match by name
and school get one player search each (capped).

Or, with no laptop: add CFBD_API_KEY as a repository secret and run the
"Rebuild rookie profiles" GitHub Action (.github/workflows/rookie-profiles.yml),
which commits the JSON to main.

Hand-filled fields in an existing JSON ("born": "YYYY-MM-DD", "combine": {...})
are kept on rebuild.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.rookie_draft import BOARD_DIR, load_board, player_key  # noqa: E402

API = "https://api.collegefootballdata.com"
CATEGORIES = ("passing", "rushing", "receiving")
MAX_SEARCHES = 40
KEEP_FIELDS = ("born", "combine")  # hand-filled, survive a rebuild

Fetch = Callable[[str, dict], list]


def school_key(name: str | None) -> str:
    n = (name or "").lower().replace("&", "and")
    n = n.replace("state", "st").replace("university", "")
    return "".join(ch for ch in n if ch.isalnum())


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    return int(f) if f.is_integer() else round(f, 3)


def collect_stats(fetch: Fetch, years: list[int]) -> tuple[dict, dict]:
    """
    Returns
      per_player: {cfbd_id: {season: {"team", "name", "position", category: {stat: value}}}}
      team_totals: {(season, team, category): {stat: total}} for yardage/TD shares
    """
    per_player: dict = defaultdict(dict)
    team_totals: dict = defaultdict(lambda: defaultdict(float))
    for year in years:
        for cat in CATEGORIES:
            for r in fetch("/stats/player/season", {"year": year, "category": cat}) or []:
                pid = r.get("playerId")
                if pid in (None, "", "-1"):
                    continue
                pid = str(pid)
                stat_type = str(r.get("statType") or "").lower()
                val = _num(r.get("stat"))
                season = per_player[pid].setdefault(year, {
                    "team": r.get("team"), "name": r.get("player"), "position": r.get("position"),
                })
                season.setdefault(cat, {})[stat_type] = val
                if stat_type in ("yds", "td") and isinstance(val, (int, float)):
                    team_totals[(year, r.get("team"), cat)][stat_type] += val
    return per_player, team_totals


def collect_usage(fetch: Fetch, years: list[int]) -> dict:
    """{cfbd_id: {season: {"overall", "pass", "rush", ...}}}"""
    out: dict = defaultdict(dict)
    for year in years:
        for r in fetch("/player/usage", {"year": year}) or []:
            pid = r.get("id")
            if pid in (None, ""):
                continue
            u = r.get("usage") or {}
            out[str(pid)][year] = {k: _num(v) for k, v in u.items() if v is not None}
    return out


def collect_recruits(fetch: Fetch, years: list[int]) -> tuple[dict, dict]:
    """
    Returns (by_athlete_id, by_name_key). Each recruit gets a position rank
    within his class, from the national ranking order.
    """
    by_id: dict = {}
    by_name: dict = defaultdict(list)
    for year in years:
        rows = [r for r in (fetch("/recruiting/players", {"year": year, "classification": "HighSchool"}) or [])]
        by_pos: dict = defaultdict(list)
        for r in rows:
            by_pos[r.get("position")].append(r)
        for pos_rows in by_pos.values():
            pos_rows.sort(key=lambda r: (r.get("ranking") or 99_999, -(r.get("rating") or 0)))
            for i, r in enumerate(pos_rows, 1):
                r["_pos_rank"] = i
        for r in rows:
            rec = {
                "year": r.get("year") or year,
                "stars": r.get("stars"),
                "rating": _num(r.get("rating")),
                "national_rank": r.get("ranking"),
                "position": r.get("position"),
                "position_rank": r.get("_pos_rank"),
                "committed_to": r.get("committedTo"),
                "high_school": r.get("school"),
                "hometown": ", ".join(x for x in (r.get("city"), r.get("stateProvince")) if x) or None,
                "height": r.get("height"),
                "weight": r.get("weight"),
            }
            if r.get("athleteId") not in (None, ""):
                by_id[str(r["athleteId"])] = rec
            by_name[player_key(r.get("name") or "")].append(rec)
    return by_id, by_name


def match_ids(board: list[dict], per_player: dict, fetch: Fetch, searches: int = MAX_SEARCHES) -> tuple[dict, list]:
    """{board key: cfbd id} by name + school, then name alone if unique, then player search."""
    by_name: dict = defaultdict(set)
    for pid, seasons in per_player.items():
        for s in seasons.values():
            by_name[player_key(s.get("name") or "")].add(pid)

    def teams_of(pid):
        return {school_key(s.get("team")) for s in per_player[pid].values()}

    found: dict = {}
    missing: list = []
    for row in board:
        cands = by_name.get(row["key"], set())
        school = school_key(row["school"])
        at_school = [pid for pid in cands if school in teams_of(pid)]
        if len(at_school) == 1:
            found[row["key"]] = at_school[0]
        elif len(cands) == 1 and not at_school:
            found[row["key"]] = next(iter(cands))
        else:
            missing.append(row)

    still: list = []
    for row in missing:
        if searches <= 0:
            still.append(row["player"])
            continue
        searches -= 1
        hits = fetch("/player/search", {"searchTerm": row["player"]}) or []
        hits = [h for h in hits if player_key(h.get("name") or "") == row["key"]]
        pick = [h for h in hits if school_key(h.get("team")) == school_key(row["school"])] or hits
        if len(pick) == 1 and pick[0].get("id") not in (None, ""):
            found[row["key"]] = str(pick[0]["id"])
        else:
            still.append(row["player"])
    return found, still


def season_rows(pid: str, per_player: dict, usage: dict, team_totals: dict) -> list[dict]:
    out = []
    for year in sorted(set(per_player.get(pid, {})) | set(usage.get(pid, {}))):
        s = per_player.get(pid, {}).get(year, {})
        row = {"season": year, "team": s.get("team")}
        for cat in CATEGORIES:
            if cat in s:
                row[cat] = s[cat]
                tot = team_totals.get((year, s.get("team"), cat)) or {}
                share = {}
                for st in ("yds", "td"):
                    mine, team = s[cat].get(st), tot.get(st)
                    if isinstance(mine, (int, float)) and team:
                        share[st] = round(mine / team, 3)
                if share:
                    row[f"{cat}_share"] = share
        if year in usage.get(pid, {}):
            row["usage"] = usage[pid][year]
        out.append(row)
    return out


def pick_recruit(row: dict, pid: str | None, seasons: list[dict], by_id: dict, by_name: dict) -> dict | None:
    if pid and pid in by_id:
        return by_id[pid]
    teams = {school_key(s.get("team")) for s in seasons} | {school_key(row["school"])}
    cands = [r for r in by_name.get(row["key"], []) if school_key(r.get("committed_to")) in teams]
    if len(cands) == 1:
        return cands[0]
    return None


def build(board: list[dict], fetch: Fetch, season: int, previous: dict | None = None) -> dict:
    stat_years = list(range(season - 4, season))         # e.g. 2023-2026 for the 2027 class
    recruit_years = list(range(season - 6, season - 1))  # e.g. 2021-2025 HS classes
    per_player, team_totals = collect_stats(fetch, stat_years)
    usage = collect_usage(fetch, stat_years)
    by_id, by_name = collect_recruits(fetch, recruit_years)
    ids, unmatched = match_ids(board, per_player, fetch)

    prev_players = (previous or {}).get("players", {})
    players = {}
    for row in board:
        pid = ids.get(row["key"])
        seasons = season_rows(pid, per_player, usage, team_totals) if pid else []
        rec = pick_recruit(row, pid, seasons, by_id, by_name)
        prof = {"cfbd_id": pid, "seasons": seasons, "recruiting": rec}
        if rec and rec.get("hometown"):
            prof["bio"] = {"hometown": rec["hometown"]}
        for f in KEEP_FIELDS:
            if prev_players.get(row["key"], {}).get(f) is not None:
                prof[f] = prev_players[row["key"]][f]
        if pid or rec or any(f in prof for f in KEEP_FIELDS):
            players[row["key"]] = prof

    return {
        "meta": {
            "season": season,
            "source": "CollegeFootballData",
            "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "stat_seasons": stat_years,
            "matched": len(ids),
            "unmatched": unmatched,
        },
        "players": players,
    }


def http_fetch(api_key: str) -> Fetch:
    import requests

    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {api_key}", "Accept": "application/json"})
    calls = {"n": 0}

    def fetch(path: str, params: dict) -> list:
        calls["n"] += 1
        r = session.get(API + path, params=params, timeout=90)
        if r.status_code == 401:
            sys.exit("CFBD said 401: the API key is missing or wrong (set CFBD_API_KEY).")
        r.raise_for_status()
        return r.json()

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--season", type=int, default=2027, help="rookie class (draft year)")
    args = ap.parse_args()

    key = os.environ.get("CFBD_API_KEY")
    if not key:
        sys.exit("Set CFBD_API_KEY (free key from https://collegefootballdata.com/key).")
    board = load_board(args.season)
    if not board:
        sys.exit(f"No board at boards/rookies_{args.season}.csv")

    out_path = BOARD_DIR / f"rookie_profiles_{args.season}.json"
    previous = json.loads(out_path.read_text()) if out_path.exists() else None
    fetch = http_fetch(key)
    data = build(board, fetch, args.season, previous)
    out_path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    m = data["meta"]
    print(f"Wrote {out_path.name}: {m['matched']} of {len(board)} matched, "
          f"{len(data['players'])} with data, {fetch.calls['n']} API calls.")  # type: ignore[attr-defined]
    if m["unmatched"]:
        print("No college match for:", ", ".join(m["unmatched"]))


if __name__ == "__main__":
    main()
