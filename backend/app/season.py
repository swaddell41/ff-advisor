"""
Season check: is my record telling the truth?

A record can lie four ways, and each is measurable:
  * luck      — the all-play record (how many teams you'd have beaten each
                week) says what your scoring deserved; the gap to your real
                wins is luck, signed.
  * health    — re-run the optimizer with your OUT/IR/doubtful players at
                their healthy weekly projection; the difference is the points
                per week you're missing, and who brings them back.
  * schedule  — strength of the opponents you've faced and the ones left,
                ranked against every other team's slate (1 = hardest).
  * outlook   — Monte Carlo over the remaining schedule (every team, every
                week, tiebreak on points) for playoff odds, as-is and if
                healthy.

Everything reduces to one of six states with a sentence of reasoning:
early · cruising · on_track · unlucky · injured · panic.
"""

import logging
import math
import random
import statistics

from app.db import get_connection
from app.lineup import BAD_INJURY, LIVE_ROSTER_TTL, current_nfl_week, lineup_espn, lineup_sleeper
from app.redraft import _cache_get, _cache_set, optimal_lineup

logger = logging.getLogger(__name__)

SIMS = 1000
PRIOR_GAMES = 3        # shrink a team's mean toward the league mean by this many "games"
STD_PRIOR_GAMES = 6    # and the score spread toward STD_FRAC * league mean
STD_FRAC = 0.2
SEASON_TTL = 30 * 60


def _cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def strengths(scores: dict, ) -> tuple[dict, float, float]:
    """team -> shrunk mean score; plus league mean and the per-game spread."""
    flat = [s for v in scores.values() for s in v]
    league_avg = statistics.fmean(flat) if flat else 0.0
    prior_sd = STD_FRAC * league_avg if league_avg else 25.0
    var = statistics.pvariance(flat) if len(flat) >= 2 else prior_sd ** 2
    n = len(flat)
    sd = math.sqrt((n * var + STD_PRIOR_GAMES * prior_sd ** 2) / (n + STD_PRIOR_GAMES))
    st = {}
    for t, v in scores.items():
        st[t] = (len(v) * statistics.fmean(v) + PRIOR_GAMES * league_avg) / (len(v) + PRIOR_GAMES) if v else league_avg
    return st, league_avg, sd


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def health(lineup_res: dict | None) -> dict:
    """This week's optimal as-is vs with the injured back at their healthy projection."""
    if not lineup_res:
        return {"deficit": 0.0, "current_proj": None, "healthy_proj": None, "injured": []}
    rows = list(lineup_res.get("optimal") or []) + list(lineup_res.get("bench") or [])
    slots = lineup_res.get("slots") or [r["slot"] for r in lineup_res.get("optimal") or []]
    healthy_rows = []
    for r in rows:
        r = {k: v for k, v in r.items() if k != "slot"}
        if (r.get("injury") or "") in BAD_INJURY:
            r["aav"] = max(float(r.get("aav") or 0), float(r.get("healthy_wk") or 0))
        healthy_rows.append(r)
    starters, _ = optimal_lineup(healthy_rows, slots)
    healthy_total = round(sum(float(s.get("aav") or 0) for s in starters), 1)
    current_total = float(lineup_res.get("optimal_total") or 0)
    injured = [
        {"name": s["name"], "pos": s["pos"], "injury": s.get("injury"), "slot": s["slot"],
         "wk": round(float(s.get("aav") or 0), 1), "season": s.get("season")}
        for s in starters if (s.get("injury") or "") in BAD_INJURY and float(s.get("aav") or 0) > 0
    ]
    injured.sort(key=lambda x: -x["wk"])
    return {
        "deficit": round(max(0.0, healthy_total - current_total), 1),
        "current_proj": round(current_total, 1),
        "healthy_proj": healthy_total,
        "injured": injured,
    }


