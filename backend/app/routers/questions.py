"""题库接口：筛选、详情、收藏、笔记、标签、快速检索。"""
import json
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from .. import db
from ..schemas import NotePayload
from ..services import analytics, grading

router = APIRouter(prefix="/api/questions", tags=["questions"])

LATEST = """
WITH ranked AS (
  SELECT a.*, ROW_NUMBER() OVER (PARTITION BY question_id ORDER BY id DESC) AS rn FROM attempts a
)
"""


def _bank_filter_ids(status: str, exam_id: str) -> List[str]:
    """按题目自身属性筛选：多选答案是否全选、判断题答案是否为“错”。

    不依赖作答记录，扫全库所有题目。
    """
    out: List[str] = []
    for row in db.query("SELECT id, type, options, answer FROM questions WHERE exam_id=?", (exam_id,)):
        try:
            options = json.loads(row["options"] or "[]")
            answer = json.loads(row["answer"] or "[]")
        except json.JSONDecodeError:
            continue
        if status in ("multi_not_all", "multi_all"):
            if row["type"] != "multiple" or not options:
                continue
            full = len(answer) >= len(options)
            if status == "multi_all" and full:
                out.append(row["id"])
            elif status == "multi_not_all" and not full:
                out.append(row["id"])
        elif status == "judge_false":
            if row["type"] == "judge" and answer and answer[0] == "F":
                out.append(row["id"])
    return out


@router.get("")
def list_questions(
    exam: Optional[str] = Query(None, description="考试 id，缺省用当前激活考试"),
    kp: Optional[str] = Query(None, description="知识点，多个用逗号分隔"),
    type: Optional[str] = Query(None, description="single,multiple,judge,blank,short 逗号分隔"),
    difficulty: Optional[str] = None,
    origin: Optional[str] = Query(None, description="docs/sample/custom/import"),
    verify: Optional[str] = Query(None, description="核对状态，多个用逗号分隔"),
    search: Optional[str] = None,
    tag: Optional[str] = Query(None, description="标签，多个用逗号分隔"),
    status: str = Query("all", description="all|unanswered|wrong|correct|bookmarked|noted"),
    page: int = 1,
    page_size: int = 20,
    with_answer: int = 1,
) -> Dict[str, Any]:
    eid = db.resolve_exam(exam)
    where, params = ["q.exam_id = ?"], [eid]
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
        where.append("(q.stem LIKE ? OR q.tags LIKE ? OR q.explanation LIKE ?)")
        params += [f"%{search}%", f"%{search}%", f"%{search}%"]
    if tag:
        for name in [x for x in tag.split(",") if x]:
            where.append("q.tags LIKE ?")
            params.append(f'%"{name}"%')

    if status == "unanswered":
        where.append("q.id NOT IN (SELECT question_id FROM attempts)")
    elif status == "bookmarked":
        where.append("q.id IN (SELECT question_id FROM bookmarks)")
    elif status == "noted":
        where.append("q.id IN (SELECT question_id FROM notes)")
    elif status in ("wrong", "correct"):
        want = 1 if status == "correct" else 0
        where.append(f"q.id IN (SELECT question_id FROM ranked WHERE rn=1 AND is_correct={want})")
    elif status == "partial":
        # 我做过、且只选了部分正确项的多选题
        picked = [x["id"] for x in analytics.partial_multiple(500, eid)["items"]]
        if not picked:
            return {"total": 0, "page": page, "page_size": page_size, "exam": eid, "items": []}
        where.append("q.id IN (%s)" % ",".join("?" * len(picked)))
        params += picked
    elif status in ("multi_not_all", "multi_all", "judge_false"):
        picked = _bank_filter_ids(status, eid)
        if not picked:
            return {"total": 0, "page": page, "page_size": page_size, "exam": eid, "items": []}
        where.append("q.id IN (%s)" % ",".join("?" * len(picked)))
        params += picked
    elif status == "judge_wrong":
        where.append("q.type = 'judge'")
        where.append("q.id IN (SELECT question_id FROM ranked WHERE rn=1 AND is_correct=0)")

    clause = " AND ".join(where)
    total = db.query_one(f"{LATEST} SELECT COUNT(*) c FROM questions q WHERE {clause}", params)
    offset = max(0, (page - 1) * page_size)
    rows = db.query(
        f"{LATEST} SELECT q.*, r.is_correct, r.created_at AS last_at,"
        " (SELECT COUNT(*) FROM attempts a2 WHERE a2.question_id=q.id) AS attempt_count,"
        " (SELECT COUNT(*) FROM attempts a2 WHERE a2.question_id=q.id AND a2.is_correct=0) AS wrong_count,"
        " (SELECT 1 FROM bookmarks b WHERE b.question_id=q.id) AS bookmarked,"
        " (SELECT content FROM notes n WHERE n.question_id=q.id) AS note"
        f" FROM questions q LEFT JOIN ranked r ON r.question_id=q.id AND r.rn=1"
        f" WHERE {clause} ORDER BY q.kp_id, q.id LIMIT ? OFFSET ?",
        params + [page_size, offset],
    )
    items = [
        dict(grading.question_out(r, reveal=bool(with_answer)), **{
            "attempt_count": r["attempt_count"],
            "wrong_count": r["wrong_count"],
            "bookmarked": bool(r["bookmarked"]),
            "note": r["note"] or "",
            "last_correct": None if r["is_correct"] is None else bool(r["is_correct"]),
        })
        for r in rows
    ]
    return {"total": int(total["c"]) if total else 0, "page": page, "page_size": page_size,
            "exam": eid, "items": items}


