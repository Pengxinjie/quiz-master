"""SQLite 数据访问层（仅用标准库 sqlite3，零外部依赖，便于本地部署）。"""
import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import config

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_points (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    sort INTEGER DEFAULT 0,
    active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,                 -- single | multiple | judge
    stem TEXT NOT NULL,
    options TEXT NOT NULL,              -- JSON [{key,text}]
    answer TEXT NOT NULL,               -- JSON ["A"] / ["T"]
    answer_text TEXT NOT NULL,          -- 展示用答案
    original_answer TEXT,               -- 原始题库答案（可追溯）
    score INTEGER DEFAULT 2,
    difficulty TEXT DEFAULT 'easy',
    kp_id TEXT NOT NULL,
    tags TEXT DEFAULT '[]',
    explanation TEXT DEFAULT '',
    origin TEXT DEFAULT 'sample',       -- docs | sample | custom
    source_file TEXT,
    source_sheet TEXT,
    source_row INTEGER,
    source_locator TEXT DEFAULT '',
    source_quote TEXT DEFAULT '',
    verify_status TEXT DEFAULT 'keyed', -- verified | keyed | flagged | corrected | custom
    verify_note TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    filters TEXT DEFAULT '{}',
    question_ids TEXT DEFAULT '[]',
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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


# ---------------------------------------------------------------- seeding
def init_db(seed_path: Path = None) -> Dict[str, int]:
    """建表并同步题库。questions 以 seed 为准，作答记录/收藏不受影响。"""
    seed_path = seed_path or config.SEED_PATH
    with _lock, connect() as conn:
        conn.executescript(SCHEMA)
        conn.commit()

    seed_model_profiles()

    if not Path(seed_path).exists():
        return {"questions": 0, "knowledge_points": 0}

    payload = json.loads(Path(seed_path).read_text(encoding="utf-8"))
    kps = payload.get("knowledge_points", [])
    questions = payload.get("questions", [])
    stamp = now()

    kp_rows = [(k["id"], k["name"], k.get("description", ""), int(k.get("sort", 0))) for k in kps]
    executemany(
        "INSERT INTO knowledge_points(id,name,description,sort) VALUES(?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET name=excluded.name, description=excluded.description, sort=excluded.sort",
        kp_rows,
    )

    rows = []
    for q in questions:
        rows.append((
            q["id"], q["type"], q["stem"], json.dumps(q["options"], ensure_ascii=False),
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
        "INSERT INTO questions(id,type,stem,options,answer,answer_text,original_answer,score,difficulty,"
        "kp_id,tags,explanation,origin,source_file,source_sheet,source_row,source_locator,source_quote,"
        "verify_status,verify_note,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET type=excluded.type, stem=excluded.stem, options=excluded.options,"
        "answer=excluded.answer, answer_text=excluded.answer_text, original_answer=excluded.original_answer,"
        "score=excluded.score, difficulty=excluded.difficulty, kp_id=excluded.kp_id, tags=excluded.tags,"
        "explanation=excluded.explanation, origin=excluded.origin, source_file=excluded.source_file,"
        "source_sheet=excluded.source_sheet, source_row=excluded.source_row, source_locator=excluded.source_locator,"
        "source_quote=excluded.source_quote, verify_status=excluded.verify_status, verify_note=excluded.verify_note",
        rows,
    )

    # 题库重建后清掉已不在 seed 里的题目（手动录入的 custom 保留），避免旧题残留
    keep = {q["id"] for q in questions}
    with _lock, connect() as conn:
        stale = [r["id"] for r in conn.execute(
            "SELECT id FROM questions WHERE origin <> 'custom'") if r["id"] not in keep]
        for i in range(0, len(stale), 300):
            part = stale[i:i + 300]
            marks = ",".join("?" * len(part))
            conn.execute(f"DELETE FROM attempts WHERE question_id IN ({marks})", part)
            conn.execute(f"DELETE FROM bookmarks WHERE question_id IN ({marks})", part)
            conn.execute(f"DELETE FROM question_feedback WHERE question_id IN ({marks})", part)
            conn.execute(f"DELETE FROM questions WHERE id IN ({marks})", part)
        conn.commit()
    return {"questions": len(rows), "knowledge_points": len(kp_rows)}
