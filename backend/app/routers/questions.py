"""题库接口：筛选、详情、收藏。"""
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from .. import db
from ..services import grading

router = APIRouter(prefix="/api/questions", tags=["questions"])

LATEST = """
WITH ranked AS (
  SELECT a.*, ROW_NUMBER() OVER (PARTITION BY question_id ORDER BY id DESC) AS rn FROM attempts a
)
"""


@router.get("")
def list_questions(
    kp: Optional[str] = Query(None, description="知识点，多个用逗号分隔"),
    type: Optional[str] = Query(None, description="single,multiple,judge 逗号分隔"),
    difficulty: Optional[str] = None,
    origin: Optional[str] = Query(None, description="docs/sample"),
    verify: Optional[str] = Query(None, description="核对状态，多个用逗号分隔"),
    search: Optional[str] = None,
    status: str = Query("all", description="all|unanswered|wrong|correct|bookmarked"),
    page: int = 1,
    page_size: int = 20,
    with_answer: int = 1,
) -> Dict[str, Any]:
    where, params = ["1=1"], []
    if kp:
        items = [x for x in kp.split(",") if x]
        where.append("q.kp_id IN (%s)" % ",".join("?" * len(items)))
        params += items
    if type:
        items = [x for x in type.split(",") if x]
        where.append("q.type IN (%s)" % ",".join("?" * len(items)))
        params += items
    if difficulty:
        items = [x for x in difficulty.split(",") if x]
        where.append("q.difficulty IN (%s)" % ",".join("?" * len(items)))
        params += items
    if origin:
        where.append("q.origin = ?")
        params.append(origin)
    if verify:
        items = [x for x in verify.split(",") if x]
        where.append("q.verify_status IN (%s)" % ",".join("?" * len(items)))
        params += items
    if search:
        where.append("(q.stem LIKE ? OR q.tags LIKE ?)")
        params += [f"%{search}%", f"%{search}%"]

    if status == "unanswered":
        where.append("q.id NOT IN (SELECT question_id FROM attempts)")
    elif status == "bookmarked":
        where.append("q.id IN (SELECT question_id FROM bookmarks)")
    elif status in ("wrong", "correct"):
        want = 1 if status == "correct" else 0
        where.append(f"q.id IN (SELECT question_id FROM ranked WHERE rn=1 AND is_correct={want})")

    clause = " AND ".join(where)
    total = db.query_one(f"{LATEST} SELECT COUNT(*) c FROM questions q WHERE {clause}", params)
    offset = max(0, (page - 1) * page_size)
    rows = db.query(
        f"{LATEST} SELECT q.*, r.is_correct, r.created_at AS last_at,"
        " (SELECT COUNT(*) FROM attempts a2 WHERE a2.question_id=q.id) AS attempt_count,"
        " (SELECT COUNT(*) FROM attempts a2 WHERE a2.question_id=q.id AND a2.is_correct=0) AS wrong_count,"
        " (SELECT 1 FROM bookmarks b WHERE b.question_id=q.id) AS bookmarked"
        f" FROM questions q LEFT JOIN ranked r ON r.question_id=q.id AND r.rn=1"
        f" WHERE {clause} ORDER BY q.kp_id, q.id LIMIT ? OFFSET ?",
        params + [page_size, offset],
    )
    items = [
        dict(grading.question_out(r, reveal=bool(with_answer)), **{
            "attempt_count": r["attempt_count"],
            "wrong_count": r["wrong_count"],
            "bookmarked": bool(r["bookmarked"]),
            "last_correct": None if r["is_correct"] is None else bool(r["is_correct"]),
        })
        for r in rows
    ]
    return {"total": int(total["c"]) if total else 0, "page": page, "page_size": page_size, "items": items}


@router.get("/{question_id}")
def get_question(question_id: str, reveal: int = 1) -> Dict[str, Any]:
    row = db.query_one("SELECT * FROM questions WHERE id=?", (question_id,))
    if not row:
        raise HTTPException(404, "题目不存在")
    bookmarked = db.query_one("SELECT 1 FROM bookmarks WHERE question_id=?", (question_id,))
    attempts = db.query(
        "SELECT user_answer,is_correct,created_at FROM attempts WHERE question_id=? ORDER BY id DESC LIMIT 5",
        (question_id,),
    )
    return dict(grading.question_out(row, bool(reveal)), **{
        "bookmarked": bool(bookmarked),
        "history": [
            {"user_answer": json.loads(a["user_answer"]), "is_correct": bool(a["is_correct"]), "at": a["created_at"]}
            for a in attempts
        ],
    })


@router.post("/{question_id}/bookmark")
def add_bookmark(question_id: str) -> Dict[str, Any]:
    if not db.query_one("SELECT 1 FROM questions WHERE id=?", (question_id,)):
        raise HTTPException(404, "题目不存在")
    db.execute("INSERT OR IGNORE INTO bookmarks(question_id,created_at) VALUES(?,?)", (question_id, db.now()))
    return {"bookmarked": True}


@router.delete("/{question_id}/bookmark")
def remove_bookmark(question_id: str) -> Dict[str, Any]:
    db.execute("DELETE FROM bookmarks WHERE question_id=?", (question_id,))
    return {"bookmarked": False}
