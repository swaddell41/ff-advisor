"""Lineup optimizer + ranking for the auction-value redraft evaluator."""

from app.redraft import _dst_espn_id_by_abbrev, _rank_teams, _team_sheet, optimal_lineup


def _p(name, pos, aav):
    return {"name": name, "pos": pos, "aav": aav}


SLOTS = ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "SUPER_FLEX", "K", "DEF"]


def test_optimal_lineup_fills_dedicated_then_flex():
    players = [
        _p("QB1", "QB", 40), _p("QB2", "QB", 20),
        _p("RB1", "RB", 60), _p("RB2", "RB", 50), _p("RB3", "RB", 30),
        _p("WR1", "WR", 55), _p("WR2", "WR", 45), _p("WR3", "WR", 25),
        _p("TE1", "TE", 15), _p("K1", "K", 1), _p("D1", "DST", 2),
        _p("Bench", "RB", 5),
    ]
    starters, bench = optimal_lineup(players, SLOTS)
    by_slot = {}
    for s in starters:
        by_slot.setdefault(s["slot"], []).append(s["name"])
    assert sorted(by_slot["RB"]) == ["RB1", "RB2"]
    assert by_slot["FLEX"] == ["RB3"]          # 30 beats WR3's 25 for the flex
    assert by_slot["SUPER_FLEX"] == ["WR3"]    # QB2 (20) loses SF to WR3 (25)
    assert [b["name"] for b in bench] == [_pn for _pn in ["QB2", "Bench"]]


def test_superflex_prefers_qb_when_richer():
    players = [
        _p("QB1", "QB", 40), _p("QB2", "QB", 35),
        _p("RB1", "RB", 30), _p("RB2", "RB", 10), _p("WR1", "WR", 8),
        _p("WR2", "WR", 6), _p("TE1", "TE", 4), _p("K1", "K", 1), _p("D1", "DST", 1),
    ]
    starters, _ = optimal_lineup(players, SLOTS)
    sf = [s for s in starters if s["slot"] == "SUPER_FLEX"]
    assert sf and sf[0]["name"] == "QB2"


def test_none_aav_players_ride_the_bench():
    players = [_p("RB1", "RB", 20), {"name": "Rookie", "pos": "RB", "aav": None}]
    starters, bench = optimal_lineup(players, ["RB"])
    assert starters[0]["name"] == "RB1"
    assert bench[0]["name"] == "Rookie"


def test_team_sheet_and_ranks():
    strong = _team_sheet("A", "a", [_p("RB1", "RB", 60), _p("WR1", "WR", 10)], ["RB", "WR"])
    weak = _team_sheet("B", "b", [_p("RB2", "RB", 20), _p("WR2", "WR", 30)], ["RB", "WR"])
    teams = [strong, weak]
    _rank_teams(teams)
    assert strong["rank"] == 1 and weak["rank"] == 2
    assert strong["pos_rank"]["RB"] == 1 and strong["pos_rank"]["WR"] == 2
    assert strong["starters_total"] == 70.0


def test_dst_abbrev_mapping_matches_espn_ids():
    m = _dst_espn_id_by_abbrev()
    assert m["HOU"] == "-16034"   # Texans D/ST, verified against live trends
    assert m["DEN"] == "-16007"
    assert m["WAS"] == "-16028"   # Sleeper says WAS where ESPN says WSH


def test_adp_curve_is_monotone_and_bounded():
    from app.redraft import _adp_curve
    values = {
        "1": {"aav": 70, "adp": 1.2}, "2": {"aav": 60, "adp": 2.1},
        "3": {"aav": 65, "adp": 3.0},  # local bump must be flattened
        "4": {"aav": 20, "adp": 10.0}, "5": {"aav": 1, "adp": 50.0},
    }
    curve = _adp_curve(values)
    xs = [curve(a) for a in [1, 2, 3, 10, 50]]
    assert xs == sorted(xs, reverse=True)
    assert curve(3) <= curve(2)          # monotone despite the bump
    assert curve(999) == 0.0             # beyond the sheet -> worthless
    assert curve(None) == 0.0


def test_methods_registry():
    from app.redraft import METHODS
    assert set(METHODS) == {"auction", "proj", "adp", "market"}


