"""SQLite 数据访问层（仅用标准库 sqlite3，零外部依赖，便于本地部署）。"""
import hashlib
import json
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import config

_lock = threading.Lock()

# 首个考试：历史题库全部挂到这场考试下
DEFAULT_EXAM_ID = "exam-zhuanzheng"
DEFAULT_EXAM_NAME = "转正考试"

SCHEMA = """
CREATE TABLE IF NOT EXISTS exams (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    exam_at TEXT DEFAULT '',            -- 考试日期（时间轴排序依据）
    sort INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_points (
    id TEXT PRIMARY KEY,
    exam_id TEXT NOT NULL DEFAULT '""" + DEFAULT_EXAM_ID + """',
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    sort INTEGER DEFAULT 0,
    active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    exam_id TEXT NOT NULL DEFAULT '""" + DEFAULT_EXAM_ID + """',
    type TEXT NOT NULL,                 -- single | multiple | judge | blank | short
    stem TEXT NOT NULL,
    options TEXT NOT NULL,              -- JSON [{key,text}]
    answer TEXT NOT NULL,               -- JSON ["A"] / ["T"] / 填空逐空答案 / 简答关键词
    answer_text TEXT NOT NULL,          -- 展示用答案
    original_answer TEXT,               -- 原始题库答案（可追溯）
    score INTEGER DEFAULT 2,
    difficulty TEXT DEFAULT 'easy',
    kp_id TEXT NOT NULL,
    tags TEXT DEFAULT '[]',
    explanation TEXT DEFAULT '',
    origin TEXT DEFAULT 'sample',       -- docs | sample | custom | import
    source_file TEXT,
    source_sheet TEXT,
    source_row INTEGER,
    source_locator TEXT DEFAULT '',
    source_quote TEXT DEFAULT '',
    verify_status TEXT DEFAULT 'keyed', -- verified | keyed | flagged | corrected | custom
    verify_note TEXT DEFAULT '',
    locked INTEGER DEFAULT 0,           -- 人工改过的题，题库同步时不再覆盖
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deleted_questions (
    id TEXT PRIMARY KEY,
    deleted_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    exam_id TEXT DEFAULT '""" + DEFAULT_EXAM_ID + """',
    mode TEXT NOT NULL,
    filters TEXT DEFAULT '{}',
    question_ids TEXT DEFAULT '[]',
    duration_sec INTEGER DEFAULT 0,     -- 模拟考试时限，0 表示不限时
    duration_ms INTEGER DEFAULT 0,      -- 实际用时
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id TEXT DEFAULT '',
    session_id TEXT,
    question_id TEXT NOT NULL,
    user_answer TEXT NOT NULL,
    is_correct INTEGER NOT NULL,
    score INTEGER DEFAULT 0,
    duration_ms INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_q ON attempts(question_id);
CREATE INDEX IF NOT EXISTS idx_attempts_session ON attempts(session_id);
CREATE TABLE IF NOT EXISTS bookmarks (
    question_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
    question_id TEXT PRIMARY KEY,
    content TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    question_id TEXT,
    provider TEXT,
    model TEXT,
    prompt TEXT,
    response TEXT,
    latency_ms INTEGER,
    ok INTEGER DEFAULT 1,
    error TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id TEXT DEFAULT '',
    filename TEXT,
    total INTEGER DEFAULT 0,
    inserted INTEGER DEFAULT 0,
    updated INTEGER DEFAULT 0,
    skipped INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL,             -- local | api
    base_url TEXT DEFAULT '',
    model TEXT DEFAULT '',
    api_key TEXT DEFAULT '',
    think INTEGER DEFAULT 0,
    note TEXT DEFAULT '',
    sort INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS question_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other', -- stem | option | answer | explain | other
    content TEXT NOT NULL,
    user_answer TEXT DEFAULT '',
    status TEXT DEFAULT 'open',         -- open | resolved
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_q ON question_feedback(question_id);
"""


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(config.DB_PATH), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def query(sql: str, params: Iterable = ()) -> List[sqlite3.Row]:
    with _lock, connect() as conn:
        return conn.execute(sql, tuple(params)).fetchall()


def query_one(sql: str, params: Iterable = ()) -> Optional[sqlite3.Row]:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: Iterable = ()) -> int:
    with _lock, connect() as conn:
        cur = conn.execute(sql, tuple(params))
        conn.commit()
        return cur.lastrowid


def executemany(sql: str, rows: List[Iterable]) -> None:
    with _lock, connect() as conn:
        conn.executemany(sql, rows)
        conn.commit()


