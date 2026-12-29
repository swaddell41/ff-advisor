"""Rookie draft planner: board, pick order, ownership, availability, targets."""
import sqlite3

from app.rookie_draft import (
    availability,
    board_for,
    draft_slots,
    finish_order,
    league_format,
    league_plan,
    load_board,
    pick_owners,
    plan_targets,
    player_key,
)


def _roster(rid, wins, pf, owner=None):
    return {"roster_id": rid, "owner_id": owner or f"u{rid}",
            "settings": {"wins": wins, "losses": 13 - wins, "ties": 0, "fpts": pf}}


# 6 teams: 1-4 make a 4-team bracket, 5 and 6 miss.
ROSTERS = [
    _roster(1, 11, 1900), _roster(2, 9, 1800), _roster(3, 8, 1750),
    _roster(4, 7, 1600), _roster(5, 5, 1500), _roster(6, 3, 1400),
]
BRACKET_DONE = [
    {"r": 1, "m": 1, "t1": 1, "t2": 4, "w": 4, "l": 1},
    {"r": 1, "m": 2, "t1": 2, "t2": 3, "w": 2, "l": 3},
    {"r": 2, "m": 3, "t1": 4, "t2": 2, "w": 2, "l": 4, "p": 1},
    {"r": 2, "m": 4, "t1": 1, "t2": 3, "w": 3, "l": 1, "p": 3},
]


def test_board_loads_with_both_formats():
    rows = load_board(2027)
    assert len(rows) > 100
    sf = board_for("sf")
    q = board_for("1qb")
    assert [r["rank"] for r in sf[:5]] == [1, 2, 3, 4, 5]
    # QBs fall on the 1QB board.
    top_qb_sf = next(r for r in sf if r["pos"] == "QB")
    top_qb_q = next(r for r in q if r["player"] == top_qb_sf["player"])
    assert top_qb_q["rank"] > top_qb_sf["rank"]
    assert len({r["key"] for r in sf}) == len(sf)


def test_player_key_matches_board_keys():
    assert player_key("Eric Singleton Jr.") == "ericsingleton"
    assert player_key("Isaiah Sategna III") == "isaiahsategna"
    assert player_key("Trey'Dez Green") == "treydezgreen"


def test_league_format():
    assert league_format({"roster_positions": ["QB", "RB", "SUPER_FLEX"]}) == "sf"
    assert league_format({"roster_positions": ["QB", "QB", "RB"]}) == "sf"
    assert league_format({"roster_positions": ["QB", "RB", "WR", "FLEX"]}) == "1qb"


def test_finish_order_uses_bracket_then_record():
    ids, decided = finish_order(ROSTERS, BRACKET_DONE)
    assert decided
    assert ids == [2, 4, 3, 1, 5, 6]


def test_finish_order_without_bracket_is_standings():
    ids, decided = finish_order(ROSTERS, [])
    assert not decided and ids == [1, 2, 3, 4, 5, 6]


def test_projected_slots_reverse_finish():
    slots, basis = draft_slots(ROSTERS, None, BRACKET_DONE)
    assert basis == "final"
    assert slots == {1: 6, 2: 5, 3: 1, 4: 3, 5: 4, 6: 2}


def test_set_order_from_sleeper_wins():
    draft = {"slot_to_roster_id": {"1": 3, "2": 1, "3": 2, "4": 4, "5": 5, "6": 6}}
    slots, basis = draft_slots(ROSTERS, draft, BRACKET_DONE)
    assert basis == "set" and slots[1] == 3


def test_set_order_from_draft_order_by_user():
    draft = {"draft_order": {f"u{i}": 7 - i for i in range(1, 7)}}
    slots, basis = draft_slots(ROSTERS, draft, None)
    assert basis == "set" and slots == {6: 1, 5: 2, 4: 3, 3: 4, 2: 5, 1: 6}


def test_pick_owners_applies_trades_for_the_season_only():
    slots = {1: 6, 2: 5, 3: 1, 4: 3, 5: 4, 6: 2}
    traded = [
        {"season": "2027", "round": 1, "roster_id": 6, "owner_id": 1},
        {"season": "2028", "round": 1, "roster_id": 5, "owner_id": 1},
        {"season": "2027", "round": 2, "roster_id": 1, "owner_id": 4},
    ]
    picks = pick_owners(slots, 3, traded, 2027)
    mine = [(p["round"], p["slot"], p["overall"]) for p in picks if p["owner_roster_id"] == 1]
    assert mine == [(1, 1, 1), (1, 3, 3), (3, 3, 15)]


def test_snake_reverses_even_rounds():
    slots = {1: 6, 2: 5, 3: 1, 4: 3, 5: 4, 6: 2}
    picks = pick_owners(slots, 2, [], 2027, snake=True)
    r2_first = next(p for p in picks if p["overall"] == 7)
    assert r2_first["original_roster_id"] == 2


def test_availability_falls_with_pick_number():
    early = availability(10, 2, 5)
    on_time = availability(10, 2, 10)
    late = availability(10, 2, 18)
    assert early > on_time > late
    assert 0.4 < on_time < 0.6
    assert availability(3, 0, 1) == 1.0


