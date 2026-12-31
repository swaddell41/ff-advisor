"""Prospect profile cards: board view, age estimate, links, and the CFBD build."""
from fastapi.testclient import TestClient

from app.main import app
from app.rookie_draft import load_board
from app.rookie_profiles import age_estimate, board_view, links, prospect_profile
from scripts.build_rookie_profiles import build


def test_board_rows_carry_each_boards_rank():
    smith = next(r for r in load_board(2027) if r["key"] == "jeremiahsmith")
    assert smith["src"]["sf_draftsharks"] == 1
    assert "sf_spread" not in smith["src"] and "q_sources" not in smith["src"]


def test_board_view_lists_every_board_and_agreement():
    row = {"sf_rank": 3, "spread": 1.0, "sf_sources": 5,
           "src": {"sf_draftsharks": 3, "sf_dynastywolf": 2, "q_bigboard": 19}}
    v = board_view(row)
    assert [b["board"] for b in v["superflex"]][:2] == ["DraftSharks", "Dynasty Wolf"]
    assert v["superflex"][0]["rank"] == 3 and v["superflex"][2]["rank"] is None
    assert v["one_qb"][0]["rank"] == 19
    assert v["agreement"] == "tight"
    assert board_view({**row, "spread": 12.0})["agreement"] == "wide"
    assert board_view({"sf_rank": 40, "spread": 20.0, "sf_sources": 3})["agreement"] == "some"
    assert board_view({"sf_rank": 90, "spread": None, "sf_sources": 1})["agreement"] == "thin"


def test_age_from_birth_date_beats_hs_class():
    a = age_estimate({"born": "2005-11-29", "recruiting": {"year": 2024}}, 2027)
    assert a == {"age": 21.4, "basis": "born", "born": "2005-11-29"}
    e = age_estimate({"recruiting": {"year": 2024}}, 2027)
    assert e["basis"] == "hs_class" and 21.0 <= e["age"] <= 21.4
    assert age_estimate({}, 2027) is None


def test_links_follow_site_patterns():
    by_site = {l["site"]: l for l in links("Drew Mestemaker", "QB", "Oklahoma State")}
    assert by_site["NFL Draft Buzz"]["url"] == "https://www.nfldraftbuzz.com/Player/Drew-Mestemaker-QB-OklahomaState"
    assert by_site["NFL Draft Buzz"]["kind"] == "profile"
    assert by_site["College Football Reference"]["url"].endswith("search.fcgi?search=Drew+Mestemaker")
    assert all(l["kind"] == "search" for s, l in by_site.items() if s != "NFL Draft Buzz")
    jr = links("Ryan Williams Jr.", "WR", "Alabama")[0]["url"]
    assert jr.endswith("/Player/Ryan-Williams-Jr-WR-Alabama")


def test_profile_without_college_data_still_has_board_and_links():
    p = prospect_profile("jeremiahsmith", 2027)
    assert p["player"] == "Jeremiah Smith" and p["sf_rank"] == 1
    assert len(p["boards"]["superflex"]) == 5
    assert len(p["links"]) == 5
    assert prospect_profile("nobodyatall", 2027) is None


def test_profile_endpoint():
    client = TestClient(app)
    r = client.get("/api/rookie-draft/profile/jeremiahsmith")
    assert r.status_code == 200 and r.json()["pos"] == "WR"
    assert client.get("/api/rookie-draft/profile/nobodyatall").status_code == 404


# --- build script, with a fake CFBD ---------------------------------------

def _fake_cfbd(calls):
    stats = {
        (2025, "receiving"): [
            {"playerId": "11", "player": "Jeremiah Smith", "position": "WR", "team": "Ohio State", "statType": "YDS", "stat": "1200"},
            {"playerId": "11", "player": "Jeremiah Smith", "position": "WR", "team": "Ohio State", "statType": "TD", "stat": "12"},
            {"playerId": "11", "player": "Jeremiah Smith", "position": "WR", "team": "Ohio State", "statType": "REC", "stat": "80"},
            {"playerId": "12", "player": "Carnell Tate", "position": "WR", "team": "Ohio State", "statType": "YDS", "stat": "800"},
            {"playerId": "12", "player": "Carnell Tate", "position": "WR", "team": "Ohio State", "statType": "TD", "stat": "4"},
            # Same name, other school: must not be matched to the board's Ohio State player.
            {"playerId": "99", "player": "Jeremiah Smith", "position": "WR", "team": "Toledo", "statType": "YDS", "stat": "50"},
        ],
        (2026, "receiving"): [
            {"playerId": "11", "player": "Jeremiah Smith", "position": "WR", "team": "Ohio State", "statType": "YDS", "stat": "1400"},
            {"playerId": "11", "player": "Jeremiah Smith", "position": "WR", "team": "Ohio State", "statType": "TD", "stat": "15"},
        ],
    }
    usage = {2026: [{"id": "11", "name": "Jeremiah Smith", "usage": {"overall": 0.24, "pass": 0.31, "rush": None}}]}
    recruits = {2024: [
        {"athleteId": "11", "name": "Jeremiah Smith", "year": 2024, "ranking": 1, "stars": 5, "rating": 0.9999,
         "position": "WR", "committedTo": "Ohio State", "school": "Chaminade-Madonna", "city": "Hollywood", "stateProvince": "FL"},
        {"athleteId": None, "name": "Another Guy", "year": 2024, "ranking": 5, "stars": 5, "rating": 0.99,
         "position": "WR", "committedTo": "Texas"},
    ]}

    def fetch(path, params):
        calls.append((path, params))
        if path == "/stats/player/season":
            return stats.get((params["year"], params["category"]), [])
        if path == "/player/usage":
            return usage.get(params["year"], [])
        if path == "/recruiting/players":
            return recruits.get(params["year"], [])
        if path == "/player/search":
            return []
        raise AssertionError(path)
    return fetch


def test_build_matches_by_name_and_school_and_keeps_hand_fields():
    board = [{"key": "jeremiahsmith", "player": "Jeremiah Smith", "school": "Ohio State", "pos": "WR"},
             {"key": "ghostplayer", "player": "Ghost Player", "school": "Nowhere", "pos": "RB"}]
    calls = []
    prev = {"players": {"jeremiahsmith": {"born": "2005-11-29", "combine": {"forty": 4.39}}}}
    out = build(board, _fake_cfbd(calls), 2027, prev)

    p = out["players"]["jeremiahsmith"]
    assert p["cfbd_id"] == "11"
    s25 = next(s for s in p["seasons"] if s["season"] == 2025)
    assert s25["receiving"]["yds"] == 1200 and s25["receiving"]["rec"] == 80
    # 1200 of the 2000 Ohio State receiving yards
    assert s25["receiving_share"]["yds"] == 0.6
    s26 = next(s for s in p["seasons"] if s["season"] == 2026)
    assert s26["usage"] == {"overall": 0.24, "pass": 0.31}
    assert p["recruiting"]["national_rank"] == 1 and p["recruiting"]["position_rank"] == 1
    assert p["bio"] == {"hometown": "Hollywood, FL"}
    assert p["born"] == "2005-11-29" and p["combine"] == {"forty": 4.39}

    assert "ghostplayer" not in out["players"]
    assert out["meta"]["unmatched"] == ["Ghost Player"]
    # Whole-country pulls, not one per player: 4 seasons x 3 categories + 4 usage + 5 classes + 1 search.
    assert len(calls) == 12 + 4 + 5 + 1
