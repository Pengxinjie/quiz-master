"""学习数据统计：总览、知识点掌握度、错题、练习推荐（规则层，AI 负责解读）。

所有统计都按考试（exam_id）隔离，缺省取当前激活考试。
"""
import json
from typing import Any, Dict, List, Optional

from .. import db

# 每题取最近一次作答结果作为“当前掌握状态”
LATEST = """
WITH ranked AS (
  SELECT a.*, ROW_NUMBER() OVER (PARTITION BY question_id ORDER BY id DESC) AS rn
  FROM attempts a
)
"""


def _row_get(row: Any, key: str, default: Any = 0) -> Any:
    try:
        value = row[key]
    except (IndexError, KeyError):
        return default
    return default if value is None else value


def _exam(exam_id: Optional[str]) -> str:
    return db.resolve_exam(exam_id)


def kp_list(exam_id: Optional[str] = None) -> List[Dict[str, Any]]:
    rows = db.query("SELECT * FROM knowledge_points WHERE exam_id=? ORDER BY sort, id", (_exam(exam_id),))
    return [dict(r) for r in rows]


def kp_stats(exam_id: Optional[str] = None) -> List[Dict[str, Any]]:
    eid = _exam(exam_id)
    rows = db.query(
        LATEST + """
        SELECT k.id, k.name, k.description, k.sort,
               COUNT(q.id) AS total,
               SUM(CASE WHEN s.question_id IS NOT NULL THEN 1 ELSE 0 END) AS answered,
               SUM(CASE WHEN s.is_correct = 1 THEN 1 ELSE 0 END) AS mastered,
               COALESCE(SUM(s.attempt_count), 0) AS attempts,
               COALESCE(SUM(s.wrong_count), 0) AS wrongs
        FROM knowledge_points k
        LEFT JOIN questions q ON q.kp_id = k.id AND q.exam_id = k.exam_id
        LEFT JOIN (
            SELECT r.question_id, r.is_correct,
                   (SELECT COUNT(*) FROM attempts a2 WHERE a2.question_id = r.question_id) AS attempt_count,
                   (SELECT COUNT(*) FROM attempts a2 WHERE a2.question_id = r.question_id AND a2.is_correct = 0) AS wrong_count,
                   r.rn
            FROM ranked r WHERE r.rn = 1
        ) s ON s.question_id = q.id
        WHERE k.exam_id = ?
        GROUP BY k.id ORDER BY k.sort, k.id
        """,
        (eid,),
    )
    # 各知识点的平均作答用时（只算 1s~10min 的正常作答）
    timing = {
        r["kp_id"]: (int(r["c"] or 0), int(r["ms"] or 0))
        for r in db.query(
            "SELECT q.kp_id, COUNT(*) c, COALESCE(SUM(a.duration_ms),0) ms "
            "FROM attempts a JOIN questions q ON q.id=a.question_id "
            "WHERE q.exam_id=? AND a.duration_ms BETWEEN 1000 AND 600000 GROUP BY q.kp_id",
            (eid,),
        )
    }
    out = []
    for r in rows:
        total = int(_row_get(r, "total"))
        answered = int(_row_get(r, "answered"))
        mastered = int(_row_get(r, "mastered"))
        attempts = int(_row_get(r, "attempts"))
        wrongs = int(_row_get(r, "wrongs"))
        accuracy = round(mastered * 100.0 / answered, 1) if answered else 0.0
        coverage = round(answered * 100.0 / total, 1) if total else 0.0
        mastery = round((mastered * 100.0 / total), 1) if total else 0.0
        timed, ms = timing.get(r["id"], (0, 0))
        out.append({
            "id": r["id"], "name": r["name"], "description": r["description"],
            "total": total, "answered": answered, "mastered": mastered, "unmastered": answered - mastered,
            "attempts": attempts, "wrongs": wrongs,
            "accuracy": accuracy, "coverage": coverage, "mastery": mastery,
            "avg_seconds": round(ms / 1000.0 / timed, 1) if timed else 0.0,
            "study_seconds": round(ms / 1000.0, 1),
        })
    return out