# ---------------------------------------------------------------- settings
def get_settings() -> Dict[str, str]:
    data = {k: str(v) for k, v in config.DEFAULT_AI.items()}
    for row in query("SELECT key, value FROM settings"):
        data[row["key"]] = row["value"]
    return data


def save_settings(values: Dict[str, Any]) -> Dict[str, str]:
    rows = [(k, "" if v is None else str(v)) for k, v in values.items()]
    if rows:
        executemany(
            "INSERT INTO settings(key, value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            rows,
        )
    return get_settings()


# ---------------------------------------------------------------- exams
def slugify(name: str, fallback: str = "exam") -> str:
    text = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fa5]+", "-", (name or "").strip()).strip("-").lower()
    text = text[:24] or fallback
    return text


def list_exams() -> List[sqlite3.Row]:
    return query(
        "SELECT e.*,"
        " (SELECT COUNT(*) FROM questions q WHERE q.exam_id=e.id) AS question_count,"
        " (SELECT COUNT(DISTINCT a.question_id) FROM attempts a JOIN questions q ON q.id=a.question_id"
        "  WHERE q.exam_id=e.id) AS answered_count,"
        " (SELECT COUNT(*) FROM knowledge_points k WHERE k.exam_id=e.id) AS kp_count,"
        " (SELECT COUNT(*) FROM attempts a WHERE a.exam_id=e.id) AS attempt_count,"
        " (SELECT MAX(a.created_at) FROM attempts a WHERE a.exam_id=e.id) AS last_activity"
        " FROM exams e ORDER BY e.exam_at, e.sort, e.created_at"
    )


def get_exam(exam_id: str) -> Optional[sqlite3.Row]:
    if not exam_id:
        return None
    return query_one("SELECT * FROM exams WHERE id=?", (exam_id,))


def create_exam(name: str, description: str = "", exam_at: str = "") -> str:
    base = slugify(name)
    if not re.fullmatch(r"[a-z0-9-]+", base or "") or len(base) > 20:
        base = "exam-" + hashlib.md5(name.encode("utf-8")).hexdigest()[:6]
    else:
        base = "exam-" + base
    exam_id = base
    i = 2
    while query_one("SELECT 1 FROM exams WHERE id=?", (exam_id,)):
        exam_id = f"{base}-{i}"
        i += 1
    sort = query_one("SELECT COALESCE(MAX(sort),0)+1 s FROM exams")
    execute(
        "INSERT INTO exams(id,name,description,exam_at,sort,created_at) VALUES(?,?,?,?,?,?)",
        (exam_id, name.strip() or "未命名考试", description.strip(), (exam_at or "").strip(),
         int(sort["s"]) if sort else 1, now()),
    )
    return exam_id


def update_exam(exam_id: str, name: str = "", description: Optional[str] = None,
                exam_at: Optional[str] = None) -> None:
    if name:
        execute("UPDATE exams SET name=? WHERE id=?", (name.strip(), exam_id))
    if description is not None:
        execute("UPDATE exams SET description=? WHERE id=?", (description.strip(), exam_id))
    if exam_at is not None:
        execute("UPDATE exams SET exam_at=? WHERE id=?", (exam_at.strip(), exam_id))


def delete_exam(exam_id: str) -> None:
    """删除考试及其题目、知识点、作答、收藏、笔记（模型配置等全局数据保留）。"""
    execute("DELETE FROM attempts WHERE exam_id=?", (exam_id,))
    qids = [r["id"] for r in query("SELECT id FROM questions WHERE exam_id=?", (exam_id,))]
    for i in range(0, len(qids), 300):
        part = qids[i:i + 300]
        marks = ",".join("?" * len(part))
        execute(f"DELETE FROM attempts WHERE question_id IN ({marks})", part)
        execute(f"DELETE FROM bookmarks WHERE question_id IN ({marks})", part)
        execute(f"DELETE FROM notes WHERE question_id IN ({marks})", part)
        execute(f"DELETE FROM question_feedback WHERE question_id IN ({marks})", part)
        execute(f"DELETE FROM questions WHERE id IN ({marks})", part)
    execute("DELETE FROM knowledge_points WHERE exam_id=?", (exam_id,))
    execute("DELETE FROM sessions WHERE exam_id=?", (exam_id,))
    execute("DELETE FROM exams WHERE id=?", (exam_id,))
    if active_exam_id() == exam_id:
        first = query_one("SELECT id FROM exams ORDER BY sort, created_at LIMIT 1")
        save_settings({"active_exam_id": first["id"] if first else ""})