def test_lineup_swap_plan():
    from app.lineup import _build_result
    players = [
        {"name": "StarRB", "pos": "RB", "aav": 22.0, "injury": ""},
        {"name": "BenchedStud", "pos": "WR", "aav": 18.0, "injury": ""},
        {"name": "StartedDud", "pos": "WR", "aav": 4.0, "injury": ""},
        {"name": "HurtGuy", "pos": "RB", "aav": 0.0, "injury": "OUT"},
    ]
    current = {"StarRB", "StartedDud", "HurtGuy"}
    res = _build_result("T", 1, players, current, ["RB", "WR", "FLEX"])
    assert [p["name"] for p in res["start"]] == ["BenchedStud"]
    assert {p["name"] for p in res["sit"]} == {"HurtGuy"}  # dud keeps FLEX, hurt RB sits
    assert res["delta"] == res["optimal_total"] - res["current_total"]
    assert any(f["name"] == "HurtGuy" and f["why"] == "OUT" for f in res["flags"])


def test_blend_and_implied_total_math():
    from app.lineup import blend
    assert blend(20.0, 10.0) == 15.0
    assert blend(20.0, None) == 20.0   # single source stands alone
    # implied = (over/under - team spread) / 2; favorite carries a negative spread
    ou, fav_spread = 44.5, -3.0
    assert round((ou - fav_spread) / 2, 1) == 23.8   # favorite
    assert round((ou - (-fav_spread)) / 2, 1) == 20.8  # underdog


def test_optimal_lineup_display_order_is_positional():
    from app.lineup import _build_result
    players = [
        {"name": "K1", "pos": "K", "aav": 9.0, "injury": ""},
        {"name": "QB1", "pos": "QB", "aav": 20.0, "injury": ""},
        {"name": "D1", "pos": "DST", "aav": 8.0, "injury": ""},
        {"name": "WR1", "pos": "WR", "aav": 15.0, "injury": ""},
        {"name": "RB1", "pos": "RB", "aav": 12.0, "injury": ""},
        {"name": "RB2", "pos": "RB", "aav": 10.0, "injury": ""},
        {"name": "WR2", "pos": "WR", "aav": 22.0, "injury": ""},  # highest scorer overall
        {"name": "QB2", "pos": "QB", "aav": 11.0, "injury": ""},
    ]
    slots = ["QB", "RB", "WR", "TE", "FLEX", "SUPER_FLEX", "K", "DEF"]
    res = _build_result("T", 1, players, set(), slots)
    assert [p["slot"] for p in res["optimal"]] == ["QB", "RB", "WR", "FLEX", "SUPER_FLEX", "K", "DEF"]
    assert res["optimal"][0]["name"] == "QB1"      # not WR2, despite 22.0


def test_faab_tiers_follow_expert_rules():
    from app.waivers import recommend_bid
    # League-winner, hot trend, early season: top of the 40-60% range.
    lw = recommend_bid("league-winner", 100, 3, trend_rank=2)
    assert 55 <= lw["bid"] <= 60
    # A new starter never exceeds 30% of remaining, and stays <=25% in month one.
    st = recommend_bid("starter", 100, 2, trend_rank=1)
    assert st["bid"] <= 25
    st_mid = recommend_bid("starter", 100, 8, trend_rank=1)
    assert 25 <= st_mid["bid"] <= 30
    # Depreciation: same claim is cheaper in the playoffs.
    late = recommend_bid("starter", 100, 16, trend_rank=1)
    assert late["bid"] < st_mid["bid"]
    # Streamers are $1-4 money; a pass bids nothing.
    assert 1 <= recommend_bid("streamer", 100, 6, None)["bid"] <= 4
    assert recommend_bid("pass", 100, 6, None)["bid"] == 0


def test_waiver_analysis_bars_and_tiers():
    from app.waivers import analyze
    mine = [
        {"name": "RB1", "pos": "RB", "aav": 16.0, "season": 220},
        {"name": "RB2", "pos": "RB", "aav": 8.0, "season": 120},
        {"name": "WR1", "pos": "WR", "aav": 14.0, "season": 200},
        {"name": "WR2", "pos": "WR", "aav": 9.0, "season": 130},
        {"name": "BenchRB", "pos": "RB", "aav": 3.0, "season": 60},
    ]
    cands = [
        {"name": "Breakout", "pos": "RB", "aav": 15.0, "season": 180, "trend_rank": 1},
        {"name": "Dart", "pos": "WR", "aav": 7.0, "season": 100, "trend_rank": 12},
        {"name": "Nobody", "pos": "WR", "aav": 2.0, "season": 30, "trend_rank": None},
    ]
    res = analyze(mine, cands, ["RB", "RB", "WR", "WR"], week=6,
                  faab={"enabled": True, "budget": 100, "used": 20, "remaining": 80}, waiver_position=None)
    by = {c["name"]: c for c in res["candidates"]}
    assert res["bars"]["RB"]["name"] == "RB2"                 # weakest RB starter is the bar
    assert by["Breakout"]["tier"] == "league-winner"         # +7 over the bar with a real role
    assert by["Breakout"]["faab"]["bid"] >= 32                # 40%+ of the $80 remaining
    assert by["Dart"]["tier"] == "upside" and by["Dart"]["faab"]["bid"] < 10
    assert by["Nobody"]["tier"] == "pass" and by["Nobody"]["faab"]["bid"] == 0
    assert res["drop"]["name"] == "BenchRB"
    assert res["candidates"][0]["name"] == "Breakout"


