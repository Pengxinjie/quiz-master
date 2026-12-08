"""AI 接口：模型配置（本地 / OpenAI 兼容 API 双通道）、解析生成、错题讲解、推荐、仿写题目。

所有生成接口均为 SSE 流式；模型不可用时自动降级为题库内置解析，保证前端不空转。
"""
import dataclasses
import json
import time
import uuid
from datetime import datetime
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from .. import db
from ..schemas import (
    AIConfigPayload, AIOverride, ChatRequest, ExplainRequest, ModelProfilePayload, RecommendRequest,
)
from ..services import analytics, llm, prompts

router = APIRouter(prefix="/api/ai", tags=["ai"])

MASK = "••••••••"
EDITABLE_KEYS = [
    "provider", "active_profile_id", "local_base_url", "local_model", "local_think",
    "api_base_url", "api_model", "api_key", "temperature", "max_tokens", "timeout", "system_prompt",
]


def _masked_settings() -> Dict[str, Any]:
    s = db.get_settings()
    key = s.get("api_key") or ""
    out = {k: s.get(k, "") for k in EDITABLE_KEYS}
    out["api_key"] = MASK if key else ""
    out["has_api_key"] = bool(key)
    return out


@router.get("/config")
def get_config() -> Dict[str, Any]:
    return _masked_settings()


@router.put("/config")
def save_config(payload: AIConfigPayload) -> Dict[str, Any]:
    data = {k: v for k, v in payload.model_dump(exclude_none=True).items() if k in EDITABLE_KEYS}
    if data.get("api_key") == MASK:
        data.pop("api_key")
    if "provider" in data and data["provider"] not in ("local", "api", "off"):
        raise HTTPException(400, "provider 只能是 local / api / off")
    db.save_settings(data)
    return _masked_settings()


@router.post("/test")
async def test_config(payload: Optional[AIConfigPayload] = None) -> Dict[str, Any]:
    overrides = {}
    if payload:
        overrides = {k: v for k, v in payload.model_dump(exclude_none=True).items()
                     if k in EDITABLE_KEYS and v not in ("", MASK)}
    cfg = llm.load_config(overrides)
    return await llm.probe(cfg)


def _sse(payload: Dict[str, Any]) -> str:
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _meta(cfg: llm.LLMConfig, started_at: str, latency_ms: int, fallback: bool,
          error: str = "") -> Dict[str, Any]:
    """每条回答都要能被追溯：哪个通道、哪个模型、何时开始、耗时多久。"""
    return {
        "type": "done",
        "provider": cfg.provider,
        "model": cfg.model,
        "think": cfg.think,
        "started_at": started_at,
        "finished_at": _stamp(),
        "latency_ms": latency_ms,
        "fallback": fallback,
        "error": error,
    }


async def _stream(kind: str, cfg: llm.LLMConfig, messages: List[Dict[str, str]],
                  fallback: str = "", question_id: Optional[str] = None) -> AsyncIterator[str]:
    prompt = messages[-1]["content"] if messages else ""
    started = time.time()
    started_at = _stamp()
    yield _sse({"type": "start", "kind": kind, "provider": cfg.provider, "model": cfg.model,
                "think": cfg.think, "started_at": started_at,
                "think_supported": llm.supports_think(cfg.model)})
    if not cfg.enabled:
        yield _sse({"type": "fallback", "text": fallback or "AI 功能已关闭，可在「模型与密钥」页重新启用。"})
        yield _sse(_meta(cfg, started_at, 0, True))
        return
    buffer: List[str] = []
    used = cfg
    generated = False
    try:
        async for chunk in llm.astream(cfg, messages):
            if chunk["type"] == "reasoning":
                yield _sse({"type": "reasoning", "text": chunk["text"]})
            else:
                generated = True
                buffer.append(chunk["text"])
                yield _sse({"type": "content", "text": chunk["text"]})
        text = "".join(buffer)
        # 思考模式可能把预算全部耗在推理上：自动改用快速模式补一次正文（流式，边出边给）
        if not text.strip() and cfg.think:
            yield _sse({"type": "notice", "text": "推理已完成但正文为空，已自动切换快速模式补答…"})
            used = dataclasses.replace(cfg, think=False, max_tokens=max(600, cfg.max_tokens))
            try:
                async for chunk in llm.astream(used, messages):
                    if chunk["type"] == "content":
                        text += chunk["text"]
                        generated = True
                        yield _sse({"type": "content", "text": chunk["text"]})
            except llm.LLMError:
                pass
        latency = int((time.time() - started) * 1000)
        llm.log_ai(kind, used, prompt, text, latency, question_id)
        fallback_used = not text.strip()
        if fallback_used:
            tip = ("思考模式把输出预算全用在推理上，正文为空。可关掉“深度思考”后重试，或在设置里调大最大输出长度。"
                   if cfg.think else "模型这次没有返回内容，请重试；连续失败可到「模型与密钥」测试连接。")
            yield _sse({"type": "fallback", "text": fallback or tip, "hint": tip})
        yield _sse(_meta(used, started_at, latency, fallback_used))
    except llm.LLMError as exc:
        latency = int((time.time() - started) * 1000)
        llm.log_ai(kind, used, prompt, "", latency, question_id, ok=False, error=exc.message)
        yield _sse({"type": "error", "message": exc.message, "detail": exc.detail})
        fallback_used = bool(fallback) and not generated
        if fallback_used:
            yield _sse({"type": "fallback", "text": fallback})
        yield _sse(_meta(used, started_at, latency, fallback_used, error=exc.message))