def simulate(records: dict, future: list[dict], strength: dict, sd: float, playoff_teams: int,
             me, median_match: bool, seed: int, sims: int = SIMS) -> dict:
    """Playoff odds + expected final wins for `me`, Monte Carlo over every
    remaining game in the league. Ties are half a win; tiebreak is points."""
    rng = random.Random(seed)
    teams = list(records)
    by_week: dict[int, list[dict]] = {}
    for g in future:
        by_week.setdefault(g["week"], []).append(g)
    made, wins_sum = 0, 0.0
    for _ in range(sims):
        w = {t: records[t][0] + 0.5 * records[t][2] for t in teams}
        pts = {t: records[t][3] for t in teams}
        for wk, games in by_week.items():
            sc = {t: rng.gauss(strength[t], sd) for t in teams}
            for t in teams:
                pts[t] += sc[t]
            for g in games:
                a, b = g["a"], g["b"]
                if sc[a] > sc[b]:
                    w[a] += 1
                elif sc[b] > sc[a]:
                    w[b] += 1
                else:
                    w[a] += 0.5; w[b] += 0.5
            if median_match:
                med = statistics.median(sc.values())
                for t in teams:
                    if sc[t] > med:
                        w[t] += 1
                    elif sc[t] == med:
                        w[t] += 0.5
        order = sorted(teams, key=lambda t: (-w[t], -pts[t]))
        if me in order[:playoff_teams]:
            made += 1
        wins_sum += w[me]
    return {"odds": round(100.0 * made / sims), "proj_wins": round(wins_sum / sims, 1)}