def test_trade_prompt_rules():
    from app.home import trade_prompt
    needs = {"WR": {"label": "need", "need_score": 0.2}, "RB": {"label": "surplus", "need_score": -0.2}}
    assert trade_prompt("contend", 0, 0, None, 10, 1, needs)["action"] == "hold"          # preseason
    assert trade_prompt("contend", 2, 1, 3, 10, 4, needs)["action"] == "buy"             # contender with a hole
    assert trade_prompt("contend", 1, 4, 9, 10, 6, needs)["action"] == "reassess"        # contender sinking
    assert trade_prompt("rebuild", 1, 4, 9, 10, 6, needs)["action"] == "sell"            # rebuilding, losing
    assert trade_prompt("rebuild", 5, 0, 1, 10, 6, needs)["action"] == "reassess"        # rebuilding, winning
    assert trade_prompt("middling", 1, 4, 9, 10, 6, needs)["action"] == "sell"           # no goal, out of it
    assert trade_prompt("middling", 3, 2, 4, 10, 6, needs)["action"] == "buy"            # no goal, in the hunt, has a hole
    p = trade_prompt("contend", 2, 1, 3, 10, 4, needs)
    assert p["needs"] == ["WR"] and p["surplus"] == ["RB"]


def test_live_side_summary():
    from app.live import _side, _game
    status = {"KC": {"state": "in", "detail": "Q2 4:10", "opp": "LAC"}, "BUF": {"state": "post", "detail": "Final", "opp": "NYJ"}}
    starters = [
        {"name": "A", "pos": "QB", "slot": "QB", "team": "KC", "points": 12.4, "proj": 20.0, "game": _game(status, "KC")},
        {"name": "B", "pos": "RB", "slot": "RB", "team": "BUF", "points": 9.0, "proj": 14.0, "game": _game(status, "BUF")},
        {"name": "C", "pos": "WR", "slot": "WR", "team": "DAL", "points": 0.0, "proj": 11.0, "game": _game(status, "DAL")},  # not on scoreboard -> bye
        {"name": "D", "pos": "WR", "slot": "WR", "team": "KC", "points": 0.0, "proj": 9.0, "game": {"state": "pre", "detail": "4:25 PM"}},
    ]
    s = _side("Me", "me", starters)
    assert s["points"] == 21.4
    # 'pre' starter counts in full (9.0); the in-play starter with no clock
    # info counts half (20.0 * 0.5 = 10.0); final and bye count nothing.
    assert s["proj_remaining"] == 19.0
    assert starters[0]["proj_live"] == 22.4     # 12.4 so far + half of 20.0
    assert s["in_play"] == 1 and s["yet_to_play"] == 1
    assert starters[2]["game"]["state"] == "bye"
    assert _side("Opp", "", starters, total=30.5)["points"] == 30.5   # platform total wins when given