def active_exam_id() -> str:
    value = get_settings().get("active_exam_id") or ""
    if value and get_exam(value):
        return value
    row = query_one("SELECT id FROM exams ORDER BY sort, created_at LIMIT 1")
    return row["id"] if row else DEFAULT_EXAM_ID


def set_active_exam(exam_id: str) -> None:
    save_settings({"active_exam_id": exam_id})


def resolve_exam(exam_id: Optional[str] = None) -> str:
    """显式传入的考试优先，其次取当前激活考试。"""
    if exam_id and get_exam(exam_id):
        return exam_id
    return active_exam_id()


# ---------------------------------------------------------------- question edits
def tombstone_question(question_id: str) -> None:
    """记录被删除的题目，题库同步时不会再把答案/题干刷回来。"""
    execute("INSERT OR REPLACE INTO deleted_questions(id,deleted_at) VALUES(?,?)", (question_id, now()))


def edit_question(question_id: str, data: Dict[str, Any]) -> None:
    """人工修改题目：置 locked，后续题库同步不再覆盖。"""
    execute(
        "UPDATE questions SET type=?, stem=?, options=?, answer=?, answer_text=?, explanation=?,"
        " kp_id=?, difficulty=?, score=?, tags=?, verify_status='corrected', locked=1 WHERE id=?",
        (data["type"], data["stem"], json.dumps(data["options"], ensure_ascii=False),
         json.dumps(data["answer"], ensure_ascii=False), data["answer_text"], data["explanation"],
         data["kp_id"], data["difficulty"], int(data["score"]), json.dumps(data["tags"], ensure_ascii=False),
         question_id),
    )


# ---------------------------------------------------------------- notes
def get_note(question_id: str) -> str:
    row = query_one("SELECT content FROM notes WHERE question_id=?", (question_id,))
    return row["content"] if row else ""


def save_note(question_id: str, content: str) -> str:
    text = (content or "").strip()
    if not text:
        execute("DELETE FROM notes WHERE question_id=?", (question_id,))
        return ""
    execute(
        "INSERT INTO notes(question_id,content,updated_at) VALUES(?,?,?) "
        "ON CONFLICT(question_id) DO UPDATE SET content=excluded.content, updated_at=excluded.updated_at",
        (question_id, text, now()),
    )
    return text


# ---------------------------------------------------------------- model profiles
def list_profiles() -> List[sqlite3.Row]:
    return query("SELECT * FROM model_profiles ORDER BY sort ASC, created_at ASC")


def get_profile(profile_id: str) -> Optional[sqlite3.Row]:
    if not profile_id:
        return None
    return query_one("SELECT * FROM model_profiles WHERE id=?", (profile_id,))


def upsert_profile(data: Dict[str, Any]) -> None:
    execute(
        "INSERT INTO model_profiles(id,name,provider,base_url,model,api_key,think,note,sort,created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(id) DO UPDATE SET name=excluded.name, provider=excluded.provider,"
        " base_url=excluded.base_url, model=excluded.model, api_key=excluded.api_key,"
        " think=excluded.think, note=excluded.note, sort=excluded.sort",
        (data["id"], data["name"], data["provider"], data.get("base_url", ""),
         data.get("model", ""), data.get("api_key", ""), int(data.get("think", 0)),
         data.get("note", ""), int(data.get("sort", 0)), now()),
    )


def delete_profile(profile_id: str) -> None:
    execute("DELETE FROM model_profiles WHERE id=?", (profile_id,))


def seed_model_profiles() -> int:
    """首次启动时把旧版 settings 里的单通道配置迁移成「模型配置」条目。

    之后模型列表以 model_profiles 为准，避免「一个 Key 却列出服务商全部模型」。
    """
    total = query_one("SELECT COUNT(*) c FROM model_profiles")
    if total and int(total["c"]) > 0:
        return 0
    s = get_settings()
    created: List[Dict[str, Any]] = []
    if s.get("local_model"):
        created.append({
            "id": "mp-local-default",
            "name": f"本地 {s.get('local_model')}",
            "provider": "local",
            "base_url": s.get("local_base_url", ""),
            "model": s.get("local_model", ""),
            "api_key": "",
            "think": 1 if str(s.get("local_think", "0")) == "1" else 0,
            "note": "本地推理，无需联网",
            "sort": 0,
        })
    if s.get("api_key"):
        created.append({
            "id": "mp-api-default",
            "name": f"API {s.get('api_model')}",
            "provider": "api",
            "base_url": s.get("api_base_url", ""),
            "model": s.get("api_model", ""),
            "api_key": s.get("api_key", ""),
            "think": 0,
            "note": "OpenAI 兼容接口",
            "sort": 1,
        })
    if not created:
        return 0
    for item in created:
        upsert_profile(item)
    default = next((c for c in created if c["provider"] == s.get("provider")), created[0])
    if not s.get("active_profile_id"):
        save_settings({"active_profile_id": default["id"]})
    return len(created)