def _board(n=20):
    pos = ["WR", "RB", "QB", "TE"]
    return [{"player": f"P{i}", "pos": pos[i % 4], "school": "X", "key": f"p{i}",
             "rank": i, "spread": 2.0} for i in range(1, n + 1)]


def test_targets_are_likely_there_and_not_repeated():
    my = [{"round": 1, "slot": 5, "overall": 5}, {"round": 1, "slot": 6, "overall": 6}]
    plan = plan_targets(_board(), my)
    first, second = plan
    assert all(t["p_available"] >= 0.35 for t in first["targets"])
    assert first["targets"][0]["player"] != second["targets"][0]["player"]
    assert all(a["p_available"] >= 0.5 for a in first["available"])


def test_need_nudges_target_order():
    my = [{"round": 1, "slot": 6, "overall": 6}]
    base = plan_targets(_board(), my)[0]["targets"]
    pos_second = base[1]["pos"]
    nudged = plan_targets(_board(), my, needs={pos_second: 0.5, base[0]["pos"]: -0.5})[0]["targets"]
    assert nudged[0]["pos"] == pos_second


def test_drafted_players_drop_and_ranks_rebase():
    my = [{"round": 1, "slot": 4, "overall": 4}]
    drafted = {"p1", "p2", "p3"}
    plan = plan_targets(_board(), my, drafted_keys=drafted, picks_made=3)[0]
    names = [a["player"] for a in plan["available"]]
    assert "P1" not in names and names[0] == "P4"
    assert plan["available"][0]["p_available"] == 1.0


class FakeClient:
    def __init__(self, data):
        self.data = data

    def _get(self, path, ttl=None):
        return self.data.get(path, [])

    def get_league(self, lid):
        return self._get(f"/v1/league/{lid}")

    def get_league_rosters(self, lid, ttl=None):
        return self._get(f"/v1/league/{lid}/rosters")

    def get_league_users(self, lid):
        return self._get(f"/v1/league/{lid}/users")

    def get_league_drafts(self, lid):
        return self._get(f"/v1/league/{lid}/drafts")

    def get_traded_picks(self, lid):
        return self._get(f"/v1/league/{lid}/traded_picks")


def _conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    return c


def test_league_plan_end_to_end_projected():
    lid = "L26"
    data = {
        f"/v1/league/{lid}": {"league_id": lid, "name": "Dynasty Dogs", "season": "2026",
                              "roster_positions": ["QB", "RB", "WR", "SUPER_FLEX"],
                              "settings": {"type": 2, "draft_rounds": 3}},
        f"/v1/league/{lid}/rosters": ROSTERS,
        f"/v1/league/{lid}/users": [{"user_id": f"u{i}", "display_name": f"Mgr{i}"} for i in range(1, 7)],
        f"/v1/league/{lid}/drafts": [{"season": "2026", "status": "complete", "draft_id": "d26"}],
        f"/v1/league/{lid}/traded_picks": [{"season": "2027", "round": 1, "roster_id": 6, "owner_id": 1}],
        f"/v1/league/{lid}/winners_bracket": BRACKET_DONE,
        "/v1/user/u1/leagues/nfl/2027": [],
    }
    plan = league_plan(_conn(), FakeClient(data), "u1", lid, 2027)
    assert plan["format"] == "sf" and plan["order_basis"] == "final"
    assert plan["teams"] == 6 and plan["rounds"] == 3
    overall = [p["overall"] for p in plan["my_picks"]]
    assert overall == [1, 3, 9, 15]
    assert plan["my_picks"][0]["via"] == "Mgr6"
    assert plan["my_picks"][0]["targets"][0]["rank"] == 1


def test_league_plan_follows_renewed_league():
    old, new = "L26", "L27"
    data = {
        f"/v1/league/{old}": {"league_id": old, "name": "Dynasty Dogs", "season": "2026",
                              "roster_positions": ["QB", "FLEX"], "settings": {"type": 2}},
        f"/v1/league/{old}/rosters": ROSTERS,
        f"/v1/league/{old}/winners_bracket": BRACKET_DONE,
        "/v1/user/u1/leagues/nfl/2027": [{"league_id": new, "previous_league_id": old,
                                          "season": "2027", "roster_positions": ["QB", "FLEX"],
                                          "settings": {"draft_rounds": 2}}],
        f"/v1/league/{new}/rosters": ROSTERS,
        f"/v1/league/{new}/users": [],
        f"/v1/league/{new}/drafts": [{"season": "2027", "status": "pre_draft", "draft_id": "d27",
                                     "type": "linear", "settings": {"rounds": 2},
                                     "slot_to_roster_id": {str(i): 7 - i for i in range(1, 7)}}],
        f"/v1/league/{new}/traded_picks": [],
    }
    plan = league_plan(_conn(), FakeClient(data), "u1", old, 2027)
    assert plan["draft_league_id"] == new
    assert plan["format"] == "1qb" and plan["order_basis"] == "set"
    assert [p["overall"] for p in plan["my_picks"]] == [6, 12]


def test_redraft_league_is_skipped():
    data = {"/v1/league/R": {"league_id": "R", "name": "Work league", "settings": {"type": 0}}}
    assert "skipped" in league_plan(_conn(), FakeClient(data), "u1", "R", 2027)