def test_live_aggregate_redzone_top_conflicts():
    from app.live import aggregate
    g = lambda st: {"state": st, "detail": "Q2 3:00"}
    results = [
        {"league": "A", "me": {"name": "Me", "starters": [
            {"name": "Star", "pos": "WR", "team": "KC", "points": 21.0, "game": g("in")},
            {"name": "Dud", "pos": "RB", "team": "BUF", "points": 2.0, "game": g("in")}]},
         "opp": {"name": "OppA", "starters": [
            {"name": "Enemy", "pos": "RB", "team": "KC", "points": 15.0, "game": g("in")}]}},
        {"league": "B", "me": {"name": "Me", "starters": [
            {"name": "Enemy", "pos": "RB", "team": "KC", "points": 15.0, "game": g("in")}]},
         "opp": {"name": "OppB", "starters": [
            {"name": "Star", "pos": "WR", "team": "KC", "points": 21.0, "game": g("in")}]}},
    ]
    status = {"KC": {"state": "in", "red_zone": True, "situation": "1st & Goal at BUF 4", "detail": "Q2 3:00"},
              "BUF": {"state": "in", "red_zone": False}}
    agg = aggregate(results, status)
    assert {r["name"] for r in agg["red_zone"]["mine"]} == {"Star", "Enemy"}   # both KC, both mine somewhere
    assert {r["name"] for r in agg["red_zone"]["opp"]} == {"Enemy", "Star"}
    assert agg["top"]["mine"][0]["name"] == "Star" and agg["top"]["mine"][0]["points"] == 21.0
    names = {c["name"]: c for c in agg["conflicts"]}
    assert set(names) == {"Star", "Enemy"}
    assert names["Star"]["have_in"] == ["A"] and names["Star"]["face_in"] == ["B"]


def test_live_feed_ranks_by_salience():
    from app.live import build_feed
    g_in = {"state": "in", "detail": "Q3 8:00"}
    g_pre = {"state": "pre", "detail": "4:25 PM"}
    close = {"platform": "sleeper", "league_id": "1", "league": "Close",
             "me": {"points": 60.0, "proj_remaining": 30.0, "in_play": 3, "yet_to_play": 2,
                    "starters": [{"name": "Jef", "pos": "WR", "team": "MIN", "points": 18.2, "game": g_in}]},
             "opp": {"points": 58.0, "proj_remaining": 28.0, "in_play": 2, "yet_to_play": 3, "starters": []}}
    blowout = {"platform": "sleeper", "league_id": "2", "league": "Blowout",
               "me": {"points": 120.0, "proj_remaining": 0.0, "in_play": 0, "yet_to_play": 0, "starters": []},
               "opp": {"points": 40.0, "proj_remaining": 0.0, "in_play": 0, "yet_to_play": 0, "starters": []}}
    dormant = {"platform": "espn", "league_id": "3", "league": "Later",
               "me": {"points": 0.0, "proj_remaining": 100.0, "in_play": 0, "yet_to_play": 9,
                      "starters": [{"name": "Q", "pos": "QB", "team": "LAC", "points": 0.0, "game": g_pre}]},
               "opp": {"points": 0.0, "proj_remaining": 95.0, "in_play": 0, "yet_to_play": 9, "starters": []}}
    extras = {"red_zone": {"mine": [{"name": "Jef"}], "opp": []}, "conflicts": [], "top": {"mine": [{"name": "Jef"}], "opp": []}}
    prev = {"Jef|WR": 11.0}   # Jef just went +7.2 since the last poll
    feed, snap, events, _ = build_feed([close, blowout, dormant], {}, extras, prev, [], now=1000.0)
    kinds = [(f["kind"], f.get("league_id")) for f in feed]
    assert kinds[0][0] == "redzone"
    assert kinds[1][0] == "score" and feed[1]["delta"] == 7.2 and feed[1]["mine"] == ["Close"]
    order = [k for k in kinds if k[0] == "matchup"]
    assert order[0][1] == "1" and order[1][1] == "3" and order[2][1] == "2"   # close+live > undecided > blowout
    assert kinds[-1] == ("matchup", "2")                      # a decided blowout sinks below the leaderboards
    assert [k[0] for k in kinds].index("top") < len(kinds) - 1
    assert snap["Jef|WR"] == 18.2 and len(events) == 1


def test_frac_remaining_from_clock():
    from app.live import frac_remaining
    assert frac_remaining("pre", 0, "") == 1.0
    assert frac_remaining("post", 4, "0:00") == 0.0
    assert frac_remaining("in", 3, "7:04") == round((900 + 424) / 3600, 3)   # Q3 7:04 -> ~0.368
    assert frac_remaining("in", 1, "15:00") == 1.0
    assert frac_remaining("in", 2, "0:00", "Halftime") == 0.5
    assert frac_remaining("in", 5, "10:00", "OT") == 0.08