def _snippet(text: str, terms: List[str], width: int = 52) -> str:
    """取命中词附近的一小段，供前端展示并高亮。"""
    raw = (text or "").replace("\n", " ")
    if not raw:
        return ""
    lower = raw.lower()
    pos = -1
    for term in terms:
        pos = lower.find(term.lower())
        if pos >= 0:
            break
    if pos < 0:
        return raw[: width * 2]
    start = max(0, pos - width // 2)
    return ("" if start == 0 else "…") + raw[start:start + width * 2] + ("…" if start + width * 2 < len(raw) else "")


def _rank(row: Any, terms: List[str]) -> int:
    """题干命中权重最高，其次答案/知识点/标签，最后解析。"""
    stem = (row["stem"] or "").lower()
    answer = f"{row['answer_text']} {row['answer']}".lower()
    tail = f"{row['explanation']} {row['tags']}".lower()
    score = 0
    for term in terms:
        t = term.lower()
        if t in stem:
            score += 6 + (2 if stem.startswith(t) else 0)
        if t in answer:
            score += 3
        if t in tail:
            score += 1
    return score


@router.get("/search")
def search_questions(
    q: str = Query(..., min_length=1, description="关键词，空格分隔多个"),
    exam: Optional[str] = None,
    type: Optional[str] = Query(None, description="限定题型，逗号分隔"),
    limit: int = 20,
) -> Dict[str, Any]:
    """快速搜题：多关键词 AND 匹配题干、选项、答案、解析、标签与知识点。"""
    eid = db.resolve_exam(exam)
    terms = [t for t in re.split(r"\s+", q.strip()) if t][:6]
    if not terms:
        return {"q": q, "terms": [], "total": 0, "items": []}

    where = ["q.exam_id = ?"]
    params: List[Any] = [eid]
    if type:
        picked = [x for x in type.split(",") if x]
        where.append("q.type IN (%s)" % ",".join("?" * len(picked)))
        params += picked
    for term in terms:
        like = f"%{term}%"
        where.append(
            "(q.stem LIKE ? OR q.options LIKE ? OR q.answer_text LIKE ? OR q.answer LIKE ?"
            " OR q.explanation LIKE ? OR q.tags LIKE ? OR k.name LIKE ?)"
        )
        params += [like] * 7

    clause = " AND ".join(where)
    total_row = db.query_one(
        f"SELECT COUNT(*) c FROM questions q LEFT JOIN knowledge_points k ON k.id=q.kp_id WHERE {clause}",
        params)
    rows = db.query(
        f"{LATEST} SELECT q.*, k.name AS kp_name, r.is_correct AS last_correct"
        " FROM questions q LEFT JOIN knowledge_points k ON k.id=q.kp_id"
        " LEFT JOIN ranked r ON r.question_id=q.id AND r.rn=1"
        f" WHERE {clause} LIMIT 300",
        params,
    )
    ranked = sorted(rows, key=lambda r: (_rank(r, terms), -(len(r["stem"] or ""))), reverse=True)
    # 题库里存在重复题干（不同题号），检索时按题干去重，避免同一条出现多次
    seen, deduped = set(), []
    for r in scored_guard(ranked, terms):
        key = re.sub(r"[\s\W_]+", "", (r["stem"] or "").lower())
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)
    if len(rows) < 300:
        total_row = {"c": len(deduped)}
    items = []
    for r in deduped[: max(1, min(limit, 100))]:
        items.append({
            "id": r["id"],
            "type": r["type"],
            "kp": r["kp_id"],
            "kp_name": r["kp_name"] or r["kp_id"],
            "difficulty": r["difficulty"],
            "snippet": _snippet(r["stem"], terms),
            "answer_text": r["answer_text"],
            "tags": json.loads(r["tags"] or "[]"),
            "last_correct": None if r["last_correct"] is None else bool(r["last_correct"]),
            "score": _rank(r, terms),
            "matched": next((t for t in terms if t.lower() in (r["stem"] or "").lower()), ""),
        })
    return {"q": q, "terms": terms, "total": int(total_row["c"]) if total_row else 0, "items": items}


