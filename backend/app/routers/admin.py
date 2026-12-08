"""题库维护接口：Excel/CSV 导入、手动新增、删除自定义题。"""
import hashlib
import io
import json
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request

from .. import db
from ..schemas import QuestionCreate, QuestionUpdate
from ..services import grading

router = APIRouter(prefix="/api", tags=["admin"])

TYPE_ALIAS = {
    "单选": "single", "单选题": "single", "single": "single",
    "多选": "multiple", "多选题": "multiple", "multiple": "multiple",
    "判断": "judge", "判断题": "judge", "judge": "judge",
    "填空": "blank", "填空题": "blank", "blank": "blank",
    "简答": "short", "简答题": "short", "short": "short", "问答": "short", "问答题": "short",
}
COLUMN_ALIAS = {
    "stem": ["题干", "试题题干(必填)", "题目", "题目内容", "试题"],
    "type": ["题型", "试题类型 (必填)", "类型"],
    "options": ["选项", "选项 （用英文'|'隔开）", "选项(用英文|隔开)"],
    "answer": ["答案(必填)", "答案", "正确答案"],
    "explanation": ["解析", "试题解析", "答案解析"],
    "kp": ["知识点", "分类", "章节"],
    "score": ["分数（必填）", "分数"],
    "difficulty": ["难易度 (必填)", "难易度", "难度"],
    "tags": ["标签", "关键词"],
}
OPTION_COLS = ["选项A", "选项B", "选项C", "选项D", "选项E", "选项F"]

# 表格没给知识点时，按题干关键词粗分，保证统计维度可用
KP_RULES = [
    ("机器学习与深度学习", ["机器学习", "深度学习", "神经网络", "训练", "损失", "梯度", "优化器", "正则",
                             "过拟合", "欠拟合", "卷积", "池化", "交叉验证", "激活函数", "特征", "样本",
                             "分类", "回归", "聚类", "强化学习", "算法", "标注"]),
    ("大模型与 NLP", ["大模型", "LLM", "Transformer", "注意力", "NLP", "BERT", "GPT", "token", "词向量",
                      "prompt", "微调", "RAG", "embedding", "幻觉", "AIGC", "生成式", "智能体", "Agent",
                      "知识库", "向量", "模型"]),
    ("数据工程与治理", ["数据仓库", "ETL", "数据治理", "数据质量", "SQL", "Hive", "Spark", "Flink",
                        "数据湖", "数据集成", "元数据", "主数据", "数据标准", "数据资产", "数据服务",
                        "DataPipeline", "数据建模", "维度", "数据"]),
    ("算力基础设施", ["GPU", "算力", "集群", "调度", "机房", "液冷", "服务器", "带宽", "RDMA",
                       "存储", "网络", "NPU", "芯片", "推理卡", "训练卡", "机柜", "PUE", "智算"]),
    ("云原生与平台", ["云原生", "容器", "Kubernetes", "K8s", "Docker", "虚拟化", "微服务", "DevOps",
                       "CI/CD", "云平台", "IaaS", "PaaS", "SaaS", "Serverless"]),
    ("安全与合规", ["安全", "合规", "隐私", "权限", "加密", "审计", "脱敏", "等保", "风险", "泄露"]),
    ("项目与协作", ["项目", "需求", "敏捷", "沟通", "团队", "文档", "汇报", "流程", "方案", "客户"]),
]


def guess_kp(stem: str) -> str:
    """按题干关键词猜知识点，命中不到就归入综合知识。"""
    text = str(stem or "")
    for name, words in KP_RULES:
        if any(w.lower() in text.lower() for w in words):
            return name
    return "综合知识"


def _pick(columns: List[str], key: str) -> Optional[str]:
    for col in columns:
        clean = re.sub(r"\s+", " ", str(col)).strip()
        for alias in COLUMN_ALIAS[key]:
            if clean == alias or clean.startswith(alias):
                return col
    return None


def _exam_prefix(exam_id: str) -> str:
    digest = hashlib.md5(exam_id.encode("utf-8")).hexdigest()[:3].upper()
    return f"Q{digest}"