def test_describe_delta_and_last_play_match():
    from app.live import describe_delta, match_last_play
    before = {"rec": 3, "rec_yd": 41, "rec_td": 0}
    after = {"rec": 4, "rec_yd": 64, "rec_td": 1}
    assert describe_delta(before, after) == "1 TD catch · +23 rec yds · +1 rec"
    assert describe_delta({}, {"pass_yd": 45, "pass_int": 1}) == "+45 pass yds · INT thrown"
    assert describe_delta(None, None) == ""
    status = {"NYG": {"last_play": {"text": "J.Dart pass short right to G.Pickens for 23 yards, TOUCHDOWN.", "athletes": ["George Pickens"], "score_value": 6}}}
    assert match_last_play(status, "NYG", "George Pickens") is not None
    assert match_last_play(status, "NYG", "Cam Skattebo") is None
    assert match_last_play(status, "DAL", "George Pickens") is None


def test_feed_attributes_bursts_from_stat_diff():
    from app.live import build_feed
    g_in = {"state": "in", "detail": "Q4 7:00"}
    res = [{"platform": "sleeper", "league_id": "1", "league": "L",
            "me": {"points": 50.0, "proj_remaining": 5.0, "in_play": 1, "yet_to_play": 0,
                   "starters": [{"sid": "77", "name": "George Pickens", "pos": "WR", "team": "DAL", "points": 18.2, "game": g_in}]},
            "opp": {"points": 40.0, "proj_remaining": 0.0, "in_play": 0, "yet_to_play": 0, "starters": []}}]
    extras = {"red_zone": {"mine": [], "opp": []}, "conflicts": [], "top": {"mine": [], "opp": []}}
    prev = {"George Pickens|WR": 10.0}
    prev_stats = {"George Pickens|WR": {"rec": 3, "rec_yd": 41}}
    live_stats = {"77": {"rec": 4, "rec_yd": 64, "rec_td": 1}}
    status = {"DAL": {"state": "in", "last_play": {"text": "J.Dart pass to G.Pickens for 23 yards, TOUCHDOWN.", "athletes": ["George Pickens"], "score_value": 6}}}
    feed, _, events, stats_now = build_feed(res, status, extras, prev, [], 1000.0, prev_stats, live_stats)
    ev = [f for f in feed if f["kind"] == "score"][0]
    assert ev["delta"] == 8.2
    assert ev["why"] == "1 TD catch · +23 rec yds · +1 rec"
    assert "TOUCHDOWN" in ev["play"]
    assert stats_now["George Pickens|WR"] == {"rec": 4, "rec_yd": 64, "rec_td": 1}
    # First sighting of a player's stat line: no fabricated whole-game "diff".
    feed2, _, _, _ = build_feed(res, status, extras, prev, [], 1000.0, {}, live_stats)
    assert [f for f in feed2 if f["kind"] == "score"][0]["why"] == ""


def test_median_block_and_verdict():
    from app.live import median_block
    mk = lambda n, pts, rem, left: {"name": n, "points": pts, "proj_remaining": rem, "in_play": left, "yet_to_play": 0}
    sides = [mk("a", 100, 0, 0), mk("b", 120, 0, 0), mk("me", 130, 0, 0), mk("d", 140, 0, 0)]
    m = median_block(sides, sides[2])
    assert m["now"] == 125 and m["verdict"] == "won" and m["margin_now"] == 5.0
    sides2 = [mk("a", 100, 0, 0), mk("b", 118, 20, 1), mk("me", 130, 0, 0), mk("d", 140, 0, 0)]
    m2 = median_block(sides2, sides2[2])
    assert m2["teams_left"] == 1 and m2["verdict"] == "close"
    sides3 = [mk("a", 100, 0, 0), mk("b", 105, 4, 1), mk("me", 160, 0, 0), mk("d", 110, 0, 0)]
    assert median_block(sides3, sides3[2])["verdict"] == "likely win"


def test_espn_qb_slot_zero_is_a_starter():
    from app.redraft import ESPN_SLOT, _slot_id
    assert _slot_id({"lineupSlotId": 0}) == 0 and ESPN_SLOT[0] == "QB"   # the regression: 0 is falsy
    assert _slot_id({"lineupSlotId": None}) == 20 and 20 not in ESPN_SLOT
    assert _slot_id({}) == 20


def _st(name, pos, slot, kick):
    return {"name": name, "pos": pos, "slot": slot, "kickoff": kick, "aav": 10}


def test_flex_late_puts_latest_kickoff_in_the_flex():
    from app.lineup import flex_late
    now = "2026-09-20T12:00Z"
    rows = flex_late([
        _st("EarlyWR", "WR", "FLEX", "2026-09-20T17:00Z"),
        _st("MondayWR", "WR", "WR", "2026-09-22T00:15Z"),
        _st("SundayRB", "RB", "RB", "2026-09-20T20:25Z"),
    ], now)
    slot = {r["name"]: r["slot"] for r in rows}
    assert slot == {"EarlyWR": "WR", "MondayWR": "FLEX", "SundayRB": "RB"}


