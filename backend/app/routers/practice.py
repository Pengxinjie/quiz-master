"""练习接口：创建练习（选题量/题型/知识点）、取题、提交作答判分。"""
import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

from .. import db
from ..schemas import AnswerSubmit, SessionCreate
from ..services import analytics, grading

router = APIRouter(prefix="/api", tags=["practice"])

MODE_LABEL = {
    "sequence": "顺序练习", "random": "随机练习", "wrong": "错题重练",
    "unanswered": "未做新题", "bookmark": "收藏练习", "weak": "薄弱攻克",
}


@router.post("/sessions")
def create_session(payload: SessionCreate) -> Dict[str, Any]:
    ids = analytics.filter_question_ids(payload.kp, payload.types, payload.difficulty, payload.mode, payload.limit)
    if not ids:
        raise HTTPException(400, "当前筛选条件下没有可练习的题目，请放宽条件")
    sid = uuid.uuid4().hex[:12]
    filters = {
        "kp": payload.kp, "types": payload.types, "difficulty": payload.difficulty,
        "mode": payload.mode, "limit": payload.limit,
    }
    db.execute(
        "INSERT INTO sessions(id,mode,filters,question_ids,created_at) VALUES(?,?,?,?,?)",
        (sid, payload.mode, json.dumps(filters, ensure_ascii=False), json.dumps(ids), db.now()),
    )
    return {
        "session_id": sid, "mode": payload.mode, "mode_label": MODE_LABEL.get(payload.mode, payload.mode),
        "total": len(ids), "question_ids": ids, "filters": filters,
    }


@router.get("/sessions")
def list_sessions(limit: int = 10) -> Dict[str, Any]:
    rows = db.query("SELECT * FROM sessions ORDER BY created_at DESC LIMIT ?", (limit,))
    out = []
    for r in rows:
        ids = json.loads(r["question_ids"])
        done = db.query_one(
            "SELECT COUNT(DISTINCT question_id) c, SUM(is_correct) ok FROM attempts WHERE session_id=?", (r["id"],))
        out.append({
            "id": r["id"], "mode": r["mode"], "mode_label": MODE_LABEL.get(r["mode"], r["mode"]),
            "total": len(ids), "answered": int(done["c"] or 0) if done else 0,
            "correct": int(done["ok"] or 0) if done else 0,
            "created_at": r["created_at"], "filters": json.loads(r["filters"] or "{}"),
        })
    return {"items": out}


@router.get("/sessions/{session_id}")
def get_session(session_id: str) -> Dict[str, Any]:
    row = db.query_one("SELECT * FROM sessions WHERE id=?", (session_id,))
    if not row:
        raise HTTPException(404, "练习不存在")
    ids = json.loads(row["question_ids"])
    attempts = db.query(
        "SELECT question_id,user_answer,is_correct FROM attempts WHERE session_id=? ORDER BY id", (session_id,))
    latest: Dict[str, Dict[str, Any]] = {}
    for a in attempts:
        latest[a["question_id"]] = {
            "user_answer": json.loads(a["user_answer"]), "is_correct": bool(a["is_correct"]),
        }
    return {
        "id": row["id"], "mode": row["mode"], "mode_label": MODE_LABEL.get(row["mode"], row["mode"]),
        "total": len(ids), "question_ids": ids, "answered": latest,
        "correct": sum(1 for v in latest.values() if v["is_correct"]),
        "created_at": row["created_at"], "filters": json.loads(row["filters"] or "{}"),
    }


@router.post("/attempts")
def submit_attempt(payload: AnswerSubmit) -> Dict[str, Any]:
    row = db.query_one("SELECT * FROM questions WHERE id=?", (payload.question_id,))
    if not row:
        raise HTTPException(404, "题目不存在")
    answer = grading.load_answer(row)
    user = grading.normalize_answer(row["type"], payload.user_answer)
    if not user:
        raise HTTPException(400, "请先选择答案")
    correct = grading.is_correct(row["type"], answer, user)
    db.execute(
        "INSERT INTO attempts(session_id,question_id,user_answer,is_correct,score,duration_ms,created_at)"
        " VALUES(?,?,?,?,?,?,?)",
        (payload.session_id, payload.question_id, json.dumps(user, ensure_ascii=False),
         1 if correct else 0, row["score"] if correct else 0, max(0, payload.duration_ms), db.now()),
    )
    kp = db.query_one("SELECT name FROM knowledge_points WHERE id=?", (row["kp_id"],))
    wrong_total = db.query_one(
        "SELECT COUNT(*) c FROM attempts WHERE question_id=? AND is_correct=0", (payload.question_id,))
    wrong_latest = db.query_one(
        "SELECT is_correct FROM attempts WHERE question_id=? ORDER BY id DESC LIMIT 1", (payload.question_id,))
    return {
        "correct": correct,
        "user_answer": user,
        "answer": answer,
        "answer_text": row["answer_text"],
        "explanation": row["explanation"],
        "kp": {"id": row["kp_id"], "name": kp["name"] if kp else row["kp_id"]},
        "score": row["score"] if correct else 0,
        "detail": dict(grading.question_out(row, True)),
        "stats": {
            "wrong_count": int(wrong_total["c"] or 0) if wrong_total else 0,
            "mastered": bool(wrong_latest and wrong_latest["is_correct"]),
        },
    }