def _resolve_kp(name: Optional[str], exam_id: str) -> str:
    label = (name or "").strip() or "综合知识"
    row = db.query_one("SELECT id FROM knowledge_points WHERE exam_id=? AND name=?", (exam_id, label))
    if row:
        return row["id"]
    kp_id = "kp-" + hashlib.md5(f"{exam_id}:{label}".encode("utf-8")).hexdigest()[:8]
    sort = db.query_one("SELECT COALESCE(MAX(sort),0)+1 s FROM knowledge_points WHERE exam_id=?", (exam_id,))
    db.execute(
        "INSERT OR IGNORE INTO knowledge_points(id,exam_id,name,description,sort) VALUES(?,?,?,?,?)",
        (kp_id, exam_id, label, "导入生成的知识点", int(sort["s"]) if sort else 1),
    )
    return kp_id


def _split_options(row: Dict[str, Any], columns: List[str]) -> List[Dict[str, str]]:
    """优先识别「选项A…选项F」独立列，其次识别用 | 分隔的合并列。"""
    single = [str(row.get(c) or "").strip() for c in OPTION_COLS if c in columns]
    if not any(single):
        opt_col = _pick(columns, "options")
        if not opt_col:
            return []
        single = [t.strip() for t in re.split(r"[|｜]", str(row.get(opt_col) or ""))]
    items = [t for t in single if t]
    return [{"key": chr(65 + i), "text": t} for i, t in enumerate(items)]