def analyze(*, teams: dict, games: list[dict], records: dict, me, week: int, playoff_teams: int,
            reg_end: int, median_match: bool, lineup_res: dict | None, seed: int = 0) -> dict:
    """
    teams:   id -> display name
    games:   [{week, a, b, a_pts, b_pts}] for every regular-season matchup
             (future weeks carry no points)
    records: id -> (wins, losses, ties, points_for) as the platform reports them
    """
    done_weeks = sorted({g["week"] for g in games
                         if g["week"] < week and (g.get("a_pts") or g.get("b_pts"))})
    done = [g for g in games if g["week"] in done_weeks]
    future = [g for g in games if g["week"] >= week and g["week"] <= reg_end]
    n = len(teams)

    week_scores: dict[int, dict] = {}
    for g in done:
        week_scores.setdefault(g["week"], {})[g["a"]] = float(g.get("a_pts") or 0)
        week_scores[g["week"]][g["b"]] = float(g.get("b_pts") or 0)
    scores = {t: [week_scores[wk][t] for wk in done_weeks if t in week_scores[wk]] for t in teams}
    strength, league_avg, sd = strengths(scores)

    # --- standings from the platform's own records (median leagues count both games)
    standing = sorted(teams, key=lambda t: (-(records[t][0] + 0.5 * records[t][2]), -records[t][3]))
    rank = standing.index(me) + 1
    pf_rank = sorted(teams, key=lambda t: -records[t][3]).index(me) + 1
    w, l, t_, pf = records[me]
    games_played = w + l + t_
    # Two results per completed week means the platform scores a median game
    # too (ESPN has no flag for it; Sleeper's flag can also be trusted).
    if done_weeks and games_played == 2 * len(done_weeks):
        median_match = True
    line = standing[min(playoff_teams, n) - 1]
    line_w = records[line][0] + 0.5 * records[line][2]
    games_back = 0.0 if rank <= playoff_teams else max(0.0, line_w - (w + 0.5 * t_))

    # --- all-play + weekly log
    ap_w = ap_l = ap_t = 0
    weekly = []
    for wk in done_weeks:
        ws = week_scores[wk]
        if me not in ws:
            weekly.append({"week": wk, "bye": True})
            continue
        mine = ws[me]
        others = [v for t, v in ws.items() if t != me]
        ww, ll = sum(1 for v in others if v < mine), sum(1 for v in others if v > mine)
        ap_w += ww; ap_l += ll; ap_t += len(others) - ww - ll
        g = next(x for x in done if x["week"] == wk and me in (x["a"], x["b"]))
        opp = g["b"] if g["a"] == me else g["a"]
        opp_pts = float((g["b_pts"] if g["a"] == me else g["a_pts"]) or 0)
        row = {
            "week": wk, "pts": round(mine, 1), "opp": teams[opp], "opp_pts": round(opp_pts, 1),
            "result": "W" if mine > opp_pts else ("L" if mine < opp_pts else "T"),
            "margin": round(mine - opp_pts, 1),
            "allplay": f"{ww}-{ll}", "week_rank": ll + 1,
        }
        if median_match:
            med = statistics.median(ws.values())
            row["median"] = round(med, 1)
            row["median_result"] = "W" if mine > med else ("L" if mine < med else "T")
        weekly.append(row)
    ap_games = ap_w + ap_l + ap_t
    ap_pct = (ap_w + 0.5 * ap_t) / ap_games if ap_games else None
    exp_wins = round(ap_pct * games_played, 1) if ap_pct is not None else None
    luck = round((w + 0.5 * t_) - exp_wins, 1) if exp_wins is not None else None
    close_losses = sum(1 for r in weekly if r.get("result") == "L" and r["margin"] > -5)

    # --- strength of schedule, faced and remaining, ranked league-wide (1 = hardest)
    def opp_avg(t, pool):
        opps = [strength[g["b"] if g["a"] == t else g["a"]] for g in pool if t in (g["a"], g["b"])]
        return statistics.fmean(opps) if opps else None
    faced = {t: opp_avg(t, done) for t in teams}
    remaining = {t: opp_avg(t, future) for t in teams}

    def rank_of(d, t):
        vals = sorted((v for v in d.values() if v is not None), reverse=True)
        return vals.index(d[t]) + 1 if d.get(t) is not None else None
    my_future = sorted((g for g in future if me in (g["a"], g["b"])), key=lambda g: g["week"])
    sched = []
    for g in my_future:
        opp = g["b"] if g["a"] == me else g["a"]
        diff = strength[me] - strength[opp]
        sched.append({"week": g["week"], "opp": teams[opp], "opp_avg": round(strength[opp], 1),
                      "opp_record": f"{records[opp][0]}-{records[opp][1]}",
                      "win_prob": round(100 * _cdf(diff / (sd * math.sqrt(2))))})
    sos = {
        "faced_avg": round(faced[me], 1) if faced[me] is not None else None,
        "faced_rank": rank_of(faced, me),
        "remaining_avg": round(remaining[me], 1) if remaining[me] is not None else None,
        "remaining_rank": rank_of(remaining, me),
        "league_avg": round(league_avg, 1),
        "remaining": sched,
    }

    # --- health + outlook
    hp = health(lineup_res)
    mc = simulate(records, future, strength, sd, playoff_teams, me, median_match, seed)
    if hp["deficit"] > 0:
        st2 = dict(strength); st2[me] = strength[me] + hp["deficit"]
        mc_h = simulate(records, future, st2, sd, playoff_teams, me, median_match, seed)
    else:
        mc_h = mc

    # --- verdict
    wp = (w + 0.5 * t_) / games_played if games_played else None
    third = max(1, round(n / 3))
    top, bottom = pf_rank <= third, pf_rank > n - third
    rec = f"{w}-{l}" + (f"-{t_}" if t_ else "")
    base = (f"{rec}, #{rank} of {n} · {_ordinal(pf_rank)} in scoring · all-play {ap_w}-{ap_l}"
            + (f" ({exp_wins} expected wins)" if exp_wins is not None else "")
            + f" · playoff odds {mc['odds']}%")
    if not done_weeks or wp is None:
        state, why = "early", "No completed weeks yet — the record has nothing to say."
    elif wp >= 0.6 and top:
        state, why = "cruising", f"Winning and scoring like it. Keep the lineup tight and let it ride."
    elif wp < 0.5 and hp["deficit"] >= 8 and mc_h["odds"] - mc["odds"] >= 8:
        names = ", ".join(x["name"] for x in hp["injured"][:2])
        state = "injured"
        why = (f"Missing about {hp['deficit']} pts/week to injury ({names}). "
               f"Healthy, your playoff odds go {mc['odds']}% → {mc_h['odds']}%. Patience over panic.")
    elif wp < 0.5 and ((luck is not None and luck <= -1) or (ap_pct is not None and ap_pct >= 0.5)):
        state = "unlucky"
        why = (f"The scoring says {exp_wins} wins, the standings say {w}"
               + (f"; {close_losses} loss{'es' if close_losses != 1 else ''} by under 5" if close_losses else "")
               + ". Hold — don't sell the roster for the record.")
    elif wp <= 0.34 and ap_pct is not None and ap_pct < 0.45:
        if len(done_weeks) < 3:
            state, why = "panic", "Early, but the scoring backs the record — it's the roster, not the luck. Work the wire now."
        else:
            state, why = "panic", f"Losing and scoring like it ({_ordinal(pf_rank)} of {n} in points) with a healthy roster. Waivers and trades now, not patience."
    else:
        state, why = "on_track", "Record roughly matches the scoring. Stay the course."
    if sos["faced_rank"] and sos["faced_rank"] <= third and wp is not None and wp < 0.5:
        k = sos["faced_rank"]
        why += " You've faced the " + ("hardest" if k == 1 else f"{_ordinal(k)}-hardest") + " schedule so far."
    if sos["remaining_rank"] and n and state in ("unlucky", "injured", "on_track"):
        ez = sos["remaining_rank"] > n - third
        hard = sos["remaining_rank"] <= third
        if ez:
            k = n - sos["remaining_rank"] + 1
            why += " The schedule left is the " + ("easiest" if k == 1 else f"{_ordinal(k)}-easiest") + " in the league."
        elif hard:
            k = sos["remaining_rank"]
            why += " The schedule left is the " + ("hardest" if k == 1 else f"{_ordinal(k)}-hardest") + " in the league."

    return {
        "week": week, "teams": n, "games_played": games_played, "weeks_done": len(done_weeks),
        "record": {"wins": w, "losses": l, "ties": t_, "pts": round(pf, 1), "rank": rank},
        "pf_rank": pf_rank, "pf_avg": round(statistics.fmean(scores[me]), 1) if scores[me] else None,
        "league_avg": round(league_avg, 1),
        "playoff_teams": playoff_teams, "in_playoffs": rank <= playoff_teams, "games_back": games_back,
        "allplay": {"wins": ap_w, "losses": ap_l, "ties": ap_t, "pct": round(ap_pct, 3) if ap_pct is not None else None},
        "exp_wins": exp_wins, "luck": luck, "close_losses": close_losses,
        "median_match": median_match,
        "weekly": weekly,
        "sos": sos,
        "health": hp,
        "outlook": {"odds": mc["odds"], "odds_healthy": mc_h["odds"], "proj_wins": mc["proj_wins"],
                    "reg_end": reg_end, "weeks_left": len({g["week"] for g in future})},
        "verdict": {"state": state, "text": why, "line": base},
    }


