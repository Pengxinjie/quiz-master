"""考试（科目）管理：列表、时间轴、新增、改名、删除、切换、材料自动生成题库。"""
import json
import re
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException

from .. import db
from ..schemas import ExamPayload, ExamUpdate, GeneratePayload
from ..services import grading, llm

router = APIRouter(prefix="/api/exams", tags=["exams"])

TYPE_CN = {"single": "单选题", "multiple": "多选题", "judge": "判断题", "blank": "填空题", "short": "简答题"}

GEN_PROMPT = """你是考试命题专家。根据给定材料出题，要求：
1. 只输出 JSON 数组，不要任何解释、Markdown 代码块或多余文字；
2. 每道题字段：type(single|multiple|judge|blank|short)、stem、options、answer、explanation、kp；
3. 单选题 options 为 [{"key":"A","text":"..."}...]，answer 为 ["A"]；多选题 answer 为多个字母；
4. 判断题 options 留空数组，answer 为 ["T"] 或 ["F"]（T=正确，F=错误），stem 需是完整陈述句；
5. 填空题 stem 用 ____ 表示空，answer 为逐空答案数组；简答题 answer 为关键词数组；
6. 材料可能是讲义、规范、公告、产品文档或已有试题，不一定已经是题目：
   若已有题目则按原意改写，若只是叙述性资料，请先提炼可考核的知识点再出题；
7. 题目必须完全来源于材料，不要编造材料之外的内容；kp 填知识点名称。
"""


def _out(row: Any, active: str) -> Dict[str, Any]:
    today = db.now()[:10]
    exam_at = row["exam_at"] or ""
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"] or "",
        "exam_at": exam_at,
        "question_count": int(row["question_count"] or 0),
        "answered_count": int(row["answered_count"] or 0),
        "attempt_count": int(row["attempt_count"] or 0) if "attempt_count" in row.keys() else 0,
        "kp_count": int(row["kp_count"] or 0),
        "last_activity": row["last_activity"] or "",
        "active": row["id"] == active,
        "created_at": row["created_at"],
        "status": ("done" if exam_at and exam_at < today
                   else "today" if exam_at == today
                   else "upcoming" if exam_at else "undated"),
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
    exam_id = db.create_exam(name, payload.description, payload.exam_at)
    row = db.query_one(
        "SELECT e.*, 0 AS question_count, 0 AS answered_count, 0 AS kp_count, 0 AS attempt_count,"
        " '' AS last_activity FROM exams e WHERE e.id=?", (exam_id,))
    return _out(row, db.active_exam_id())


@router.put("/{exam_id}")
def update_exam(exam_id: str, payload: ExamUpdate) -> Dict[str, Any]:
    if not db.get_exam(exam_id):
        raise HTTPException(404, "考试不存在")
    db.update_exam(exam_id, payload.name or "", payload.description, payload.exam_at)
    row = db.query_one("SELECT * FROM exams WHERE id=?", (exam_id,))
    return {"id": row["id"], "name": row["name"], "description": row["description"],
            "exam_at": row["exam_at"] or ""}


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


# ------------------------------------------------------------------ 材料自动出题
def _extract_json(text: str) -> List[Dict[str, Any]]:
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        raise HTTPException(400, "模型未返回结构化题目，请重试或换用更短的材料")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"模型返回的 JSON 无法解析：{exc}") from exc
    if not isinstance(data, list):
        raise HTTPException(400, "模型返回内容不是题目数组")
    return data[:50]