def clean_stem(stem: str, options: List[Dict[str, str]]) -> str:
    """清洗“题干里混进选项与答案”的脏数据。

    很多 Excel 把「题干 | 选项A | 选项B | … | 答案」写在同一列，
    直接导入会导致题干重复出现选项文字。这里按选项文字命中情况截断。
    """
    text = (stem or "").strip()
    if "|" not in text and "｜" not in text:
        return text
    parts = [p.strip() for p in re.split(r"[|｜]", text) if p.strip()]
    if len(parts) < 2:
        return text
    head, rest = parts[0], " ".join(parts[1:])
    texts = [o["text"] for o in options if o.get("text")]
    if texts:
        hits = sum(1 for t in texts if t and t in rest)
        if hits >= max(2, len(texts) // 2) and len(head) >= 6:
            return head
        return text
    # 题干里带选项但表格没有独立选项列：把后续片段当选项
    if len(parts) >= 3 and len(head) >= 6:
        return head
    return text


def _build_answer(qtype: str, raw: str, options: List[Dict[str, str]]) -> Dict[str, Any]:
    """把表格里的答案文本转成 answer 数组 + 展示文本。"""
    raw = raw.strip()
    if qtype == "judge":
        truthy = {"正确", "对", "T", "TRUE", "√", "A", "Y", "YES"}
        answer = ["T"] if raw.upper() in truthy or raw in truthy else ["F"]
        return {"answer": answer, "text": "正确" if answer == ["T"] else "错误"}
    if qtype == "blank":
        parts = [p.strip() for p in re.split(r"[\n;；]|(?:\d+[.、)])", raw) if p and p.strip()]
        if len(parts) <= 1:
            parts = [p.strip() for p in re.split(r"[、|/]", raw) if p.strip()]
        if not parts:
            return {"answer": [], "text": ""}
        return {"answer": parts, "text": "；".join(f"{i + 1}. {p}" for i, p in enumerate(parts))}
    if qtype == "short":
        keywords = [p.strip() for p in re.split(r"[、,，;；|/]", raw) if p.strip()]
        return {"answer": keywords, "text": raw}
    keys = {c for c in raw.upper() if "A" <= c <= "Z"}
    valid = {o["key"] for o in options}
    picked = sorted(keys & valid)
    if qtype == "single":
        picked = picked[:1]
    return {"answer": picked, "text": "".join(picked)}


def _parse_rows(rows: List[Dict[str, Any]], exam_id: str, force_kp: str = "") -> Dict[str, Any]:
    inserted, skipped, updated, errors = 0, 0, 0, []
    prefix = _exam_prefix(exam_id)
    seq_row = db.query_one(
        "SELECT COUNT(*) c FROM questions WHERE exam_id=? AND id LIKE ?", (exam_id, f"{prefix}-%"))
    seq = int(seq_row["c"]) if seq_row else 0
    for idx, row in enumerate(rows, start=2):
        columns = list(row.keys())
        stem_col, type_col = _pick(columns, "stem"), _pick(columns, "type")
        ans_col = _pick(columns, "answer")
        if not (stem_col and type_col and ans_col):
            skipped += 1
            errors.append(f"第 {idx} 行：缺少题干/题型/答案列")
            continue
        stem = str(row.get(stem_col) or "").strip()
        qtype = TYPE_ALIAS.get(re.sub(r"\s+", "", str(row.get(type_col) or "")))
        raw_answer = str(row.get(ans_col) or "").strip()
        if not stem or not qtype or not raw_answer:
            skipped += 1
            errors.append(f"第 {idx} 行：题干/题型/答案为空")
            continue

        options = _split_options(row, columns)
        if qtype == "judge":
            options = [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}]
        elif qtype in ("single", "multiple") and len(options) < 2:
            # 选项缺失时，尝试从题干里拆出来
            parts = [p.strip() for p in re.split(r"[|｜]", stem) if p.strip()]
            if len(parts) >= 3:
                stem = parts[0]
                options = [{"key": chr(65 + i), "text": t} for i, t in enumerate(parts[1:6])]
            else:
                skipped += 1
                errors.append(f"第 {idx} 行：选项不足两项")
                continue
        stem = clean_stem(stem, options)

        built = _build_answer(qtype, raw_answer, options)
        if not built["answer"] and qtype != "short":
            skipped += 1
            errors.append(f"第 {idx} 行：答案与题目不匹配")
            continue

        expl_col = _pick(columns, "explanation")
        kp_col = _pick(columns, "kp")
        tags_col = _pick(columns, "tags")
        score_col = _pick(columns, "score")
        difficulty = str(row.get(_pick(columns, "difficulty") or "") or "easy").strip()
        if difficulty not in ("easy", "medium", "hard"):
            difficulty = {"简单": "easy", "中等": "medium", "较难": "hard", "困难": "hard"}.get(difficulty, "easy")
        tags = [t.strip() for t in re.split(r"[,，;；、|]", str(row.get(tags_col) or "")) if t.strip()] if tags_col else []

        seq += 1
        qid = f"{prefix}-{seq:04d}"
        exists = db.query_one("SELECT id FROM questions WHERE id=?", (qid,))
        db.execute(
            "INSERT OR REPLACE INTO questions(id,exam_id,type,stem,options,answer,answer_text,original_answer,"
            "score,difficulty,kp_id,tags,explanation,origin,source_file,source_sheet,source_row,source_locator,"
            "source_quote,verify_status,verify_note,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (qid, exam_id, qtype, stem, json.dumps(options, ensure_ascii=False),
             json.dumps(built["answer"], ensure_ascii=False), built["text"], raw_answer,
             int(float(row.get(score_col) or 2)) if score_col else 2, difficulty,
             _resolve_kp(force_kp or (str(row.get(kp_col) or "") if kp_col else "") or guess_kp(stem), exam_id),
             json.dumps(tags, ensure_ascii=False),
             str(row.get(expl_col) or "").strip() if expl_col else "",
             "import", "批量导入", "", idx, f"导入第 {idx} 行", stem, "import",
             "由表格导入，未经原文校对", db.now()),
        )
        if exists:
            updated += 1
        else:
            inserted += 1
    db.execute("INSERT INTO imports(exam_id,filename,total,inserted,updated,skipped,created_at)"
               " VALUES(?,?,?,?,?,?,?)",
               (exam_id, "batch", len(rows), inserted, updated, skipped, db.now()))
    return {"exam": exam_id, "total": len(rows), "inserted": inserted, "updated": updated,
            "skipped": skipped, "errors": errors[:10]}