def _cfg(payload: Optional[AIOverride]) -> llm.LLMConfig:
    """按请求里的可选覆盖项（模型 / 通道 / 思考开关 / 温度）构造配置。"""
    return llm.load_config(llm.request_overrides(payload))


MAX_IMAGES = 4
MAX_IMAGE_CHARS = 5_000_000     # 约 3.7MB 原图，前端已先压缩到 1280px


def _clean_images(images: List[str]) -> List[str]:
    """只接受 base64 dataURL，限制张数与单张体积，避免超大请求拖垮本地模型。"""
    out = []
    for item in images or []:
        text = str(item or "").strip()
        if not text.startswith("data:image/"):
            continue
        if len(text) > MAX_IMAGE_CHARS:
            raise HTTPException(400, "图片过大，请压缩到 3MB 以内再发送")
        out.append(text)
        if len(out) >= MAX_IMAGES:
            break
    return out


def _attach_images(messages: List[Dict[str, Any]], images: List[str]) -> List[Dict[str, Any]]:
    """把图片挂到「最后一条用户消息」上（Ollama 与 OpenAI 风格由 llm 层分别转换）。"""
    if not images or not messages:
        return messages
    for msg in reversed(messages):
        if msg.get("role") == "user":
            msg["images"] = list(images)
            return messages
    messages.append({"role": "user", "content": "请看图回答。", "images": list(images)})
    return messages


@router.get("/capabilities")
async def capabilities() -> Dict[str, Any]:
    """当前模型的能力（是否支持图片输入等），前端据此决定是否显示传图入口。"""
    cfg = _cfg(None)
    info = await llm.model_capabilities(cfg)
    return {"provider": cfg.provider, "model": cfg.model, **info}


@router.get("/models")
async def models() -> Dict[str, Any]:
    """可选模型清单。

    - API 通道：只列出「已配置」的模型（模型配置页里保存的条目），
      不再把服务商 /models 里的一堆模型全列出来——一个 Key 对应一条配置。
    - 本地部署：已配置条目 + 服务上实际存在的其他模型（通常无需 Key，可直接选）。
    """
    s = db.get_settings()
    active_id = s.get("active_profile_id") or ""
    rows = db.list_profiles()
    active = db.get_profile(active_id)
    if active is None and rows:
        active = rows[0]
    current = {
        "provider": (active["provider"] if active else (s.get("provider") or "local")).lower(),
        "model": active["model"] if active else (s.get("api_model") or ""),
        "think": bool(active["think"]) if active else False,
        "profile_id": active["id"] if active else "",
        "label": (active["name"] or active["model"]) if active else "",
    }

    groups: Dict[str, Dict[str, Any]] = {}

    def group(provider: str, label: str) -> Dict[str, Any]:
        if provider not in groups:
            groups[provider] = {"provider": provider, "label": label,
                                "ok": False, "message": "", "models": []}
        return groups[provider]

    for row in rows:
        provider = (row["provider"] or "local").lower()
        g = group(provider, "本地部署" if provider == "local" else "API 通道")
        g["models"].append({
            "profile_id": row["id"],
            "provider": provider,
            "model": row["model"],
            "label": row["name"] or row["model"],
            "think": llm.supports_think(row["model"]),
            "saved": True,
            "is_default": row["id"] == active_id,
        })

    # 本地通道：补充「本机已安装但还没建配置」的模型
    local_cfg = llm.load_config({"provider": "local"})
    if local_cfg.base_url:
        info = await llm.probe(local_cfg)
        g = group("local", "本地部署")
        g["ok"] = bool(info.get("ok"))
        g["message"] = info.get("message", "")
        saved = {m["model"].split(":")[0] for m in g["models"]}
        seen = set()
        base = {n.split(":")[0] for n in (info.get("models") or []) if ":" not in n}
        for name in info.get("models") or []:
            short = name.split(":")[0]
            if short in saved or short in seen:
                continue
            if ":" in name and short in base:
                continue
            seen.add(short)
            g["models"].append({"profile_id": "", "provider": "local", "model": name,
                                "label": name, "think": llm.supports_think(name),
                                "saved": False, "is_default": False})
    else:
        group("local", "本地部署")["message"] = "未配置服务地址"

    # API 通道：只探一次连通性，不展开服务商模型列表
    api_cfg = llm.load_config({"provider": "api"})
    g = group("api", "API 通道")
    if not api_cfg.base_url or not api_cfg.api_key:
        g["ok"] = False
        g["message"] = "未配置接口地址或 API Key"
    else:
        info = await llm.probe(api_cfg)
        g["ok"] = bool(info.get("ok"))
        g["message"] = "连接正常" if info.get("ok") else info.get("message", "")

    ordered = [groups[k] for k in ("api", "local") if k in groups]
    return {"current": current, "groups": ordered}


