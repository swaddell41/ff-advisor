"""Season check: luck, health, schedule, outlook, verdict."""
from app.season import analyze, health, simulate, strengths


def _league(n=4):
    return {i: f"T{i}" for i in range(1, n + 1)}


def _games():
    # 4 teams, 2 completed weeks (week 3 current), 3 more scheduled.
    # T1 scores most every week but drew T2 twice... and lost both by a hair.
    return [
        {"week": 1, "a": 1, "b": 2, "a_pts": 120.0, "b_pts": 121.0},
        {"week": 1, "a": 3, "b": 4, "a_pts": 90.0, "b_pts": 80.0},
        {"week": 2, "a": 1, "b": 2, "a_pts": 130.0, "b_pts": 131.0},
        {"week": 2, "a": 3, "b": 4, "a_pts": 85.0, "b_pts": 95.0},
        {"week": 3, "a": 1, "b": 3}, {"week": 3, "a": 2, "b": 4},
        {"week": 4, "a": 1, "b": 4}, {"week": 4, "a": 2, "b": 3},
        {"week": 5, "a": 1, "b": 2}, {"week": 5, "a": 3, "b": 4},
    ]


def _records():
    return {1: (0, 2, 0, 250.0), 2: (2, 0, 0, 252.0), 3: (1, 1, 0, 175.0), 4: (1, 1, 0, 175.0)}


def test_unlucky_team_is_told_to_hold():
    r = analyze(teams=_league(), games=_games(), records=_records(), me=1, week=3,
                playoff_teams=2, reg_end=5, median_match=False, lineup_res=None)
    assert r["record"]["wins"] == 0 and r["record"]["rank"] == 4
    assert r["allplay"]["wins"] == 4 and r["allplay"]["losses"] == 2     # beat T3/T4 both weeks, lost to T2 twice
    assert r["exp_wins"] == 1.3 and r["luck"] == -1.3
    assert r["close_losses"] == 2
    assert r["verdict"]["state"] == "unlucky"
    assert r["sos"]["faced_rank"] == 1                                    # faced the best team twice
    assert [g["opp"] for g in r["sos"]["remaining"]] == ["T3", "T4", "T2"]
    assert r["outlook"]["odds"] > 30                                      # strong scorer, still alive


def test_bad_and_unlucky_are_different():
    recs = _records(); recs[3] = (0, 2, 0, 175.0); recs[4] = (2, 0, 0, 175.0)
    g = _games()
    g[1]["a_pts"], g[1]["b_pts"] = 80.0, 90.0      # T3 now lost both, scoring least
    r = analyze(teams=_league(), games=g, records=recs, me=3, week=3,
                playoff_teams=2, reg_end=5, median_match=False, lineup_res=None)
    assert r["verdict"]["state"] == "panic"
    assert r["allplay"]["wins"] == 0


def test_cruising_and_early():
    r = analyze(teams=_league(), games=_games(), records=_records(), me=2, week=3,
                playoff_teams=2, reg_end=5, median_match=False, lineup_res=None)
    assert r["verdict"]["state"] == "cruising" and r["in_playoffs"]
    r0 = analyze(teams=_league(), games=[g for g in _games() if g["week"] >= 3],
                 records={i: (0, 0, 0, 0.0) for i in range(1, 5)}, me=1, week=1,
                 playoff_teams=2, reg_end=5, median_match=False, lineup_res=None)
    assert r0["verdict"]["state"] == "early"


def test_health_deficit_uses_healthy_projection_and_lists_who():
    lineup_res = {
        "optimal_total": 20.0, "slots": ["RB", "RB"],
        "optimal": [{"name": "A", "pos": "RB", "aav": 12.0, "healthy_wk": 12.0, "injury": "ACTIVE", "slot": "RB"},
                    {"name": "B", "pos": "RB", "aav": 8.0, "healthy_wk": 8.0, "injury": "ACTIVE", "slot": "RB"}],
        "bench": [{"name": "Star", "pos": "RB", "aav": 0.0, "healthy_wk": 18.0, "injury": "OUT", "season": 220},
                  {"name": "Gone", "pos": "RB", "aav": 0.0, "healthy_wk": 0.0, "injury": "INJURY_RESERVE"}],
    }
    h = health(lineup_res)
    assert h["healthy_proj"] == 30.0 and h["deficit"] == 10.0
    assert [x["name"] for x in h["injured"]] == ["Star"]        # season-long IR with no projection is not "coming back"


def test_injured_verdict_when_health_moves_the_odds():
    lineup_res = {
        "optimal_total": 100.0, "slots": ["RB"],
        "optimal": [{"name": "A", "pos": "RB", "aav": 100.0, "healthy_wk": 100.0, "injury": "ACTIVE", "slot": "RB"}],
        "bench": [{"name": "Star", "pos": "RB", "aav": 0.0, "healthy_wk": 140.0, "injury": "OUT"}],
    }
    r = analyze(teams=_league(), games=_games(), records=_records(), me=4, week=3,
                playoff_teams=2, reg_end=5, median_match=False, lineup_res=lineup_res)
    assert r["health"]["deficit"] == 40.0
    assert r["outlook"]["odds_healthy"] > r["outlook"]["odds"]


def test_median_match_counts_both_games_in_simulation():
    st, avg, sd = strengths({1: [120.0], 2: [100.0], 3: [90.0], 4: [80.0]})
    recs = {i: (0, 0, 0, 0.0) for i in range(1, 5)}
    fut = [{"week": 3, "a": 1, "b": 2}, {"week": 3, "a": 3, "b": 4}]
    plain = simulate(recs, fut, st, sd, 2, 1, False, seed=1, sims=300)
    med = simulate(recs, fut, st, sd, 2, 1, True, seed=1, sims=300)
    assert med["proj_wins"] > plain["proj_wins"]
    assert med["proj_wins"] <= 2.0 and plain["proj_wins"] <= 1.0


def test_simulation_is_deterministic_for_a_seed():
    st, avg, sd = strengths({1: [120.0, 110.0], 2: [100.0, 105.0]})
    recs = {1: (1, 1, 0, 230.0), 2: (1, 1, 0, 205.0)}
    fut = [{"week": 3, "a": 1, "b": 2}]
    assert simulate(recs, fut, st, sd, 1, 1, False, seed=7) == simulate(recs, fut, st, sd, 1, 1, False, seed=7)


def test_median_league_is_detected_from_two_results_per_week():
    recs = {1: (0, 4, 0, 250.0), 2: (4, 0, 0, 252.0), 3: (2, 2, 0, 175.0), 4: (2, 2, 0, 175.0)}
    r = analyze(teams=_league(), games=_games(), records=recs, me=1, week=3,
                playoff_teams=2, reg_end=5, median_match=False, lineup_res=None)
    assert r["median_match"] is True
    assert r["weekly"][0]["median_result"] == "W"       # 120 vs median 105
    assert r["exp_wins"] == 2.7                          # all-play .667 x 4 games