def scored_guard(rows: List[Any], terms: List[str]) -> List[Any]:
    """过滤掉完全没命中的行（理论上 SQL 已过滤，留作兜底）。"""
    hit = [r for r in rows if _rank(r, terms) > 0]
    return hit or rows


@router.get("/tags")
def list_tags(exam: Optional[str] = None) -> Dict[str, Any]:
    eid = db.resolve_exam(exam)
    counts: Dict[str, int] = {}
    for row in db.query("SELECT tags FROM questions WHERE exam_id=?", (eid,)):
        try:
            for name in json.loads(row["tags"] or "[]"):
                name = str(name).strip()
                if name:
                    counts[name] = counts.get(name, 0) + 1
        except json.JSONDecodeError:
            continue
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return {"items": [{"name": k, "count": v} for k, v in items]}


@router.get("/batch")
def batch_questions(
    ids: str = Query(..., description="题目 id，逗号分隔，最多 200 个"),
    reveal: int = 1,
) -> Dict[str, Any]:
    """批量取题详情：模拟考试交卷后一次性拉全卷解析，避免逐题请求。"""
    wanted = [x for x in (ids or "").split(",") if x][:200]
    if not wanted:
        return {"items": []}
    marks = ",".join("?" * len(wanted))
    rows = db.query(f"SELECT * FROM questions WHERE id IN ({marks})", wanted)
    by_id = {r["id"]: r for r in rows}
    marked = {r["question_id"] for r in db.query(
        f"SELECT question_id FROM bookmarks WHERE question_id IN ({marks})", wanted)}
    notes = {r["question_id"]: r["content"] for r in db.query(
        f"SELECT question_id, content FROM notes WHERE question_id IN ({marks})", wanted)}
    items = []
    for qid in wanted:
        row = by_id.get(qid)
        if not row:
            continue
        items.append(dict(grading.question_out(row, bool(reveal)), **{
            "bookmarked": qid in marked,
            "note": notes.get(qid, ""),
        }))
    return {"items": items}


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
        "note": db.get_note(question_id),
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


@router.put("/{question_id}/note")
def save_note(question_id: str, payload: NotePayload) -> Dict[str, Any]:
    if not db.query_one("SELECT 1 FROM questions WHERE id=?", (question_id,)):
        raise HTTPException(404, "题目不存在")
    return {"note": db.save_note(question_id, payload.content)}


@router.put("/{question_id}/tags")
def save_tags(question_id: str, payload: NotePayload) -> Dict[str, Any]:
    """用逗号分隔的字符串覆盖题目标签（沿用 NotePayload 的 content 字段）。"""
    if not db.query_one("SELECT 1 FROM questions WHERE id=?", (question_id,)):
        raise HTTPException(404, "题目不存在")
    names = [x.strip() for x in (payload.content or "").replace("，", ",").split(",") if x.strip()]
    tags = sorted(set(names))[:12]
    db.execute("UPDATE questions SET tags=? WHERE id=?",
               (json.dumps(tags, ensure_ascii=False), question_id))
    return {"tags": tags}
