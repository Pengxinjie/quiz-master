"""题目反馈：练习者认为题干 / 选项 / 答案 / 解析有问题时，把意见留在题库里。"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException

from .. import db
from ..schemas import FeedbackCreate, FeedbackStatus

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

KIND_LABEL = {
    "stem": "题干有问题",
    "option": "选项有问题",
    "answer": "答案不对",
    "explain": "解析不清楚",
    "other": "其他问题",
}


def _row_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "question_id": row["question_id"],
        "kind": row["kind"],
        "kind_label": KIND_LABEL.get(row["kind"], "其他问题"),
        "content": row["content"],
        "user_answer": row["user_answer"] or "",
        "status": row["status"],
        "created_at": row["created_at"],
        "stem": row["stem"] if "stem" in row.keys() else "",
        "question_type": row["qtype"] if "qtype" in row.keys() else "",
        "kp_id": row["kp_id"] if "kp_id" in row.keys() else "",
    }


@router.get("")
def list_feedback(status: str = "", limit: int = 100) -> Dict[str, Any]:
    rows = db.list_feedback(status, limit)
    items = [_row_dict(r) for r in rows]
    counts = {r["status"]: r["c"] for r in db.query(
        "SELECT status, COUNT(*) c FROM question_feedback GROUP BY status")}
    return {"items": items, "counts": counts, "kinds": KIND_LABEL}


@router.post("")
def create_feedback(payload: FeedbackCreate) -> Dict[str, Any]:
    if not db.query_one("SELECT id FROM questions WHERE id=?", (payload.question_id,)):
        raise HTTPException(404, "题目不存在")
    kind = payload.kind if payload.kind in KIND_LABEL else "other"
    content = (payload.content or "").strip()
    if not content and kind == "other":
        raise HTTPException(400, "请填写反馈内容")
    new_id = db.create_feedback(
        payload.question_id, kind, content[:2000], "/".join(payload.user_answer or [])[:64])
    row = db.query_one(
        "SELECT f.*, q.stem, q.type AS qtype, q.kp_id FROM question_feedback f"
        " LEFT JOIN questions q ON q.id=f.question_id WHERE f.id=?", (new_id,))
    return {"item": _row_dict(row)}


@router.patch("/{feedback_id}")
def update_feedback(feedback_id: int, payload: FeedbackStatus) -> Dict[str, Any]:
    status = payload.status if payload.status in ("open", "resolved") else "resolved"
    db.set_feedback_status(feedback_id, status)
    return {"ok": True, "status": status}


@router.delete("/{feedback_id}")
def remove_feedback(feedback_id: int) -> Dict[str, Any]:
    db.delete_feedback(feedback_id)
    return {"ok": True}
