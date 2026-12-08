"""练习接口：创建练习/模拟考试、取题、提交作答判分、交卷。"""
import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from .. import db
from ..schemas import AnswerSubmit, BatchSubmit, SessionCreate
from ..services import analytics, grading

router = APIRouter(prefix="/api", tags=["practice"])

MODE_LABEL = {
    "sequence": "顺序练习", "random": "随机练习", "wrong": "错题重练",
    "unanswered": "未做新题", "bookmark": "收藏练习", "weak": "薄弱攻克",
    "exam": "模拟考试",
}


def _grade_one(row: Any, user_raw: List[str]) -> Dict[str, Any]:
    """判一道题，返回 correct / 归一化答案 / 判分细节。"""
    answer = grading.load_answer(row)
    user = grading.normalize_answer(row["type"], user_raw)
    if not user:
        raise HTTPException(400, "请先作答")
    correct = grading.is_correct(row["type"], answer, user)
    return {
        "answer": answer, "user": user, "correct": correct,
        "detail": grading.grade_detail(row["type"], answer, user),
    }


@router.post("/sessions")
def create_session(payload: SessionCreate) -> Dict[str, Any]:
    eid = db.resolve_exam(payload.exam_id)
    limit = payload.limit
    ids = analytics.filter_question_ids(
        payload.kp, payload.types, payload.difficulty, payload.mode, limit, eid,
        unanswered_only=payload.only_unanswered)
    if not ids:
        hint = "，未做过的题已用完" if payload.only_unanswered else ""
        raise HTTPException(400, f"当前筛选条件下没有可练习的题目{hint}，请放宽条件")
    sid = uuid.uuid4().hex[:12]
    filters = {
        "kp": payload.kp, "types": payload.types, "difficulty": payload.difficulty,
        "mode": payload.mode, "limit": limit, "duration_min": payload.duration_min,
        "only_unanswered": payload.only_unanswered,
    }
    db.execute(
        "INSERT INTO sessions(id,exam_id,mode,filters,question_ids,duration_sec,created_at)"
        " VALUES(?,?,?,?,?,?,?)",
        (sid, eid, payload.mode, json.dumps(filters, ensure_ascii=False),
         json.dumps(ids), max(0, payload.duration_min) * 60, db.now()),
    )
    return {
        "session_id": sid, "exam": eid, "mode": payload.mode,
        "mode_label": MODE_LABEL.get(payload.mode, payload.mode),
        "total": len(ids), "question_ids": ids, "filters": filters,
        "duration_sec": max(0, payload.duration_min) * 60,
    }


@router.get("/sessions")
def list_sessions(limit: int = 10, exam: Optional[str] = None) -> Dict[str, Any]:
    eid = db.resolve_exam(exam)
    rows = db.query("SELECT * FROM sessions WHERE exam_id=? ORDER BY created_at DESC LIMIT ?", (eid, limit))
    out = []
    for r in rows:
        ids = json.loads(r["question_ids"])
        done = db.query_one(
            "SELECT COUNT(DISTINCT question_id) c, SUM(is_correct) ok, SUM(score) sc"
            " FROM attempts WHERE session_id=?", (r["id"],))
        out.append({
            "id": r["id"], "mode": r["mode"], "mode_label": MODE_LABEL.get(r["mode"], r["mode"]),
            "total": len(ids), "answered": int(done["c"] or 0) if done else 0,
            "correct": int(done["ok"] or 0) if done else 0,
            "score": int(done["sc"] or 0) if done else 0,
            "created_at": r["created_at"], "finished_at": r["finished_at"],
            "filters": json.loads(r["filters"] or "{}"),
        })
    return {"items": out, "exam": eid}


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
        "id": row["id"], "exam": row["exam_id"], "mode": row["mode"],
        "mode_label": MODE_LABEL.get(row["mode"], row["mode"]),
        "total": len(ids), "question_ids": ids, "answered": latest,
        "correct": sum(1 for v in latest.values() if v["is_correct"]),
        "duration_sec": int(row["duration_sec"] or 0),
        "created_at": row["created_at"], "finished_at": row["finished_at"],
        "filters": json.loads(row["filters"] or "{}"),
    }


@router.post("/sessions/{session_id}/finish")
def finish_session(session_id: str) -> Dict[str, Any]:
    row = db.query_one("SELECT id FROM sessions WHERE id=?", (session_id,))
    if not row:
        raise HTTPException(404, "练习不存在")
    db.execute("UPDATE sessions SET finished_at=? WHERE id=? AND finished_at IS NULL", (db.now(), session_id))
    return {"finished": True}


