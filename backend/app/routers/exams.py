"""考试（科目）管理：列表、新增、改名、删除、切换当前考试。"""
from typing import Any, Dict

from fastapi import APIRouter, HTTPException

from .. import db
from ..schemas import ExamPayload, ExamUpdate

router = APIRouter(prefix="/api/exams", tags=["exams"])


def _out(row: Any, active: str) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"] or "",
        "question_count": int(row["question_count"] or 0),
        "answered_count": int(row["answered_count"] or 0),
        "kp_count": int(row["kp_count"] or 0),
        "active": row["id"] == active,
        "created_at": row["created_at"],
    }


@router.get("")
def list_exams() -> Dict[str, Any]:
    active = db.active_exam_id()
    return {"active": active, "items": [_out(r, active) for r in db.list_exams()]}


@router.post("", status_code=201)
def create_exam(payload: ExamPayload) -> Dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(400, "考试名称不能为空")
    if db.query_one("SELECT 1 FROM exams WHERE name=?", (name,)):
        raise HTTPException(400, "同名考试已存在")
    exam_id = db.create_exam(name, payload.description)
    row = db.query_one(
        "SELECT e.*, 0 AS question_count, 0 AS answered_count, 0 AS kp_count FROM exams e WHERE e.id=?",
        (exam_id,))
    return _out(row, db.active_exam_id())


@router.put("/{exam_id}")
def update_exam(exam_id: str, payload: ExamUpdate) -> Dict[str, Any]:
    if not db.get_exam(exam_id):
        raise HTTPException(404, "考试不存在")
    db.update_exam(exam_id, payload.name or "", payload.description)
    row = db.query_one("SELECT * FROM exams WHERE id=?", (exam_id,))
    return {"id": row["id"], "name": row["name"], "description": row["description"] or ""}


@router.delete("/{exam_id}")
def delete_exam(exam_id: str) -> Dict[str, Any]:
    if not db.get_exam(exam_id):
        raise HTTPException(404, "考试不存在")
    if len(db.list_exams()) <= 1:
        raise HTTPException(400, "至少保留一场考试")
    db.delete_exam(exam_id)
    return {"deleted": True, "active": db.active_exam_id()}


@router.post("/{exam_id}/activate")
def activate_exam(exam_id: str) -> Dict[str, Any]:
    if not db.get_exam(exam_id):
        raise HTTPException(404, "考试不存在")
    db.set_active_exam(exam_id)
    return {"active": exam_id}
