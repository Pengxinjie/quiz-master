"""题库维护接口：Excel/CSV 导入、手动新增、删除自定义题。"""
import io
import json
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request

from .. import db
from ..schemas import QuestionCreate
from ..services import grading

router = APIRouter(prefix="/api", tags=["admin"])

TYPE_ALIAS = {
    "单选": "single", "单选题": "single", "single": "single",
    "多选": "multiple", "多选题": "multiple", "multiple": "multiple",
    "判断": "judge", "判断题": "judge", "judge": "judge",
}
COLUMN_ALIAS = {
    "stem": ["题干", "试题题干(必填)", "题目", "题目内容"],
    "type": ["题型", "试题类型 (必填)", "类型"],
    "options": ["选项", "选项 （用英文'|'隔开）", "选项(用英文|隔开)"],
    "answer": ["答案(必填)", "答案", "正确答案"],
    "explanation": ["解析", "试题解析", "答案解析"],
    "kp": ["知识点", "分类"],
    "score": ["分数（必填）", "分数"],
    "difficulty": ["难易度 (必填)", "难易度", "难度"],
}


def _pick(columns: List[str], key: str) -> Optional[str]:
    for col in columns:
        clean = re.sub(r"\s+", " ", str(col)).strip()
        for alias in COLUMN_ALIAS[key]:
            if clean == alias or clean.startswith(alias):
                return col
    return None


def _resolve_kp(name: Optional[str]) -> str:
    if not name:
        return "kp-market"
    row = db.query_one("SELECT id FROM knowledge_points WHERE name=?", (name.strip(),))
    if row:
        return row["id"]
    row = db.query_one("SELECT id FROM knowledge_points WHERE id=?", (name.strip(),))
    if row:
        return row["id"]
    kp_id = "kp-custom-" + re.sub(r"\W", "", str(name))[:12]
    db.execute("INSERT OR IGNORE INTO knowledge_points(id,name,description,sort) VALUES(?,?,?,?)",
               (kp_id, str(name).strip(), "导入生成的知识点", 99))
    return kp_id


def _parse_rows(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    inserted, skipped, errors = 0, 0, []
    existing = int(db.query_one("SELECT COUNT(*) c FROM questions WHERE id LIKE 'C%'")["c"])
    seq = existing
    for idx, row in enumerate(rows, start=2):
        columns = list(row.keys())
        stem_col, type_col = _pick(columns, "stem"), _pick(columns, "type")
        ans_col, opt_col = _pick(columns, "answer"), _pick(columns, "options")
        if not (stem_col and type_col and ans_col):
            skipped += 1
            errors.append(f"第 {idx} 行：缺少题干/题型/答案列")
            continue
        stem = str(row.get(stem_col) or "").strip()
        qtype = TYPE_ALIAS.get(re.sub(r"\s+", "", str(row.get(type_col) or "")))
        raw_answer = re.sub(r"\s+", "", str(row.get(ans_col) or ""))
        if not stem or not qtype or not raw_answer:
            skipped += 1
            errors.append(f"第 {idx} 行：题干/题型/答案为空")
            continue
        if qtype == "judge":
            options = [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}]
            answer = ["T"] if raw_answer in ("正确", "对", "T", "√") else ["F"]
        else:
            texts = [t.strip() for t in str(row.get(opt_col) or "").split("|") if t.strip()]
            if len(texts) < 2:
                skipped += 1
                errors.append(f"第 {idx} 行：选项不足两项")
                continue
            options = [{"key": chr(65 + i), "text": t} for i, t in enumerate(texts)]
            answer = sorted({c for c in raw_answer.upper() if "A" <= c <= chr(64 + len(options))})
            if not answer:
                skipped += 1
                errors.append(f"第 {idx} 行：答案与选项不匹配")
                continue
        seq += 1
        qid = f"C{seq:03d}"
        expl_col = _pick(columns, "explanation")
        kp_col = _pick(columns, "kp")
        explanation = str(row.get(expl_col) or "").strip() if expl_col else ""
        db.execute(
            "INSERT OR REPLACE INTO questions(id,type,stem,options,answer,answer_text,original_answer,score,"
            "difficulty,kp_id,tags,explanation,origin,source_file,source_sheet,source_row,source_locator,"
            "source_quote,verify_status,verify_note,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (qid, qtype, stem, json.dumps(options, ensure_ascii=False),
             json.dumps(answer, ensure_ascii=False),
             ("正确" if answer == ["T"] else "错误") if qtype == "judge" else "".join(answer),
             raw_answer, int(row.get(_pick(columns, "score") or "", 2) or 2) if _pick(columns, "score") else 2,
             "easy", _resolve_kp(str(row.get(kp_col) or "") if kp_col else ""),
             json.dumps([], ensure_ascii=False), explanation, "custom", "手动/批量导入", "", idx, f"导入第 {idx} 行",
             stem, "custom", "由导入生成，未经原文校对", db.now()),
        )
        inserted += 1
    db.execute("INSERT INTO imports(filename,total,inserted,updated,skipped,created_at) VALUES(?,?,?,?,?,?)",
               ("batch", len(rows), inserted, 0, skipped, db.now()))
    return {"inserted": inserted, "skipped": skipped, "errors": errors[:10]}


