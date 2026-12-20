"""Play-by-play feed: real ESPN plays (tests/fixtures/espn_plays.json) parsed,
priced per league, and matched to starters."""
import json
from pathlib import Path

from app.plays import (DEFAULT_SCORING, describe, espn_scoring, feed_items, parse_play, points,
                       sleeper_scoring)

FX = json.loads((Path(__file__).parent / "fixtures" / "espn_plays.json").read_text())


def parse(name, teams=None):
    p = FX[name]
    off = p["start"]["team"]["$ref"].split("/teams/")[1].split("?")[0]
    return parse_play(p, teams or (off, "999"))


def test_no_play_and_incompletions_drop():
    assert parse("no_play") is None          # penalty wiped it out
    assert parse("incomplete") is None       # nothing to score


def test_reception_credits_passer_and_receiver():
    r = parse("reception")
    lines = sorted(r["stats"].values(), key=len)
    assert lines == [{"pass_yd": 5}, {"rec": 1, "rec_yd": 5}]
    assert r["ts"] > 0 and r["offense"] and r["defense"] == "999"


def test_touchdown_with_extra_point_and_two_point_pass():
    r = parse("pass_td")
    assert {"pass_yd": 38, "pass_td": 1} in r["stats"].values()
    assert {"rec": 1, "rec_yd": 38, "rec_td": 1} in r["stats"].values()
    assert {"xpm": 1} in r["stats"].values()
    r2 = parse("pass_td_2pt_pass")
    assert {"pass_yd": 14, "pass_td": 1, "pass_2pt": 1} in r2["stats"].values()
    assert {"rec_2pt": 1} in r2["stats"].values()
    r3 = parse("rush_td_2pt_fail")
    assert list(r3["stats"].values()) == [{"rush_yd": 46, "rush_td": 1}]


def test_yards_come_from_the_play_not_penalty_adjusted_yardage():
    r = parse("taunt_rush")                  # ESPN statYardage says -22
    assert list(r["stats"].values()) == [{"rush_yd": 8}]


def test_turnovers_credit_the_defense():
    r = parse("interception")
    assert list(r["stats"].values()) == [{"pass_int": 1}] and r["def"] == {"int": 1} and r["turnover"]
    r = parse("sack_fumble")
    assert r["def"] == {"sack": 1, "fum_rec": 1} and list(r["stats"].values()) == [{"fum_lost": 1}]
    r = parse("fumble_return_td")
    assert r["def"] == {"fum_rec": 1, "def_td": 1}
    assert {"rec": 1, "rec_yd": 9, "fum_lost": 1} in r["stats"].values()


def test_points_follow_each_leagues_scoring():
    catch = {"rec": 1, "rec_yd": 25}
    ppr = sleeper_scoring({**DEFAULT_SCORING, "rec": 1})
    half = sleeper_scoring({**DEFAULT_SCORING, "rec": 0.5})
    assert points(catch, ppr) == 3.5 and points(catch, half) == 3.0
    te_prem = sleeper_scoring({**DEFAULT_SCORING, "rec": 1, "bonus_rec_te": 0.5})
    assert points(catch, te_prem, "TE") == 4.0 and points(catch, te_prem, "WR") == 3.5
    assert points({"fg": 33}, DEFAULT_SCORING) == 3 and points({"fg": 52}, DEFAULT_SCORING) == 5
    espn = espn_scoring({"scoringSettings": {"scoringItems": [
        {"statId": 53, "points": 1}, {"statId": 42, "points": 0.1}, {"statId": 74, "points": 5}]}})
    assert points(catch, espn) == 3.5 and points({"fg": 55}, espn) == 5
    assert espn_scoring({}) == DEFAULT_SCORING


def test_describe():
    assert describe({"rec": 1, "rec_yd": 38, "rec_td": 1}) == "TD catch"
    assert describe({"rush_yd": 8}) == "8-yd run"
    assert describe({"sack": 1, "fum_rec": 1}) == "fumble recovery · sack"


def _res(league, scoring, mine=(), opp=()):
    side = lambda sts: {"starters": list(sts), "points": 0, "proj_remaining": 0}
    return {"platform": "sleeper", "league_id": league, "league": league, "scoring": scoring,
            "me": side(mine), "opp": side(opp)}


def test_feed_matches_starters_across_leagues():
    r = parse("pass_td")
    qb, wr = [k for k, v in r["stats"].items() if "pass_td" in v][0], [k for k, v in r["stats"].items() if "rec_td" in v][0]
    g = {"state": "in", "detail": "Q2"}
    wr_row = {"eid": wr, "name": "K. Coleman", "pos": "WR", "team": "MIA", "points": 12.0, "game": g}
    qb_row = {"eid": qb, "name": "M. Willis", "pos": "QB", "team": "MIA", "points": 20.0, "game": g}
    ppr = sleeper_scoring({**DEFAULT_SCORING, "rec": 1})
    results = [_res("PPR", ppr, mine=[wr_row]), _res("Std", DEFAULT_SCORING, opp=[wr_row, qb_row])]
    items = {i["name"]: i for i in feed_items([r], results, {}, r["ts"] + 60)}
    wr_item = items["K. Coleman"]
    assert wr_item["mine"] == ["PPR"] and wr_item["opp"] == ["Std"]
    assert {b["league"]: b["pts"] for b in wr_item["by_league"]} == {"PPR": 10.8, "Std": 9.8}
    assert wr_item["delta"] == 10.8 and wr_item["why"] == "TD catch" and "TOUCHDOWN" in wr_item["play"]
    assert items["M. Willis"]["opp"] == ["Std"] and items["M. Willis"]["delta"] == 5.5


def test_feed_skips_small_plays_but_keeps_turnovers_and_defense():
    small = parse("reception")
    rec_id = [k for k, v in small["stats"].items() if "rec" in v][0]
    row = {"eid": rec_id, "name": "J. Smith", "pos": "TE", "team": "GB", "points": 3.0, "game": {}}
    assert feed_items([small], [_res("L", DEFAULT_SCORING, mine=[row])], {}, small["ts"]) == []
    sack = parse("sack_fumble", ("34", "30"))       # HOU ball, JAX defense
    dst = {"name": "Jaguars D/ST", "pos": "DST", "team": "JAX", "points": 9.0, "game": {}}
    items = feed_items([sack], [_res("L", DEFAULT_SCORING, mine=[dst])], {"JAX": "30", "HOU": "34"}, sack["ts"])
    assert len(items) == 1 and items[0]["delta"] == 3.0 and items[0]["mine"] == ["L"]