def _clean_options(raw: Any) -> List[Dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out = []
    for i, opt in enumerate(raw[:6]):
        if isinstance(opt, dict):
            key = str(opt.get("key") or chr(65 + i)).strip().upper()[:1]
            text = str(opt.get("text") or "").strip()
        else:
            key, text = chr(65 + i), str(opt).strip()
        if text:
            out.append({"key": key, "text": text})
    return out


def _save_generated(exam_id: str, items: List[Dict[str, Any]], kp_hint: str,
                    material: str) -> Dict[str, Any]:
    from .admin import _exam_prefix, _resolve_kp, guess_kp

    prefix = _exam_prefix(exam_id)
    seq = int(db.query_one("SELECT COUNT(*) c FROM questions WHERE exam_id=? AND id LIKE ?",
                           (exam_id, f"{prefix}-%"))["c"])
    inserted, skipped, errors = 0, 0, []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            skipped += 1
            continue
        qtype = str(item.get("type") or "").strip().lower()
        stem = str(item.get("stem") or "").strip()
        if qtype not in grading.ALL_TYPES or not stem:
            skipped += 1
            errors.append(f"第 {idx} 题：题型或题干缺失")
            continue
        options = [] if qtype in ("blank", "short") else _clean_options(item.get("options"))
        if qtype == "judge":
            options = [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}]
        answer = grading.normalize_answer(qtype, item.get("answer") or [])
        if answer and qtype == "multiple":
            answer = sorted(set(answer))
        if not answer:
            skipped += 1
            errors.append(f"第 {idx} 题：答案无效")
            continue
        if qtype in ("single", "multiple") and len(options) < 2:
            skipped += 1
            errors.append(f"第 {idx} 题：选项不足")
            continue
        if qtype == "judge":
            text = "正确" if answer == ["T"] else "错误"
        elif qtype == "short":
            text = " / ".join(answer)
        elif qtype == "blank":
            text = "；".join(f"{i + 1}. {a}" for i, a in enumerate(answer))
        else:
            text = "".join(answer)
        seq += 1
        qid = f"{prefix}-{seq:04d}"
        kp_name = kp_hint or str(item.get("kp") or "").strip() or guess_kp(stem)
        db.execute(
            "INSERT OR REPLACE INTO questions(id,exam_id,type,stem,options,answer,answer_text,original_answer,"
            "score,difficulty,kp_id,tags,explanation,origin,source_file,source_sheet,source_row,source_locator,"
            "source_quote,verify_status,verify_note,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (qid, exam_id, qtype, stem, json.dumps(options, ensure_ascii=False),
             json.dumps(answer, ensure_ascii=False), text, "", 2, "medium",
             _resolve_kp(kp_name, exam_id), json.dumps(["AI生成"], ensure_ascii=False),
             str(item.get("explanation") or "").strip(), "ai", "AI 生成",
             "", 0, "AI 依据材料生成", material[:800], "ai",
             "模型生成，请对照材料核对后使用", db.now()),
        )
        inserted += 1
    return {"inserted": inserted, "skipped": skipped, "errors": errors[:8]}


@router.post("/{exam_id}/generate")
async def generate_questions(exam_id: str, payload: GeneratePayload) -> Dict[str, Any]:
    """用材料原文调用模型自动出题（材料为空时按知识点扩写）。"""
    exam = db.get_exam(exam_id)
    if not exam:
        raise HTTPException(404, "考试不存在")
    cfg = llm.load_config()
    if not cfg.enabled:
        raise HTTPException(400, "模型未启用，请先在「模型与密钥」配置本地部署或 API 通道")
    material = (payload.material or "").strip()
    images = [u for u in (payload.images or []) if str(u).startswith("data:image/")][:4]
    if not material and not images:
        raise HTTPException(400, "请提供材料文本或材料照片")
    if len(material) > 12000:
        material = material[:12000]
    type_cn = "、".join(TYPE_CN.get(t, t) for t in payload.types) or "单选题、判断题"
    ask = (
        f"请围绕以下材料出 {payload.count} 道题，题型限定：{type_cn}。\n"
        f"知识点提示：{payload.kp or '按内容自动判断'}。\n"
    )
    ask += f"\n材料：\n{material}" if material else "\n请直接依据随附图片中的材料内容出题。"
    user_msg: Dict[str, Any] = {"role": "user", "content": ask}
    if images:
        user_msg["images"] = images
    messages = [{"role": "system", "content": GEN_PROMPT}, user_msg]
    try:
        text = await llm.complete(cfg, messages)
    except llm.LLMError as exc:
        raise HTTPException(400, f"{exc}") from exc
    items = _extract_json(text)
    result = _save_generated(exam_id, items, payload.kp, material)
    return {"exam": exam_id, "generated": result["inserted"], "skipped": result["skipped"],
            "errors": result["errors"], "model": cfg.model, "provider": cfg.provider}


@router.post("/{exam_id}/materials")
async def import_material(exam_id: str) -> Dict[str, Any]:
    """占位：材料文件请走 /api/import（表格）或 /generate（文本出题）。"""
    raise HTTPException(400, "请使用表格导入接口，或粘贴材料文本用「AI 生成题目」")