@router.post("/attempts")
def submit_attempt(payload: AnswerSubmit) -> Dict[str, Any]:
    row = db.query_one("SELECT * FROM questions WHERE id=?", (payload.question_id,))
    if not row:
        raise HTTPException(404, "题目不存在")
    # 隔离校验：练习会话与题目必须属于同一场考试
    if payload.session_id:
        sess = db.query_one("SELECT exam_id FROM sessions WHERE id=?", (payload.session_id,))
        if sess and sess["exam_id"] and sess["exam_id"] != row["exam_id"]:
            raise HTTPException(400, "该题不属于本次练习的考试，已拒绝记录")
    graded = _grade_one(row, payload.user_answer)
    db.execute(
        "INSERT INTO attempts(exam_id,session_id,question_id,user_answer,is_correct,score,duration_ms,created_at)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (row["exam_id"], payload.session_id, payload.question_id, json.dumps(graded["user"], ensure_ascii=False),
         1 if graded["correct"] else 0, row["score"] if graded["correct"] else 0,
         max(0, payload.duration_ms), db.now()),
    )
    kp = db.query_one("SELECT name FROM knowledge_points WHERE id=?", (row["kp_id"],))
    wrong_total = db.query_one(
        "SELECT COUNT(*) c FROM attempts WHERE question_id=? AND is_correct=0", (payload.question_id,))
    wrong_latest = db.query_one(
        "SELECT is_correct FROM attempts WHERE question_id=? ORDER BY id DESC LIMIT 1", (payload.question_id,))
    return {
        "correct": graded["correct"],
        "user_answer": graded["user"],
        "answer": graded["answer"],
        "answer_text": row["answer_text"],
        "explanation": row["explanation"],
        "kp": {"id": row["kp_id"], "name": kp["name"] if kp else row["kp_id"]},
        "score": row["score"] if graded["correct"] else 0,
        "grade": graded["detail"],
        "detail": dict(grading.question_out(row, True)),
        "stats": {
            "wrong_count": int(wrong_total["c"] or 0) if wrong_total else 0,
            "mastered": bool(wrong_latest and wrong_latest["is_correct"]),
        },
    }


@router.post("/attempts/batch")
def submit_batch(payload: BatchSubmit) -> Dict[str, Any]:
    """模拟考试交卷：一次性判分并落库，返回逐题结果与总分。"""
    items = []
    correct_count = 0
    score_total = 0
    score_full = 0
    session_exam = ""
    if payload.session_id:
        sess = db.query_one("SELECT exam_id FROM sessions WHERE id=?", (payload.session_id,))
        session_exam = sess["exam_id"] if sess else ""
    for item in payload.items:
        row = db.query_one("SELECT * FROM questions WHERE id=?", (item.question_id,))
        if not row:
            continue
        if session_exam and row["exam_id"] != session_exam:
            continue    # 跨考试题目直接丢弃，保证成绩只反映本场考试
        score_full += int(row["score"] or 0)
        try:
            graded = _grade_one(row, item.user_answer)
        except HTTPException:
            items.append({"question_id": item.question_id, "answered": False,
                          "correct": False, "user_answer": [], "answer": grading.load_answer(row),
                          "answer_text": row["answer_text"], "explanation": row["explanation"]})
            continue
        db.execute(
            "INSERT INTO attempts(exam_id,session_id,question_id,user_answer,is_correct,score,duration_ms,created_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (row["exam_id"], payload.session_id, item.question_id, json.dumps(graded["user"], ensure_ascii=False),
             1 if graded["correct"] else 0, row["score"] if graded["correct"] else 0,
             max(0, item.duration_ms), db.now()),
        )
        if graded["correct"]:
            correct_count += 1
            score_total += int(row["score"] or 0)
        items.append({
            "question_id": item.question_id, "answered": True, "correct": graded["correct"],
            "user_answer": graded["user"], "answer": graded["answer"], "answer_text": row["answer_text"],
            "explanation": row["explanation"], "grade": graded["detail"],
            "score": int(row["score"] or 0) if graded["correct"] else 0,
        })
    if payload.session_id:
        db.execute("UPDATE sessions SET finished_at=? WHERE id=? AND finished_at IS NULL",
                   (db.now(), payload.session_id))
    return {
        "total": len(payload.items), "graded": len(items), "correct": correct_count,
        "score": score_total, "score_full": score_full,
        "accuracy": round(correct_count * 100.0 / len(items), 1) if items else 0.0,
        "items": items,
    }
