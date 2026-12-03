"""统计接口：总览、知识点掌握度、错题本。"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Query

from ..services import analytics

router = APIRouter(prefix="/api/stats", tags=["stats"])


@router.get("/overview")
def overview() -> Dict[str, Any]:
    return analytics.overview()


@router.get("/knowledge")
def knowledge() -> Dict[str, Any]:
    items = analytics.kp_stats()
    return {"items": items, "weak": analytics.weak_kps(4)}


@router.get("/wrong")
def wrong(limit: int = 100, kp: Optional[str] = None) -> Dict[str, Any]:
    return {"items": analytics.wrong_questions(limit, kp)}