def test_flex_late_prefers_broadest_seat_and_respects_eligibility():
    from app.lineup import flex_late
    now = "2026-09-20T12:00Z"
    rows = flex_late([
        _st("LateQB", "QB", "QB", "2026-09-22T00:15Z"),
        _st("EarlyQB", "QB", "SUPER_FLEX", "2026-09-20T17:00Z"),
        _st("LateTE", "TE", "TE", "2026-09-22T00:15Z"),
        _st("EarlyRB", "RB", "WRRB_FLEX", "2026-09-20T17:00Z"),   # a TE can't sit in WR/RB flex
    ], now)
    slot = {r["name"]: r["slot"] for r in rows}
    assert slot["LateQB"] == "SUPER_FLEX" and slot["EarlyQB"] == "QB"
    assert slot["LateTE"] == "TE" and slot["EarlyRB"] == "WRRB_FLEX"


def test_flex_late_never_moves_locked_or_unknown_players():
    from app.lineup import flex_late, flex_tips
    now = "2026-09-20T18:00Z"   # the 1pm flex has already kicked off
    cur = [
        _st("LockedWR", "WR", "FLEX", "2026-09-20T17:00Z"),
        _st("MondayWR", "WR", "WR", "2026-09-22T00:15Z"),
        _st("ByeRB", "RB", "RB", None),
    ]
    assert [r["slot"] for r in flex_late(cur, now)] == ["FLEX", "WR", "RB"]
    assert flex_tips(cur, now) == []


def test_flex_tips_describe_the_swap():
    from app.lineup import flex_tips
    tips = flex_tips([
        _st("EarlyWR", "WR", "FLEX", "2026-09-20T17:00Z"),
        _st("MondayWR", "WR", "WR", "2026-09-22T00:15Z"),
    ], "2026-09-20T12:00Z")
    assert len(tips) == 1
    assert (tips[0]["slot"], tips[0]["move_in"], tips[0]["move_out"], tips[0]["from_slot"]) == ("FLEX", "MondayWR", "EarlyWR", "WR")


def test_flex_tips_pair_each_partner_once_with_two_flex_seats():
    from app.lineup import flex_tips
    tips = flex_tips([
        _st("EarlyTE", "TE", "FLEX", "2026-09-20T17:00Z"),
        _st("EarlyRB", "RB", "FLEX", "2026-09-20T17:00Z"),
        _st("LateRB", "RB", "RB", "2026-09-22T00:15Z"),
        _st("LateTE", "TE", "TE", "2026-09-21T00:20Z"),
    ], "2026-09-20T12:00Z")
    assert sorted((t["move_in"], t["move_out"]) for t in tips) == [("LateRB", "EarlyRB"), ("LateTE", "EarlyTE")]


def test_sleeper_week_starters_prefer_the_matchup_entry():
    from app.lineup import sleeper_week_starters

    class Client:
        def get_matchups(self, league_id, week, ttl):
            return [{"roster_id": 2, "starters": ["9", "8"]}, {"roster_id": 5, "starters": ["1", "2"]}]
    roster = {"roster_id": 5, "starters": ["1", "3"]}          # roster list lags the set lineup
    assert sleeper_week_starters(Client(), "L", 3, roster) == ["1", "2"]

    class Down:
        def get_matchups(self, *a, **k):
            raise RuntimeError("sleeper down")
    assert sleeper_week_starters(Down(), "L", 3, roster) == ["1", "3"]


def test_live_win_prob_matches_sleepers_shape():
    from app.live import win_prob
    side = lambda pts, left: {"points": pts, "proj_remaining": left}
    assert win_prob(side(39.4, 35.7), side(102.3, 11.9)) <= 6          # Sleeper showed 1% (we say 4)
    assert win_prob(side(148.2, 43.7), side(91.5, 35.4)) >= 96         # Sleeper showed 98%
    assert 20 <= win_prob(side(60.7, 79.2), side(93.4, 71.0)) <= 32    # Sleeper showed 29%
    assert win_prob(side(100.0, 0), side(90.0, 0)) == 100              # decided: nobody left
    assert win_prob(side(90.0, 0), side(100.0, 0)) == 0
    assert win_prob(side(100.0, 0), side(90.0, 5)) <= 99               # opp still has a player
    assert win_prob(None, side(1, 1)) is None
