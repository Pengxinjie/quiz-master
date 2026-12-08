"""元数据接口：考试、知识点、题型、总量、AI 状态。"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Query

from .. import db
from ..config import APP_NAME, APP_VERSION
from ..services import analytics, llm

router = APIRouter(prefix="/api", tags=["meta"])

TYPE_LABEL = {"single": "单选题", "multiple": "多选题", "judge": "判断题",
              "blank": "填空题", "short": "简答题"}
DIFF_LABEL = {"easy": "简单", "medium": "中等", "hard": "较难"}
VERIFY_LABEL = {"verified": "原文可查", "keyed": "题库口径", "flagged": "存在瑕疵",
                "corrected": "已更正", "ai": "AI 扩写·待核对", "custom": "手动录入",
                "import": "批量导入"}


@router.get("/meta")
def meta(exam: Optional[str] = Query(None, description="考试 id，缺省用当前激活考试")) -> Dict[str, Any]:
    eid = db.resolve_exam(exam)
    kps = analytics.kp_stats(eid)
    counts = {r["kp_id"]: r["c"] for r in db.query(
        "SELECT kp_id, COUNT(*) c FROM questions WHERE exam_id=? GROUP BY kp_id", (eid,))}
    origins = {r["origin"]: r["c"] for r in db.query(
        "SELECT origin, COUNT(*) c FROM questions WHERE exam_id=? GROUP BY origin", (eid,))}
    verify = {r["verify_status"]: r["c"] for r in db.query(
        "SELECT verify_status, COUNT(*) c FROM questions WHERE exam_id=? GROUP BY verify_status", (eid,))}
    types = {r["type"]: r["c"] for r in db.query(
        "SELECT type, COUNT(*) c FROM questions WHERE exam_id=? GROUP BY type", (eid,))}
    settings = db.get_settings()
    exams = db.list_exams()
    return {
        "app": {"name": APP_NAME, "version": APP_VERSION},
        "exam": {
            "active": eid,
            "name": (db.get_exam(eid)["name"] if db.get_exam(eid) else ""),
            "items": [
                {"id": e["id"], "name": e["name"], "question_count": int(e["question_count"] or 0)}
                for e in exams
            ],
        },
        "knowledge_points": [
            {**k, "question_count": counts.get(k["id"], 0)} for k in kps
        ],
        "types": [
            {"value": k, "label": v, "count": int(types.get(k, 0) or 0)}
            for k, v in TYPE_LABEL.items()
        ],
        "difficulties": [{"value": k, "label": v} for k, v in DIFF_LABEL.items()],
        "verify_labels": VERIFY_LABEL,
        "verify_counts": verify,
        "origins": origins,
        "ai": {
            "provider": settings.get("provider"),
            "local_model": settings.get("local_model"),
            "api_model": settings.get("api_model"),
            "local_think": settings.get("local_think"),
        },
    }


@router.get("/health")
async def health() -> Dict[str, Any]:
    cfg = llm.load_config()
    probe = await llm.probe(cfg)
    total = db.query_one("SELECT COUNT(*) c FROM questions")
    return {
        "status": "ok",
        "questions": int(total["c"]) if total else 0,
        "ai": probe,
    }