def overview(exam_id: Optional[str] = None) -> Dict[str, Any]:
    eid = _exam(exam_id)
    total_q = int(_row_get(db.query_one("SELECT COUNT(*) c FROM questions WHERE exam_id=?", (eid,)), "c"))
    by_type = {r["type"]: r["c"] for r in db.query(
        "SELECT type, COUNT(*) c FROM questions WHERE exam_id=? GROUP BY type", (eid,))}
    total_attempts = int(_row_get(db.query_one(
        "SELECT COUNT(*) c FROM attempts a JOIN questions q ON q.id=a.question_id WHERE q.exam_id=?", (eid,)), "c"))
    correct_attempts = int(_row_get(db.query_one(
        "SELECT COUNT(*) c FROM attempts a JOIN questions q ON q.id=a.question_id"
        " WHERE q.exam_id=? AND a.is_correct=1", (eid,)), "c"))
    answered_q = int(_row_get(db.query_one(
        "SELECT COUNT(DISTINCT a.question_id) c FROM attempts a JOIN questions q ON q.id=a.question_id"
        " WHERE q.exam_id=?", (eid,)), "c"))
    latest = round(correct_attempts * 100.0 / total_attempts, 1) if total_attempts else 0.0

    mastered_row = db.query_one(
        LATEST + "SELECT COUNT(*) c FROM ranked r JOIN questions q ON q.id=r.question_id"
        " WHERE r.rn=1 AND r.is_correct=1 AND q.exam_id=?", (eid,))
    mastered = int(_row_get(mastered_row, "c"))

    # 只统计 1s~10min 的作答，避免挂机/秒选把时长算歪
    days = db.query(
        "SELECT substr(a.created_at,1,10) d, COUNT(*) c, SUM(a.is_correct) ok, "
        "SUM(CASE WHEN a.duration_ms BETWEEN 1000 AND 600000 THEN a.duration_ms ELSE 0 END) ms "
        "FROM attempts a JOIN questions q ON q.id=a.question_id WHERE q.exam_id=? "
        "GROUP BY d ORDER BY d DESC LIMIT 14", (eid,))
    bookmarks = int(_row_get(db.query_one(
        "SELECT COUNT(*) c FROM bookmarks b JOIN questions q ON q.id=b.question_id WHERE q.exam_id=?", (eid,)), "c"))
    wrong_q = int(_row_get(
        db.query_one(LATEST + "SELECT COUNT(*) c FROM ranked r JOIN questions q ON q.id=r.question_id"
                              " WHERE r.rn=1 AND r.is_correct=0 AND q.exam_id=?", (eid,)), "c"))
    sessions = int(_row_get(db.query_one("SELECT COUNT(*) c FROM sessions WHERE exam_id=?", (eid,)), "c"))
    today = db.query_one(
        "SELECT COUNT(*) c, "
        "SUM(CASE WHEN a.duration_ms BETWEEN 1000 AND 600000 THEN a.duration_ms ELSE 0 END) ms "
        "FROM attempts a JOIN questions q ON q.id=a.question_id "
        "WHERE q.exam_id=? AND substr(a.created_at,1,10)=date('now','localtime')", (eid,))
    time_row = db.query_one(
        "SELECT COUNT(*) c, COALESCE(SUM(duration_ms),0) ms FROM attempts a "
        "JOIN questions q ON q.id=a.question_id "
        "WHERE q.exam_id=? AND a.duration_ms BETWEEN 1000 AND 600000", (eid,))
    timed = int(_row_get(time_row, "c"))
    study_ms = int(_row_get(time_row, "ms"))
    today_ms = int(_row_get(today, "ms"))
    today_c = int(_row_get(today, "c"))
    return {
        "exam_id": eid,
        "total_questions": total_q,
        "by_type": {"single": by_type.get("single", 0), "multiple": by_type.get("multiple", 0),
                    "judge": by_type.get("judge", 0), "blank": by_type.get("blank", 0),
                    "short": by_type.get("short", 0)},
        "total_attempts": total_attempts,
        "answered_questions": answered_q,
        "coverage": round(answered_q * 100.0 / total_q, 1) if total_q else 0.0,
        "accuracy": latest,
        "mastered": mastered,
        "mastery": round(mastered * 100.0 / total_q, 1) if total_q else 0.0,
        "wrong_questions": wrong_q,
        "bookmarks": bookmarks,
        "sessions": sessions,
        "today_attempts": today_c,
        # —— 时间维度 ——
        "study_seconds": round(study_ms / 1000.0, 1),
        "today_seconds": round(today_ms / 1000.0, 1),
        "avg_seconds": round(study_ms / 1000.0 / timed, 1) if timed else 0.0,
        "avg_seconds_today": round(today_ms / 1000.0 / today_c, 1) if today_c else 0.0,
        "timed_attempts": timed,
        "trend": [
            {"date": r["d"], "attempts": r["c"], "correct": int(r["ok"] or 0),
             "seconds": round(int(r["ms"] or 0) / 1000.0, 1)}
            for r in reversed(days)
        ],
    }