# ---------------------------------------------------------------- 模型配置管理
def _profile_payload(payload: ModelProfilePayload, existing: Any = None) -> Dict[str, Any]:
    provider = (payload.provider or "api").lower()
    if provider not in ("local", "api"):
        raise HTTPException(400, "provider 只能是 local 或 api")
    key = payload.api_key
    if key is None or key.strip() in ("", MASK):
        key = (existing["api_key"] if existing is not None else "") or ""
    return {
        "id": (existing["id"] if existing is not None else f"mp-{uuid.uuid4().hex[:10]}"),
        "name": (payload.name or "").strip() or payload.model.strip(),
        "provider": provider,
        "base_url": (payload.base_url or "").strip(),
        "model": (payload.model or "").strip(),
        "api_key": key.strip(),
        "think": 1 if payload.think else 0,
        "note": (payload.note or "").strip(),
        "sort": int(existing["sort"]) if existing is not None else 99,
    }


@router.get("/profiles")
def list_model_profiles() -> Dict[str, Any]:
    s = db.get_settings()
    active_id = s.get("active_profile_id") or ""
    items = [llm.profile_summary(r, active_id) for r in db.list_profiles()]
    return {"items": items, "active_id": active_id, "provider": s.get("provider")}


@router.post("/profiles")
def create_model_profile(payload: ModelProfilePayload) -> Dict[str, Any]:
    if not (payload.model or "").strip():
        raise HTTPException(400, "请填写模型名称")
    data = _profile_payload(payload)
    db.upsert_profile(data)
    s = db.get_settings()
    if not s.get("active_profile_id"):
        db.save_settings({"active_profile_id": data["id"]})
    return {"item": llm.profile_summary(db.get_profile(data["id"]), s.get("active_profile_id") or "")}


@router.put("/profiles/{profile_id}")
def update_model_profile(profile_id: str, payload: ModelProfilePayload) -> Dict[str, Any]:
    existing = db.get_profile(profile_id)
    if existing is None:
        raise HTTPException(404, "模型配置不存在")
    data = _profile_payload(payload, existing)
    db.upsert_profile(data)
    s = db.get_settings()
    return {"item": llm.profile_summary(db.get_profile(profile_id), s.get("active_profile_id") or "")}


@router.delete("/profiles/{profile_id}")
def remove_model_profile(profile_id: str) -> Dict[str, Any]:
    existing = db.get_profile(profile_id)
    if existing is None:
        raise HTTPException(404, "模型配置不存在")
    db.delete_profile(profile_id)
    s = db.get_settings()
    if (s.get("active_profile_id") or "") == profile_id:
        rows = db.list_profiles()
        db.save_settings({"active_profile_id": rows[0]["id"] if rows else ""})
    return {"ok": True}


@router.post("/profiles/{profile_id}/activate")
def activate_model_profile(profile_id: str) -> Dict[str, Any]:
    row = db.get_profile(profile_id)
    if row is None:
        raise HTTPException(404, "模型配置不存在")
    db.save_settings({"active_profile_id": profile_id, "provider": row["provider"]})
    return {"ok": True, "active_id": profile_id, "provider": row["provider"]}


@router.post("/profiles/{profile_id}/test")
async def test_model_profile(profile_id: str) -> Dict[str, Any]:
    row = db.get_profile(profile_id)
    if row is None:
        raise HTTPException(404, "模型配置不存在")
    cfg = llm.load_config({"profile_id": profile_id})
    return await llm.probe(cfg)