# ── platform adapters ───────────────────────────────────────────────────────

def _cached(conn, key: str, build):
    hit = _cache_get(conn, key, SEASON_TTL)
    if hit is not None:
        return hit
    out = build()
    _cache_set(conn, key, out)
    return out


def season_sleeper(league_id: str, season: int, user_id: str, roster_id: int | None = None,
                   lineup_res: dict | None = None) -> dict:
    from app.ingestion.sleeper import SleeperClient

    conn = get_connection()
    try:
        week = current_nfl_week()
        client = SleeperClient(conn)
        league = client.get_league(league_id)
        rosters = client.get_league_rosters(league_id, ttl=LIVE_ROSTER_TTL)
        def is_mine(r: dict) -> bool:
            if roster_id is not None:
                return r.get("roster_id") == roster_id
            return str(r.get("owner_id")) == str(user_id)
        mine = next((r for r in rosters if is_mine(r)), None)
        if mine is None:
            raise ValueError("no roster for this user in that league")
        me = mine["roster_id"]

        def build():
            users = {u["user_id"]: u for u in client.get_league_users(league_id)}
            s = league.get("settings") or {}
            teams, records = {}, {}
            for r in rosters:
                u = users.get(r.get("owner_id") or "", {})
                teams[r["roster_id"]] = (u.get("metadata") or {}).get("team_name") or u.get("display_name") or f"Roster {r['roster_id']}"
                rs = r.get("settings") or {}
                records[r["roster_id"]] = (int(rs.get("wins") or 0), int(rs.get("losses") or 0), int(rs.get("ties") or 0),
                                           float(rs.get("fpts") or 0) + float(rs.get("fpts_decimal") or 0) / 100)
            reg_end = int(s.get("playoff_week_start") or 15) - 1
            games = []
            for wk in range(1, min(reg_end, 18) + 1):
                # Completed weeks are immutable — cache them for a month; but the
                # week that just ended may have been cached mid-MNF by the live
                # poller, so give it a shorter leash. Future weeks: schedule only.
                ttl = 30 * 86400 if wk < week - 1 else 6 * 3600
                by_m: dict[int, list] = {}
                for m in client.get_matchups(league_id, wk, ttl=ttl) or []:
                    if m.get("matchup_id") is not None:
                        by_m.setdefault(m["matchup_id"], []).append(m)
                for pair in by_m.values():
                    if len(pair) == 2:
                        a, b = pair
                        games.append({"week": wk, "a": a["roster_id"], "b": b["roster_id"],
                                      "a_pts": a.get("points"), "b_pts": b.get("points")})
            lr = lineup_res or lineup_sleeper(league_id, season, user_id, roster_id)
            out = analyze(teams=teams, games=games, records=records, me=me, week=week,
                          playoff_teams=int(s.get("playoff_teams") or 6), reg_end=reg_end,
                          median_match=int(s.get("league_average_match") or 0) == 1,
                          lineup_res=lr, seed=hash(league_id) & 0xFFFF)
            out.update(league=league.get("name"), team=teams[me], platform="sleeper", league_id=league_id)
            return out
        return _cached(conn, f"season://sleeper/{league_id}/{me}/{week}", build)
    finally:
        conn.close()


