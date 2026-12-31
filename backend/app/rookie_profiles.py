"""
Prospect profiles for the rookie draft board.

A profile is one card per prospect that pulls together:
  - where the public boards have him (each board's rank, the consensus, and
    how far apart the boards are), from boards/rookies_<season>.csv
  - college production by season (stats and usage share) and his recruiting
    rank, from boards/rookie_profiles_<season>.json, which
    scripts/build_rookie_profiles.py builds from the CollegeFootballData API
  - an age estimate from his high school class (CFBD has no birth dates; a
    "born" date in the JSON wins when someone fills it in)
  - combine numbers, once the JSON has a "combine" block for him
  - links out to other sites for deeper reading

The JSON is optional: without it, the card still shows the board view and
the links, and says the college data isn't loaded yet.
"""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from urllib.parse import quote, quote_plus

from app.rookie_draft import BOARD_DIR, DEFAULT_SEASON, load_board

# Draft weekend, roughly, for age-at-draft. Late April of the class year.
DRAFT_MONTH_DAY = (4, 24)
# Typical age when a high school class graduates (mid-June of the class year).
HS_GRAD_AGE = 18.4

# The public boards the consensus is built from: (column suffix, label, page).
SF_BOARDS = [
    ("draftsharks", "DraftSharks", "https://www.draftsharks.com/article/2027-superflex-rookie-rankings"),
    ("dynastywolf", "Dynasty Wolf", "https://dynastywolf.com/2027-dynasty-rookie-rankings"),
    ("clutch", "Clutch Dynasty", "https://clutchdynastyco.com/rookie-rankings/2027/"),
    ("bigboard", "The Big Board", "https://www.thebigboard.gg/dynasty/rookie-rankings-2027"),
    ("dynastynerds", "Dynasty Nerds", "https://www.dynastynerds.com/dynasty/2027-rookie-big-board-7-0/"),
]
Q_BOARDS = [
    ("bigboard", "The Big Board", "https://www.thebigboard.gg/dynasty/rookie-rankings-2027"),
    ("draftsharks", "DraftSharks", "https://www.draftsharks.com/article/2027-rookie-rankings"),
]


def _rank(v) -> int | None:
    if v in (None, ""):
        return None
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=4)
def load_profiles(season: int = DEFAULT_SEASON) -> dict:
    """{player_key: profile data} from the built JSON, or {} if it isn't there yet."""
    path = BOARD_DIR / f"rookie_profiles_{season}.json"
    if not path.exists():
        return {}
    with path.open() as f:
        data = json.load(f)
    return data


def board_view(row: dict) -> dict:
    """Each board's rank for this player, plus the consensus and the spread."""
    raw = row.get("src") or {}
    sf = [
        {"board": label, "rank": _rank(raw.get(f"sf_{col}")), "url": url}
        for col, label, url in SF_BOARDS
    ]
    q = [
        {"board": label, "rank": _rank(raw.get(f"q_{col}")), "url": url}
        for col, label, url in Q_BOARDS
    ]
    # How far apart the boards are, relative to where he's ranked: a 6-spot
    # gap is wide for a top-5 pick and normal in the third round.
    spread = row.get("spread")
    if spread is None or row.get("sf_sources", 0) < 2:
        agreement = "thin"     # one board or none: not enough to say
    else:
        ratio = spread / max(row.get("sf_rank") or 1, 4)
        agreement = "tight" if ratio <= 0.35 else "some" if ratio <= 0.9 else "wide"
    return {"superflex": sf, "one_qb": q, "agreement": agreement}


def age_estimate(prof: dict, draft_year: int) -> dict | None:
    """Age at the draft: exact from 'born', else estimated from the HS class."""
    month, day = DRAFT_MONTH_DAY
    draft_day = date(draft_year, month, day)
    born = prof.get("born")
    if born:
        try:
            b = date.fromisoformat(born)
            age = (draft_day - b).days / 365.25
            return {"age": round(age, 1), "basis": "born", "born": born}
        except ValueError:
            pass
    hs_year = (prof.get("recruiting") or {}).get("year")
    if hs_year:
        # Class graduates mid-June; the draft is two months before that.
        age = HS_GRAD_AGE + (draft_year - int(hs_year)) - (6 - month) / 12
        return {"age": round(age, 1), "basis": "hs_class", "hs_class": int(hs_year)}
    return None


def _slug_name(name: str) -> str:
    keep = "".join(ch for ch in name if ch.isalnum() or ch in " -'.")
    return "-".join(p for p in keep.replace(".", "").replace("'", "").split() if p)


def links(player: str, pos: str, school: str) -> list[dict]:
    """
    Where to read more. 'kind' is 'profile' when the URL is built from the
    site's own player-page pattern (it can still miss, e.g. after a
    transfer), 'search' when it opens that site's search for his name.
    """
    school_slug = "".join(ch for ch in school if ch.isalnum())
    q = quote_plus(player)
    return [
        {
            "site": "NFL Draft Buzz",
            "what": "Scouting report and ratings",
            "kind": "profile",
            "url": f"https://www.nfldraftbuzz.com/Player/{quote(_slug_name(player))}-{pos}-{quote(school_slug)}",
        },
        {
            "site": "College Football Reference",
            "what": "Full college stats",
            "kind": "search",
            "url": f"https://www.sports-reference.com/cfb/search/search.fcgi?search={q}",
        },
        {
            "site": "247Sports",
            "what": "Recruiting profile and composite rating",
            "kind": "search",
            "url": "https://www.google.com/search?q=" + quote_plus(f'site:247sports.com "{player}" {school}'),
        },
        {
            "site": "ESPN",
            "what": "Bio, game logs and news",
            "kind": "search",
            "url": f"https://www.espn.com/search/_/q/{quote(player)}",
        },
        {
            "site": "YouTube",
            "what": "Highlights and film",
            "kind": "search",
            "url": "https://www.youtube.com/results?search_query=" + quote_plus(f"{player} {school} highlights"),
        },
    ]


def prospect_profile(key: str, season: int = DEFAULT_SEASON) -> dict | None:
    row = next((r for r in load_board(season) if r["key"] == key), None)
    if row is None:
        return None
    prof = load_profiles(season).get("players", {}).get(key) or {}
    meta = load_profiles(season).get("meta") or {}
    return {
        "key": key,
        "player": row["player"],
        "pos": row["pos"],
        "school": row["school"],
        "sf_rank": row["sf_rank"],
        "q_rank": row["q_rank"],
        "sf_best": row.get("sf_best"),
        "sf_worst": row.get("sf_worst"),
        "spread": row.get("spread"),
        "boards": board_view(row),
        "college": {
            "loaded": bool(prof),
            "built_at": meta.get("built_at"),
            "source": meta.get("source"),
            "bio": prof.get("bio"),
            "seasons": prof.get("seasons") or [],
            "recruiting": prof.get("recruiting"),
        },
        "age": age_estimate(prof, season),
        "combine": prof.get("combine"),
        "links": links(row["player"], row["pos"], row["school"]),
    }
