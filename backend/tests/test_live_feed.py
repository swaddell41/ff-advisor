"""Just-happened feed: only real plays, compared league by league."""
from app.live import build_feed


def _st(name, pts, state="in"):
    return {"name": name, "pos": "WR", "team": "SF", "points": pts, "game": {"state": state, "detail": ""}}


def _m(lid, league, mine):
    return {"platform": "sleeper", "league_id": lid, "league": league,
            "me": {"starters": mine, "points": 0, "proj_remaining": 0}, "opp": None}


def _events(feed):
    return [f for f in feed if f["kind"] == "score"]


def _poll(results, prev, events=None, now=1000.0):
    feed, snap, events, _ = build_feed(results, {}, {}, prev, events or [], now)
    return _events(feed), snap, events


def test_dropping_a_differently_scored_league_is_not_a_play():
    ppr = _m("1", "PPR league", [_st("Mike Evans", 15.6, "post")])
    half = _m("2", "Half league", [_st("Mike Evans", 13.1, "post")])
    _, snap, ev = _poll([ppr, half], {})
    events, _, _ = _poll([half], snap, ev, now=1030.0)
    assert events == []


def test_real_play_in_a_live_game_is_reported():
    _, snap, ev = _poll([_m("1", "L", [_st("Stefon Diggs", 9.1)])], {})
    events, _, _ = _poll([_m("1", "L", [_st("Stefon Diggs", 12.4)])], snap, ev, now=1030.0)
    assert len(events) == 1 and events[0]["delta"] == 3.3 and events[0]["mine"] == ["L"]


def test_correction_to_an_already_final_game_is_skipped():
    _, snap, ev = _poll([_m("1", "L", [_st("Luther Burden III", 23.2, "post")])], {})
    events, _, _ = _poll([_m("1", "L", [_st("Luther Burden III", 18.2, "post")])], snap, ev, now=1030.0)
    assert events == []


def test_last_play_of_a_game_that_just_ended_still_counts():
    _, snap, ev = _poll([_m("1", "L", [_st("Christian Watson", 4.0, "in")])], {})
    events, _, _ = _poll([_m("1", "L", [_st("Christian Watson", 10.0, "post")])], snap, ev, now=1030.0)
    assert len(events) == 1 and events[0]["delta"] == 6.0