# ---------------------------------------------------------------- feedback
def list_feedback(status: str = "", limit: int = 100) -> List[sqlite3.Row]:
    sql = (
        "SELECT f.*, q.stem AS stem, q.type AS qtype, q.kp_id AS kp_id"
        " FROM question_feedback f LEFT JOIN questions q ON q.id = f.question_id"
    )
    params: List[Any] = []
    if status:
        sql += " WHERE f.status=?"
        params.append(status)
    sql += " ORDER BY f.id DESC LIMIT ?"
    params.append(max(1, min(limit, 500)))
    return query(sql, params)


def create_feedback(question_id: str, kind: str, content: str, user_answer: str = "") -> int:
    return execute(
        "INSERT INTO question_feedback(question_id,kind,content,user_answer,status,created_at)"
        " VALUES(?,?,?,?, 'open', ?)",
        (question_id, kind, content, user_answer, now()),
    )


def set_feedback_status(feedback_id: int, status: str) -> None:
    execute("UPDATE question_feedback SET status=? WHERE id=?", (status, feedback_id))


def delete_feedback(feedback_id: int) -> None:
    execute("DELETE FROM question_feedback WHERE id=?", (feedback_id,))


# ---------------------------------------------------------------- migration
def _columns(conn: sqlite3.Connection, table: str) -> List[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def migrate() -> None:
    """给旧库补列：考试维度、笔记、模拟考试时限等。全部幂等。"""
    with _lock, connect() as conn:
        conn.executescript(SCHEMA)
        for table, cols in (
            ("exams", [("exam_at", "TEXT DEFAULT ''")]),
            ("knowledge_points", [("exam_id", f"TEXT NOT NULL DEFAULT '{DEFAULT_EXAM_ID}'")]),
            ("questions", [("exam_id", f"TEXT NOT NULL DEFAULT '{DEFAULT_EXAM_ID}'"),
                           ("locked", "INTEGER DEFAULT 0")]),
            ("sessions", [("exam_id", f"TEXT DEFAULT '{DEFAULT_EXAM_ID}'"),
                          ("duration_sec", "INTEGER DEFAULT 0"),
                          ("duration_ms", "INTEGER DEFAULT 0")]),
            ("attempts", [("exam_id", "TEXT DEFAULT ''")]),
            ("imports", [("exam_id", "TEXT DEFAULT ''")]),
        ):
            existing = _columns(conn, table)
            for name, ddl in cols:
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
        conn.commit()

    # 默认考试始终存在，旧数据归入其中
    if not query_one("SELECT 1 FROM exams WHERE id=?", (DEFAULT_EXAM_ID,)):
        execute("INSERT INTO exams(id,name,description,sort,created_at) VALUES(?,?,?,?,?)",
                (DEFAULT_EXAM_ID, DEFAULT_EXAM_NAME, "新工训练营转正考试题库", 0, now()))
    save_settings({"active_exam_id": active_exam_id()})
    execute("UPDATE knowledge_points SET exam_id=? WHERE exam_id IS NULL OR exam_id=''", (DEFAULT_EXAM_ID,))
    execute("UPDATE questions SET exam_id=? WHERE exam_id IS NULL OR exam_id=''", (DEFAULT_EXAM_ID,))
    execute("UPDATE sessions SET exam_id=? WHERE exam_id IS NULL OR exam_id=''", (DEFAULT_EXAM_ID,))
    # 作答记录补上考试归属，后续统计不再依赖题目表 join
    execute("UPDATE attempts SET exam_id=(SELECT q.exam_id FROM questions q WHERE q.id=attempts.question_id)"
            " WHERE exam_id IS NULL OR exam_id=''")
    execute("UPDATE attempts SET exam_id=? WHERE exam_id IS NULL OR exam_id=''", (DEFAULT_EXAM_ID,))


# ---------------------------------------------------------------- seeding
def init_db(seed_path: Path = None) -> Dict[str, int]:
    """建表、迁移并同步题库。questions 以 seed 为准，作答记录/收藏不受影响。"""
    seed_path = seed_path or config.SEED_PATH
    migrate()
    seed_model_profiles()

    if not Path(seed_path).exists():
        return {"questions": 0, "knowledge_points": 0, "exams": 0}

    payload = json.loads(Path(seed_path).read_text(encoding="utf-8"))
    exam_id = payload.get("exam", {}).get("id") or DEFAULT_EXAM_ID
    exam_name = payload.get("exam", {}).get("name") or DEFAULT_EXAM_NAME
    if not get_exam(exam_id):
        execute("INSERT INTO exams(id,name,description,sort,created_at) VALUES(?,?,?,?,?)",
                (exam_id, exam_name, payload.get("exam", {}).get("description", ""), 0, now()))

    kps = payload.get("knowledge_points", [])
    questions = payload.get("questions", [])
    stamp = now()

    kp_rows = [(k["id"], exam_id, k["name"], k.get("description", ""), int(k.get("sort", 0))) for k in kps]
    executemany(
        "INSERT INTO knowledge_points(id,exam_id,name,description,sort) VALUES(?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET exam_id=excluded.exam_id, name=excluded.name,"
        " description=excluded.description, sort=excluded.sort",
        kp_rows,
    )

    rows = []
    # 人工改过的题（locked）与已删除的题不再被题库同步覆盖 / 复活
    locked_ids = {r["id"] for r in query("SELECT id FROM questions WHERE locked=1")}
    deleted_ids = {r["id"] for r in query("SELECT id FROM deleted_questions")}
    for q in questions:
        if q["id"] in locked_ids or q["id"] in deleted_ids:
            continue
        rows.append((
            q["id"], exam_id, q["type"], q["stem"], json.dumps(q["options"], ensure_ascii=False),
            json.dumps(q["answer"], ensure_ascii=False), q.get("answer_text", ""),
            q.get("original_answer", ""), int(q.get("score", 2)), q.get("difficulty", "easy"),
            q["kp"], json.dumps(q.get("tags", []), ensure_ascii=False), q.get("explanation", ""),
            q.get("origin", "sample"),
            (q.get("source") or {}).get("file", ""), (q.get("source") or {}).get("sheet", ""),
            int((q.get("source") or {}).get("row", 0) or 0),
            (q.get("source") or {}).get("locator", ""), (q.get("source") or {}).get("quote", ""),
            (q.get("verify") or {}).get("status", "keyed"), (q.get("verify") or {}).get("note", ""),
            stamp,
        ))
    executemany(
        "INSERT INTO questions(id,exam_id,type,stem,options,answer,answer_text,original_answer,score,difficulty,"
        "kp_id,tags,explanation,origin,source_file,source_sheet,source_row,source_locator,source_quote,"
        "verify_status,verify_note,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET exam_id=excluded.exam_id, type=excluded.type, stem=excluded.stem,"
        " options=excluded.options, answer=excluded.answer, answer_text=excluded.answer_text,"
        " original_answer=excluded.original_answer, score=excluded.score, difficulty=excluded.difficulty,"
        " kp_id=excluded.kp_id, tags=excluded.tags, explanation=excluded.explanation, origin=excluded.origin,"
        " source_file=excluded.source_file, source_sheet=excluded.source_sheet, source_row=excluded.source_row,"
        " source_locator=excluded.source_locator, source_quote=excluded.source_quote,"
        " verify_status=excluded.verify_status, verify_note=excluded.verify_note",
        rows,
    )

    # 题库重建后清掉已不在 seed 里的题目（手动录入 / 其他考试导入的题保留），避免旧题残留
    keep = {q["id"] for q in questions}
    with _lock, connect() as conn:
        stale = [r["id"] for r in conn.execute(
            "SELECT id FROM questions WHERE exam_id=? AND origin NOT IN ('custom','import','ai')"
            " AND COALESCE(locked,0)=0", (exam_id,))
            if r["id"] not in keep]
        for i in range(0, len(stale), 300):
            part = stale[i:i + 300]
            marks = ",".join("?" * len(part))
            conn.execute(f"DELETE FROM attempts WHERE question_id IN ({marks})", part)
            conn.execute(f"DELETE FROM bookmarks WHERE question_id IN ({marks})", part)
            conn.execute(f"DELETE FROM notes WHERE question_id IN ({marks})", part)
            conn.execute(f"DELETE FROM question_feedback WHERE question_id IN ({marks})", part)
            conn.execute(f"DELETE FROM questions WHERE id IN ({marks})", part)
        conn.commit()
    return {"questions": len(rows), "knowledge_points": len(kp_rows), "exams": len(list_exams())}