def wrong_questions(limit: int = 100, kp: Optional[str] = None,
                    exam_id: Optional[str] = None) -> List[Dict[str, Any]]:
    eid = _exam(exam_id)
    sql = LATEST + """
    SELECT q.*, r.is_correct, r.created_at AS last_at, r.duration_ms AS last_duration_ms,
           (SELECT COUNT(*) FROM attempts a2 WHERE a2.question_id=q.id AND a2.is_correct=0) AS wrong_count
    FROM ranked r JOIN questions q ON q.id = r.question_id
    WHERE r.rn = 1 AND r.is_correct = 0 AND q.exam_id = ?
    """
    params: List[Any] = [eid]
    if kp:
        sql += " AND q.kp_id = ?"
        params.append(kp)
    sql += " ORDER BY wrong_count DESC, r.created_at DESC LIMIT ?"
    params.append(limit)
    out = []
    for r in db.query(sql, params):
        out.append({
            "id": r["id"], "exam": r["exam_id"], "stem": r["stem"], "type": r["type"], "kp": r["kp_id"],
            "difficulty": r["difficulty"], "wrong_count": r["wrong_count"], "last_at": r["last_at"],
            "last_seconds": round(int(r["last_duration_ms"] or 0) / 1000.0, 1),
            "answer_text": r["answer_text"], "answer": json.loads(r["answer"]),
            "options": json.loads(r["options"]), "explanation": r["explanation"],
        })
    return out


def partial_multiple(limit: int = 200, exam_id: Optional[str] = None) -> Dict[str, Any]:
    """收集「多选题少选」的题：选了非空子集但没选全，最近一次仍如此。

    返回明细 + 按知识点分布 + 最常漏选的选项，供专项攻克。
    """
    eid = _exam(exam_id)
    rows = db.query(
        LATEST + """
        SELECT q.id, q.stem, q.options, q.answer, q.answer_text, q.kp_id,
               r.user_answer, r.created_at, r.duration_ms
        FROM ranked r JOIN questions q ON q.id = r.question_id
        WHERE r.rn = 1 AND q.exam_id = ? AND q.type = 'multiple'
        """,
        (eid,),
    )

    partial_ids: List[str] = []
    items: List[Dict[str, Any]] = []
    missing_counter: Dict[str, int] = {}
    kp_counter: Dict[str, int] = {}
    for r in rows:
        correct = set(json.loads(r["answer"] or "[]"))
        user = set(json.loads(r["user_answer"] or "[]")) if r["user_answer"] else set()
        if not user or not correct:
            continue
        if not user < correct:          # 必须是非空真子集（少选）；全选或错选都不算
            continue
        missing = [k for k in sorted(correct) if k not in user]
        partial_ids.append(r["id"])
        for key in missing:
            missing_counter[key] = missing_counter.get(key, 0) + 1
        kp_counter[r["kp_id"]] = kp_counter.get(r["kp_id"], 0) + 1
        items.append({
            "id": r["id"], "stem": r["stem"], "type": "multiple",
            "kp": r["kp_id"], "answer": sorted(correct),
            "answer_text": r["answer_text"],
            "options": json.loads(r["options"] or "[]"),
            "user_answer": sorted(user),
            "missing": missing,
            "last_at": r["created_at"],
            "last_seconds": round(int(r["duration_ms"] or 0) / 1000.0, 1),
        })

    items.sort(key=lambda x: (-len(x["missing"]), x["last_at"] or ""))
    kp_names = {r["id"]: r["name"] for r in db.query(
        "SELECT id, name FROM knowledge_points WHERE exam_id=?", (eid,))}

    return {
        "items": items[:limit],
        "total": len(items),
        "question_ids": partial_ids,
        "by_kp": [
            {"kp": k, "name": kp_names.get(k, k), "count": v}
            for k, v in sorted(kp_counter.items(), key=lambda kv: -kv[1])
        ],
        "missing_options": [
            {"key": k, "count": v} for k, v in sorted(missing_counter.items(), key=lambda kv: -kv[1])
        ],
    }


