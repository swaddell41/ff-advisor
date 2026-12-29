"""
Rookie draft routes.

GET /api/rookie-draft/board  — consensus rookie big board (superflex + 1QB ranks)
GET /api/rookie-draft/plan   — my picks in each dynasty league + targets at each
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.api.me import _require_user_id
from app.db import get_connection
from app.rookie_draft import DEFAULT_SEASON, load_board, rookie_plan

router = APIRouter()


@router.get("/api/rookie-draft/board")
def get_rookie_board(season: int = DEFAULT_SEASON):
    rows = load_board(season)
    if not rows:
        raise HTTPException(status_code=404, detail=f"No rookie board for {season}")
    return {"season": season, "players": rows}


@router.get("/api/rookie-draft/plan")
def get_rookie_plan(season: int = DEFAULT_SEASON):
    uid = _require_user_id()
    conn = get_connection()
    try:
        return rookie_plan(conn, uid, season)
    finally:
        conn.close()