@router.post("/import")
async def import_file(
    request: Request,
    filename: str = Query("", description="原始文件名，用于判断 xlsx/csv"),
    exam: Optional[str] = Query(None, description="导入到哪场考试，缺省当前激活考试"),
    kp: str = Query("", description="可选：统一归入某个知识点"),
) -> Dict[str, Any]:
    """直接读取请求体（避免 multipart 依赖）：前端以 blob 上传并在 query 带文件名。"""
    raw = await request.body()
    name = (filename or request.headers.get("x-filename", "")).lower()
    if not raw:
        raise HTTPException(400, "未接收到文件内容")
    try:
        import pandas as pd
        if name.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(raw))
        else:
            df = pd.read_excel(io.BytesIO(raw), sheet_name=0, header=0)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"文件解析失败：{exc}") from exc
    df = df.fillna("")
    return _parse_rows(df.to_dict(orient="records"), db.resolve_exam(exam), kp)


@router.get("/imports")
def imports() -> Dict[str, Any]:
    rows = db.query(
        "SELECT i.*, e.name AS exam_name FROM imports i LEFT JOIN exams e ON e.id=i.exam_id"
        " ORDER BY i.id DESC LIMIT 20")
    return {"items": [dict(r) for r in rows]}


@router.post("/questions", status_code=201)
def create_question(payload: QuestionCreate) -> Dict[str, Any]:
    if payload.type not in grading.ALL_TYPES:
        raise HTTPException(400, "题型需为 single/multiple/judge/blank/short")
    exam_id = db.resolve_exam(payload.exam_id)
    prefix = _exam_prefix(exam_id)
    seq = int(db.query_one(
        "SELECT COUNT(*) c FROM questions WHERE exam_id=? AND id LIKE ?",
        (exam_id, f"{prefix}-%"))["c"]) + 1
    qid = f"{prefix}-{seq:04d}"
    if payload.type == "judge":
        options = [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}]
        answer = grading.normalize_answer("judge", payload.answer) or ["T"]
        answer_text = "正确" if answer == ["T"] else "错误"
    elif payload.type in ("blank", "short"):
        options = []
        answer = [str(x).strip() for x in payload.answer if str(x).strip()]
        if not answer:
            raise HTTPException(400, "答案无效")
        answer_text = "；".join(answer) if payload.type == "blank" else " / ".join(answer)
    else:
        options = payload.options
        answer = grading.normalize_answer(payload.type, payload.answer)
        if not answer:
            raise HTTPException(400, "答案无效")
        answer_text = "".join(answer)
    db.execute(
        "INSERT OR REPLACE INTO questions(id,exam_id,type,stem,options,answer,answer_text,original_answer,"
        "score,difficulty,kp_id,tags,explanation,origin,source_file,source_sheet,source_row,source_locator,"
        "source_quote,verify_status,verify_note,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (qid, exam_id, payload.type, payload.stem, json.dumps(options, ensure_ascii=False),
         json.dumps(answer, ensure_ascii=False), answer_text, "", payload.score, payload.difficulty,
         _resolve_kp(payload.kp, exam_id), json.dumps(payload.tags, ensure_ascii=False),
         payload.explanation, "custom", "手动录入", "", 0, payload.source_note, payload.stem,
         "custom", "手动录入，建议补充原文依据", db.now()),
    )
    return {"id": qid, "exam": exam_id}


