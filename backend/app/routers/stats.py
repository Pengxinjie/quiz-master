"""统计接口：总览、知识点掌握度、错题本（均可按考试过滤）。"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Query

from ..services import analytics

router = APIRouter(prefix="/api/stats", tags=["stats"])


@router.get("/overview")
def overview(exam: Optional[str] = Query(None, description="考试 id，缺省用当前激活考试")) -> Dict[str, Any]:
    return analytics.overview(exam)


@router.get("/knowledge")
def knowledge(exam: Optional[str] = None) -> Dict[str, Any]:
    items = analytics.kp_stats(exam)
    return {"items": items, "weak": analytics.weak_kps(4, exam)}


@router.get("/wrong")
def wrong(limit: int = 100, kp: Optional[str] = None, exam: Optional[str] = None) -> Dict[str, Any]:
    return {"items": analytics.wrong_questions(limit, kp, exam)}


@router.get("/partial")
def partial(limit: int = 200, exam: Optional[str] = None) -> Dict[str, Any]:
    """多选题少选清单：最近一次只选了部分正确项。"""
    return analytics.partial_multiple(limit, exam)