def weak_kps(limit: int = 4, exam_id: Optional[str] = None) -> List[Dict[str, Any]]:
    stats = kp_stats(exam_id)
    scored = [s for s in stats if s["attempts"] > 0]
    scored.sort(key=lambda s: (s["accuracy"], -s["unmastered"]))
    picked = scored[:limit]
    if len(picked) < limit:
        rest = [s for s in stats if s["attempts"] == 0]
        rest.sort(key=lambda s: -s["total"])
        picked += rest[: limit - len(picked)]
    return picked


def filter_question_ids(kp: List[str], types: List[str], difficulty: List[str],
                        mode: str, limit: int, exam_id: Optional[str] = None,
                        unanswered_only: bool = False) -> List[str]:
    """按条件挑选题目 ID；mode 决定题目范围与顺序。"""
    eid = _exam(exam_id)
    where, params = ["q.exam_id = ?"], [eid]
    if kp:
        where.append("q.kp_id IN (%s)" % ",".join("?" * len(kp)))
        params += kp
    if types:
        where.append("q.type IN (%s)" % ",".join("?" * len(types)))
        params += types
    if difficulty:
        where.append("q.difficulty IN (%s)" % ",".join("?" * len(difficulty)))
        params += difficulty
    # 模拟考试/自选时只抽没做过的题
    if unanswered_only:
        where.append("q.id NOT IN (SELECT question_id FROM attempts)")

    if mode == "partial":
        picked = [x["id"] for x in partial_multiple(500, eid)["items"]]
        if not picked:
            return []
        where.append("q.id IN (%s)" % ",".join("?" * len(picked)))
        params += picked
        sql = ("SELECT q.id FROM questions q WHERE " + " AND ".join(where) +
               " ORDER BY RANDOM() LIMIT ?")
    elif mode == "wrong":
        sql = (LATEST + " SELECT q.id FROM ranked r JOIN questions q ON q.id=r.question_id "
               "WHERE r.rn=1 AND r.is_correct=0 AND " + " AND ".join(where) +
               " ORDER BY r.created_at DESC LIMIT ?")
    elif mode == "bookmark":
        sql = ("SELECT q.id FROM questions q JOIN bookmarks b ON b.question_id=q.id WHERE " +
               " AND ".join(where) + " ORDER BY b.created_at DESC LIMIT ?")
    elif mode == "unanswered":
        sql = ("SELECT q.id FROM questions q WHERE " + " AND ".join(where) +
               " AND q.id NOT IN (SELECT question_id FROM attempts) ORDER BY q.id LIMIT ?")
    elif mode == "weak":
        ids = [s["id"] for s in weak_kps(3, eid)]
        if ids:
            where.append("q.kp_id IN (%s)" % ",".join("?" * len(ids)))
            params += ids
        sql = ("SELECT q.id FROM questions q WHERE " + " AND ".join(where) +
               " AND q.id NOT IN (SELECT question_id FROM attempts WHERE is_correct=1)"
               " ORDER BY RANDOM() LIMIT ?")
    else:
        order = "RANDOM()" if mode in ("random", "exam") else "q.id"
        sql = "SELECT q.id FROM questions q WHERE " + " AND ".join(where) + f" ORDER BY {order} LIMIT ?"
    params.append(limit)
    return [r["id"] for r in db.query(sql, params)]