def _question(question_id: str) -> Any:
    row = db.query_one("SELECT * FROM questions WHERE id=?", (question_id,))
    if not row:
        raise HTTPException(404, "题目不存在")
    return row


def _kp_name(kp_id: str) -> str:
    row = db.query_one("SELECT name FROM knowledge_points WHERE id=?", (kp_id,))
    return row["name"] if row else kp_id


@router.post("/explain")
async def explain(payload: ExplainRequest) -> StreamingResponse:
    row = _question(payload.question_id)
    question = {
        "type": row["type"], "stem": row["stem"], "options": json.loads(row["options"]),
        "answer": json.loads(row["answer"]), "answer_text": row["answer_text"],
        "explanation": row["explanation"], "kp": row["kp_id"],
        "source": {"file": row["source_file"], "locator": row["source_locator"], "quote": row["source_quote"]},
    }
    kp_name = _kp_name(row["kp_id"])
    messages = prompts.explain_messages(question, kp_name, payload.mode, payload.user_answer)
    messages = _attach_images(messages, _clean_images(payload.images))
    fallback = row["explanation"]
    if row["source_quote"]:
        fallback += f"\n\n原文依据（{row['source_file']} {row['source_locator']}）：{row['source_quote']}"
    cfg = _cfg(payload)
    return StreamingResponse(_stream(f"explain:{payload.mode}", cfg, messages, fallback, row["id"]),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/chat")
async def chat(payload: ChatRequest) -> StreamingResponse:
    question = None
    kp_name = ""
    if payload.question_id:
        row = _question(payload.question_id)
        question = {
            "type": row["type"], "stem": row["stem"], "options": json.loads(row["options"]),
            "answer": json.loads(row["answer"]), "answer_text": row["answer_text"],
            "explanation": row["explanation"], "kp": row["kp_id"],
            "source": {"file": row["source_file"], "locator": row["source_locator"]},
        }
        kp_name = _kp_name(row["kp_id"])
    kps = analytics.kp_stats()
    hint = "题库共 %d 题，覆盖 %d 个知识点：%s" % (
        sum(k["total"] for k in kps), len(kps), "、".join(k["name"] for k in kps))
    history = []
    for m in payload.messages:
        item = {"role": m.role, "content": m.content}
        imgs = _clean_images(m.images)
        if imgs:
            item["images"] = imgs
        history.append(item)
    messages = prompts.chat_messages(history, question, kp_name, hint)
    # 兼容「图片随请求单独传」的调用方式：挂到最后一条用户消息
    messages = _attach_images(messages, _clean_images(payload.images))
    cfg = _cfg(payload)
    return StreamingResponse(_stream("chat", cfg, messages, "", payload.question_id),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/recommend")
async def recommend(payload: RecommendRequest) -> StreamingResponse:
    stats = analytics.overview()
    weak = analytics.weak_kps(4)
    messages = prompts.recommend_messages(weak, stats, payload.limit)
    if weak:
        lines = ["当前最需要补强的知识点："]
        for i, w in enumerate(weak[:3], 1):
            lines.append(f"{i}. {w['name']}：已答 {w['answered']}/{w['total']} 题，正确率 {w['accuracy']}%，"
                         f"另有 {w['unmastered']} 题待掌握")
        lines.append(f"建议：优先做 {weak[0]['name']} 的错题重练（约 {payload.limit} 题），"
                     "再用随机模式巩固一遍，重点看错题的原文依据。")
        fallback = "\n".join(lines)
    else:
        fallback = "还没有作答记录，建议先从「薄弱攻克」模式开始，系统会按知识点分布自动组卷。"
    cfg = _cfg(payload)
    return StreamingResponse(_stream("recommend", cfg, messages, fallback),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/generate")
async def generate(kp: str, count: int = 3, type: Optional[str] = None,
                   payload: Optional[AIOverride] = None) -> StreamingResponse:
    kp_row = db.query_one("SELECT * FROM knowledge_points WHERE id=?", (kp,))
    if not kp_row:
        raise HTTPException(404, "知识点不存在")
    sample_rows = db.query(
        "SELECT * FROM questions WHERE kp_id=? ORDER BY origin DESC, id LIMIT 3", (kp,))
    samples = [
        {"type": r["type"], "stem": r["stem"], "options": json.loads(r["options"]),
         "answer_text": r["answer_text"]}
        for r in sample_rows
    ]
    messages = prompts.generate_messages(kp_row["name"], kp_row["description"], samples, max(1, min(count, 5)), type or "")
    fallback = "AI 仿写需要可用的模型服务，请先在「设置」中启用本地模型或 API 模型。"
    cfg = _cfg(payload)
    return StreamingResponse(_stream("generate", cfg, messages, fallback),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