@router.put("/questions/{question_id}")
def edit_question(question_id: str, payload: QuestionUpdate) -> Dict[str, Any]:
    """人工修订题目。保存后置 locked，题库同步不会再覆盖这条内容。"""
    row = db.query_one("SELECT * FROM questions WHERE id=?", (question_id,))
    if not row:
        raise HTTPException(404, "题目不存在")
    qtype = payload.type if payload.type in grading.ALL_TYPES else "single"
    stem = (payload.stem or "").strip()
    if not stem:
        raise HTTPException(400, "题干不能为空")

    if qtype == "judge":
        options = [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}]
        answer = grading.normalize_answer("judge", payload.answer) or ["T"]
        answer_text = "正确" if answer == ["T"] else "错误"
    elif qtype in ("blank", "short"):
        options = []
        answer = [str(x).strip() for x in payload.answer if str(x).strip()]
        if not answer:
            raise HTTPException(400, "答案不能为空")
        answer_text = "；".join(f"{i + 1}. {a}" for i, a in enumerate(answer)) if qtype == "blank" else " / ".join(answer)
    else:
        options = [{"key": str(o.get("key", "")).upper()[:1], "text": str(o.get("text", "")).strip()}
                   for o in payload.options if str(o.get("text", "")).strip()]
        if len(options) < 2:
            raise HTTPException(400, "选择题至少需要两个选项")
        answer = grading.normalize_answer(qtype, payload.answer)
        answer = [a for a in answer if a in {o["key"] for o in options}]
        if not answer:
            raise HTTPException(400, "答案必须落在选项范围内")
        answer_text = "".join(answer)

    db.edit_question(question_id, {
        "type": qtype, "stem": stem, "options": options, "answer": answer, "answer_text": answer_text,
        "explanation": (payload.explanation or "").strip(), "kp_id": _resolve_kp(payload.kp, row["exam_id"]),
        "difficulty": payload.difficulty if payload.difficulty in ("easy", "medium", "hard") else "easy",
        "score": max(1, min(10, int(payload.score or 2))),
        "tags": [t.strip() for t in payload.tags if str(t).strip()],
    })
    # 题目改动后旧作答的判分可能失真，直接清掉该题的作答记录，让统计回到“未练”
    db.execute("DELETE FROM attempts WHERE question_id=?", (question_id,))
    return {"ok": True, "id": question_id}


@router.delete("/questions/{question_id}")
def delete_question(question_id: str) -> Dict[str, Any]:
    row = db.query_one("SELECT origin FROM questions WHERE id=?", (question_id,))
    if not row:
        raise HTTPException(404, "题目不存在")
    db.execute("DELETE FROM questions WHERE id=?", (question_id,))
    db.execute("DELETE FROM attempts WHERE question_id=?", (question_id,))
    db.execute("DELETE FROM bookmarks WHERE question_id=?", (question_id,))
    db.execute("DELETE FROM notes WHERE question_id=?", (question_id,))
    db.execute("DELETE FROM question_feedback WHERE question_id=?", (question_id,))
    # 来源题库的题要留墓碑，否则下次启动会被种子数据复活
    if row["origin"] in ("docs", "sample"):
        db.tombstone_question(question_id)
    return {"deleted": True}


@router.post("/extract")
async def extract_text(request: Request, filename: str = Query("")) -> Dict[str, Any]:
    """从资料文件里抽纯文本：txt / md / csv / docx / pdf。

    资料不一定是试题，抽出来的文本可交给「材料生成题目」让模型先理解再出题。
    """
    raw = await request.body()
    if not raw:
        raise HTTPException(400, "未接收到文件内容")
    name = (filename or "").lower()
    try:
        if name.endswith((".txt", ".md", ".markdown", ".csv")):
            for enc in ("utf-8", "utf-8-sig", "gb18030"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                raise HTTPException(400, "文本编码无法识别，请另存为 UTF-8")
        elif name.endswith(".docx"):
            import docx  # python-docx
            doc = docx.Document(io.BytesIO(raw))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            text = "\n".join(parts)
        elif name.endswith(".pdf"):
            import pypdf
            reader = pypdf.PdfReader(io.BytesIO(raw))
            pages = [(page.extract_text() or "") for page in reader.pages[:80]]
            text = "\n".join(pages)
        elif name.endswith((".xlsx", ".xls")):
            import pandas as pd
            df = pd.read_excel(io.BytesIO(raw), sheet_name=None, header=None).fillna("")
            parts = []
            for sheet, frame in df.items():
                parts.append(f"【工作表 {sheet}】")
                parts.extend(" | ".join(str(c) for c in row if str(c).strip()) for row in frame.values)
            text = "\n".join(parts)
        else:
            raise HTTPException(400, "暂不支持该格式，请用 txt / md / csv / docx / pdf / xlsx")
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"解析失败：{exc}") from exc

    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise HTTPException(400, "没有抽取到文本，可能是扫描版 PDF，请改用图片传图出题")
    return {"filename": filename, "chars": len(text), "text": text[:20000]}
