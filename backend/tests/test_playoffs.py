"""Playoff status: alive only while the title is still winnable."""
from app.playoffs import espn_status, sleeper_status

# 6-team Sleeper bracket, round 1 (week 15): 3v6, 4v5; 1 and 2 on byes.
BRACKET_R1 = [
    {"r": 1, "m": 1, "t1": 3, "t2": 6, "w": None, "l": None},
    {"r": 1, "m": 2, "t1": 4, "t2": 5, "w": None, "l": None},
    {"r": 2, "m": 3, "t1": 1, "t2": None, "t2_from": {"w": 1}, "w": None, "l": None},
    {"r": 2, "m": 4, "t1": 2, "t2": None, "t2_from": {"w": 2}, "w": None, "l": None},
    {"r": 2, "m": 5, "t1": None, "t2": None, "t1_from": {"l": 1}, "t2_from": {"l": 2}, "w": None, "l": None, "p": 5},
    {"r": 3, "m": 6, "t1": None, "t2": None, "t1_from": {"w": 3}, "t2_from": {"w": 4}, "w": None, "l": None, "p": 1},
]


def test_sleeper_regular_season_is_alive():
    assert sleeper_status(BRACKET_R1, 9, week=12, playoff_week_start=15)["phase"] == "regular"
    assert sleeper_status(None, 9, week=14, playoff_week_start=15)["alive"]


def test_sleeper_seeded_and_bye_teams_alive():
    assert sleeper_status(BRACKET_R1, 3, 15, 15)["alive"]
    assert sleeper_status(BRACKET_R1, 1, 15, 15)["alive"]  # bye shows as round-2 t1


def test_sleeper_missed_playoffs():
    r = sleeper_status(BRACKET_R1, 7, 15, 15)
    assert not r["alive"] and r["label"] == "Missed playoffs"


def test_sleeper_loser_of_round_one_is_out_even_in_5th_place_game():
    b = [dict(g) for g in BRACKET_R1]
    b[0].update(w=3, l=6)
    b[4].update(t1=6, t2=5)
    assert not sleeper_status(b, 6, 16, 15)["alive"]
    assert sleeper_status(b, 3, 16, 15)["alive"]


def test_sleeper_no_bracket_yet_stays_alive():
    assert sleeper_status([], 7, 15, 15)["alive"]


def test_sleeper_finished_season():
    b = [dict(g) for g in BRACKET_R1]
    b[5].update(t1=1, t2=2, w=2, l=1)
    assert sleeper_status(b, 2, 17, 15)["label"] == "Champion"
    assert not sleeper_status(b, 1, 17, 15)["alive"]


def _espn(period, sched, seeds=None):
    return {
        "status": {"currentMatchupPeriod": period},
        "settings": {"scheduleSettings": {"matchupPeriodCount": 14, "playoffTeamCount": 4}},
        "teams": [{"id": t, "playoffSeed": s} for t, s in (seeds or {}).items()],
        "schedule": sched,
    }


def _m(period, home, away, tier, winner="UNDECIDED"):
    return {"matchupPeriodId": period, "home": {"teamId": home}, "away": {"teamId": away},
            "playoffTierType": tier, "winner": winner}


def test_espn_regular_season():
    assert espn_status(_espn(10, []), 1, 10)["phase"] == "regular"


def test_espn_alive_in_winners_bracket():
    d = _espn(15, [_m(15, 1, 4, "WINNERS_BRACKET"), _m(15, 5, 8, "LOSERS_CONSOLATION_LADDER")],
              {1: 1, 4: 4, 5: 5, 8: 8})
    assert espn_status(d, 1, 15)["alive"]
    assert not espn_status(d, 5, 15)["alive"]   # consolation doesn't count
    assert not espn_status(_espn(15, [], {6: 6}), 6, 15)["alive"]  # seeded out, no game listed


def test_espn_eliminated_after_loss():
    d = _espn(16, [_m(15, 1, 4, "WINNERS_BRACKET", "AWAY"), _m(16, 4, 2, "WINNERS_BRACKET"),
                   _m(16, 1, 3, "WINNERS_CONSOLATION_LADDER")], {1: 1, 2: 2, 3: 3, 4: 4})
    assert not espn_status(d, 1, 16)["alive"]
    assert espn_status(d, 4, 16)["alive"]