@router.post("/import")
async def import_file(request: Request, filename: str = Query("", description="原始文件名，用于判断 xlsx/csv")) -> Dict[str, Any]:
    """直接读取请求体（避免 multipart 依赖）：前端以 blob 上传并在 query 带文件名。"""
    raw = await request.body()
    name = (filename or request.headers.get("x-filename", "")).lower()
    if not raw:
        raise HTTPException(400, "未接收到文件内容")
    try:
        if name.endswith(".csv"):
            import pandas as pd
            df = pd.read_csv(io.BytesIO(raw))
        else:
            import pandas as pd
            df = pd.read_excel(io.BytesIO(raw), sheet_name=0, header=0)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"文件解析失败：{exc}") from exc
    df = df.fillna("")
    return _parse_rows(df.to_dict(orient="records"))


@router.get("/imports")
def imports() -> Dict[str, Any]:
    rows = db.query("SELECT * FROM imports ORDER BY id DESC LIMIT 20")
    return {"items": [dict(r) for r in rows]}


@router.post("/questions", status_code=201)
def create_question(payload: QuestionCreate) -> Dict[str, Any]:
    if payload.type not in ("single", "multiple", "judge"):
        raise HTTPException(400, "题型需为 single/multiple/judge")
    seq = int(db.query_one("SELECT COUNT(*) c FROM questions WHERE id LIKE 'C%'")["c"]) + 1
    qid = f"C{seq:03d}"
    options = payload.options if payload.type != "judge" else [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}]
    answer = grading.normalize_answer(payload.type, payload.answer)
    if not answer:
        raise HTTPException(400, "答案无效")
    db.execute(
        "INSERT OR REPLACE INTO questions(id,type,stem,options,answer,answer_text,original_answer,score,difficulty,"
        "kp_id,tags,explanation,origin,source_file,source_sheet,source_row,source_locator,source_quote,"
        "verify_status,verify_note,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (qid, payload.type, payload.stem, json.dumps(options, ensure_ascii=False),
         json.dumps(answer, ensure_ascii=False), "".join(answer) if payload.type != "judge"
         else ("正确" if answer == ["T"] else "错误"),
         "", payload.score, payload.difficulty, _resolve_kp(payload.kp),
         json.dumps(payload.tags, ensure_ascii=False), payload.explanation, "custom",
         "手动录入", "", 0, payload.source_note, payload.stem, "custom", "手动录入，建议补充原文依据", db.now()),
    )
    return {"id": qid}


@router.delete("/questions/{question_id}")
def delete_question(question_id: str) -> Dict[str, Any]:
    row = db.query_one("SELECT origin FROM questions WHERE id=?", (question_id,))
    if not row:
        raise HTTPException(404, "题目不存在")
    if row["origin"] != "custom":
        raise HTTPException(400, "只允许删除自定义题目")
    db.execute("DELETE FROM questions WHERE id=?", (question_id,))
    db.execute("DELETE FROM bookmarks WHERE question_id=?", (question_id,))
    return {"deleted": True}