def season_espn(league_id: str, season: int, team_id: int, lineup_res: dict | None = None) -> dict:
    from app.api.espn import fetch_espn_league

    conn = get_connection()
    try:
        week = current_nfl_week()

        def build():
            data = fetch_espn_league(league_id, season, "view=mMatchupScore&view=mTeam&view=mSettings")
            settings = data.get("settings") or {}
            ss = settings.get("scheduleSettings") or {}
            teams, records = {}, {}
            for t in data.get("teams") or []:
                teams[t["id"]] = t.get("name") or f"{t.get('location', '')} {t.get('nickname', '')}".strip() or f"Team {t['id']}"
                rec = (t.get("record") or {}).get("overall") or {}
                records[t["id"]] = (int(rec.get("wins") or 0), int(rec.get("losses") or 0), int(rec.get("ties") or 0),
                                    float(rec.get("pointsFor") or 0))
            if team_id not in teams:
                raise ValueError(f"team {team_id} not in league")
            reg_end = int(ss.get("matchupPeriodCount") or 14)
            games = []
            for m in data.get("schedule") or []:
                wk = int(m.get("matchupPeriodId") or 0)
                if not (1 <= wk <= reg_end) or not m.get("home") or not m.get("away"):
                    continue
                games.append({"week": wk, "a": m["home"]["teamId"], "b": m["away"]["teamId"],
                              "a_pts": m["home"].get("totalPoints"), "b_pts": m["away"].get("totalPoints")})
            lr = lineup_res or lineup_espn(league_id, season, team_id)
            out = analyze(teams=teams, games=games, records=records, me=team_id, week=week,
                          playoff_teams=int(ss.get("playoffTeamCount") or 6), reg_end=reg_end,
                          median_match=False, lineup_res=lr, seed=hash(league_id) & 0xFFFF)
            out.update(league=settings.get("name") or "ESPN League", team=teams[team_id], platform="espn", league_id=league_id)
            return out
        return _cached(conn, f"season://espn/{league_id}/{team_id}/{week}", build)
    finally:
        conn.close()


def summary(res: dict) -> dict:
    """The slice the Home card shows."""
    return {
        "state": res["verdict"]["state"], "text": res["verdict"]["text"], "line": res["verdict"]["line"],
        "record": res["record"], "teams": res["teams"], "pf_rank": res["pf_rank"],
        "allplay": res["allplay"], "exp_wins": res["exp_wins"], "luck": res["luck"],
        "odds": res["outlook"]["odds"], "odds_healthy": res["outlook"]["odds_healthy"],
        "in_playoffs": res["in_playoffs"], "games_back": res["games_back"],
        "deficit": res["health"]["deficit"], "injured": [x["name"] for x in res["health"]["injured"]][:3],
        "sos": {k: res["sos"][k] for k in ("faced_rank", "remaining_rank")},
    }
