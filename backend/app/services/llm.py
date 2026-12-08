"""大模型接入层：本地部署与 API 双通道，运行期可切换。

- local: 本地服务。地址以 /v1 结尾时走标准 /chat/completions（vLLM、LM Studio 等），
         否则按 Ollama 原生 /api/chat 调用（默认 qwen3.5-4b，支持关闭 thinking）
- api  : 远端服务，统一走 /chat/completions（DeepSeek、通义、Moonshot 等）
"""
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

import httpx

from .. import db


class LLMError(Exception):
    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.message = message
        self.detail = detail


@dataclass
class LLMConfig:
    provider: str = "local"
    base_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3.5-4b"
    api_key: str = ""
    temperature: float = 0.3
    max_tokens: int = 900
    timeout: float = 180.0
    think: bool = False
    system_prompt: str = ""

    @property
    def enabled(self) -> bool:
        return self.provider in ("local", "api")


def _f(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# 名称里带这些关键字的多为「会先推理再作答」的模型，前端据此决定思考开关是否可点
_THINK_HINTS = ("qwen3", "qwq", "r1", "reason", "think", "o1", "o3", "o4", "gpt-5")

# 这些模型的 thinking 实测会一路输出英文「Thinking Process」直到耗尽预算、正文永远为空，
# 开启只会让每次提问多花 40–60 秒，因此在本地通道直接不提供开关。
_THINK_BROKEN = ("qwen3.5-4b",)


def supports_think(model: str) -> bool:
    name = (model or "").lower()
    if any(b in name for b in _THINK_BROKEN):
        return False
    return any(h in name for h in _THINK_HINTS)


def request_overrides(payload: Any) -> Dict[str, Any]:
    """把接口层的可选覆盖项收敛成统一字段，供 load_config 使用。

    payload 需具备 profile_id / provider / model / think / temperature 属性（可为 None）。
    只覆盖本次请求，不落库。
    """
    if payload is None:
        return {}
    out: Dict[str, Any] = {}
    for key in ("profile_id", "provider", "model", "think", "temperature"):
        value = getattr(payload, key, None)
        if value is not None and value != "":
            out[key] = value
    return out


def _from_profile(row: Any, s: Dict[str, str]) -> LLMConfig:
    """按 model_profiles 的一条记录构造配置，生成参数仍取全局设置。"""
    provider = (row["provider"] or "local").lower()
    base = (row["base_url"] or "").rstrip("/")
    if provider == "local" and not base:
        base = s.get("local_base_url") or "http://127.0.0.1:11434"   # 本地默认走 Ollama 端口
    return LLMConfig(
        provider=provider,
        base_url=base,
        model=row["model"] or "qwen3.5-4b",
        api_key=row["api_key"] or "",
        temperature=_f(s.get("temperature"), 0.3),
        max_tokens=int(_f(s.get("max_tokens"), 900)),
        timeout=_f(s.get("timeout"), 180.0),
        think=bool(row["think"]),
        system_prompt=s.get("system_prompt") or "",
    )


def _from_settings(s: Dict[str, str], provider: str) -> LLMConfig:
    """兼容旧版：直接从 settings 的单通道配置构造。"""
    if provider == "local":
        base, model, key = s.get("local_base_url", ""), s.get("local_model", ""), ""
    else:
        base, model, key = s.get("api_base_url", ""), s.get("api_model", ""), s.get("api_key", "")
    return LLMConfig(
        provider=provider,
        base_url=(base or "").rstrip("/"),
        model=model or "qwen3.5-4b",
        api_key=key or "",
        temperature=_f(s.get("temperature"), 0.3),
        max_tokens=int(_f(s.get("max_tokens"), 900)),
        timeout=_f(s.get("timeout"), 180.0),
        think=str(s.get("local_think", "0")) == "1",
        system_prompt=s.get("system_prompt") or "",
    )


def load_config(overrides: Optional[Dict[str, Any]] = None) -> LLMConfig:
    """解析本次要用的模型。

    优先级：请求里指定的 profile_id → 请求里指定的 provider/model →
    全局默认模型（active_profile_id）→ 旧版 settings 单通道配置。
    """
    s = db.get_settings()
    ov = {k: v for k, v in (overrides or {}).items() if v is not None}
    pid = ov.pop("profile_id", "") or ""
    want = (ov.pop("provider", "") or "").lower()
    provider = want or (s.get("provider") or "local").lower()

    if provider == "off":
        return LLMConfig(provider="off")

    row = db.get_profile(pid)
    if row is None and not want:
        row = db.get_profile(s.get("active_profile_id") or "")
    if row is not None and (not want or (row["provider"] or "").lower() == want):
        cfg = _from_profile(row, s)
    else:
        cfg = _from_settings(s, provider)

    if ov.get("model"):
        cfg.model = str(ov["model"])
    if "think" in ov:
        cfg.think = bool(ov["think"])
    if "temperature" in ov:
        cfg.temperature = _f(ov["temperature"], cfg.temperature)
    # 兜底：模型不支持思考就一律关闭，避免历史配置或前端状态把速度拖垮
    if cfg.think and not supports_think(cfg.model):
        cfg.think = False
    return cfg


def profile_summary(row: Any, active_id: str = "") -> Dict[str, Any]:
    """给前端用的模型卡片信息（密钥脱敏）。"""
    key = row["api_key"] or ""
    return {
        "id": row["id"],
        "name": row["name"] or row["model"],
        "provider": row["provider"],
        "base_url": row["base_url"] or "",
        "model": row["model"] or "",
        "api_key": "••••••••" if key else "",
        "has_key": bool(key),
        "think": bool(row["think"]),
        "note": row["note"] or "",
        "think_supported": supports_think(row["model"]),
        "active": row["id"] == active_id,
    }


def _local_options(cfg: LLMConfig) -> Dict[str, Any]:
    """本地推理参数。目标是「首字快 + 总时长可控」：

    - num_ctx 固定 4096：题库提示词最长约 1.5k token，放大上下文只会拖慢并吃内存；
    - num_predict 限幅：正文最多 1.2k token，思考模式额外给 1.6k 推理预算（原来给到 6144，
      一次思考能跑 3 分钟）；
    - repeat_penalty / top_k 用 llama.cpp 默认值即可。
    """
    if cfg.think:
        # 推理预算单独限幅，避免模型「想太久」：4B 模型约 30 token/s，1280 已是 40s 上限
        budget = min(max(int(cfg.max_tokens), 768), think_budget())
    else:
        budget = min(max(int(cfg.max_tokens), 128), 1200)
    return {
        "temperature": cfg.temperature,
        "num_predict": budget,
        "num_ctx": local_num_ctx(),
        "top_p": 0.9,
    }


def local_num_ctx() -> int:
    raw = os.environ.get("QB_LOCAL_NUM_CTX", "4096")
    try:
        return max(1024, int(raw))
    except ValueError:
        return 4096


def think_budget() -> int:
    raw = os.environ.get("QB_LOCAL_THINK_TOKENS", "1024")
    try:
        return max(256, int(raw))
    except ValueError:
        return 1024


def local_keep_alive() -> str:
    return os.environ.get("QB_LOCAL_KEEP_ALIVE", "30m")


def _openai_style(cfg: LLMConfig) -> bool:
    """本地通道的服务形态：地址以 /v1 结尾时按标准补全接口调用，否则按 Ollama 原生接口。"""
    if cfg.provider != "local":
        return True
    return (cfg.base_url or "").rstrip("/").lower().endswith("/v1")


def _strip_data_url(url: str) -> str:
    """Ollama 只接受纯 base64，前端传的是 data:image/...;base64,xxx。"""
    text = str(url or "")
    return text.split(",", 1)[1] if text.startswith("data:") and "," in text else text


def _ollama_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for m in messages:
        item = {"role": m.get("role", "user"), "content": m.get("content", "")}
        images = m.get("images") or []
        if images:
            item["images"] = [_strip_data_url(u) for u in images]
        out.append(item)
    return out


def _openai_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """标准补全接口用 content 数组承载图片（data URL 直传）。"""
    out = []
    for m in messages:
        images = m.get("images") or []
        if not images:
            out.append({"role": m.get("role", "user"), "content": m.get("content", "")})
            continue
        parts: List[Dict[str, Any]] = [{"type": "text", "text": m.get("content", "")}]
        parts += [{"type": "image_url", "image_url": {"url": u}} for u in images]
        out.append({"role": m.get("role", "user"), "content": parts})
    return out


def _payload(cfg: LLMConfig, messages: List[Dict[str, Any]], stream: bool) -> Dict[str, Any]:
    if cfg.provider == "local" and not _openai_style(cfg):
        body = {
            "model": cfg.model,
            "messages": _ollama_messages(messages),
            "stream": stream,
            "think": cfg.think,
            # 常驻显存/内存，避免每次提问都重新加载 3.4G 模型（冷启动 5–15s）
            "keep_alive": local_keep_alive(),
            "options": _local_options(cfg),
        }
        return body
    return {
        "model": cfg.model,
        "messages": _openai_messages(messages),
        "stream": stream,
        "temperature": cfg.temperature,
        "max_tokens": cfg.max_tokens,
    }


async def warmup(cfg: LLMConfig) -> bool:
    """预热本地模型：用 1 token 的极小请求把权重加载进显存。

    不加这一步，Ollama 空闲 5 分钟后会卸载模型，下一次提问要多等 5–15 秒。
    """
    if not cfg.enabled or cfg.provider != "local" or not cfg.base_url:
        return False
    if _openai_style(cfg):
        return False   # 标准补全接口没有常驻参数，预热无意义
    body = {
        "model": cfg.model,
        "messages": [{"role": "user", "content": "hi"}],
        "stream": False,
        "keep_alive": local_keep_alive(),
        "options": {"num_predict": 1, "num_ctx": local_num_ctx()},
    }
    try:
        async with httpx.AsyncClient(timeout=180) as client:
            resp = await client.post(_url(cfg, "/api/chat"), json=body, headers=_headers(cfg))
            return resp.status_code < 400
    except Exception:  # noqa: BLE001 - 预热失败不影响正常使用
        return False


def _url(cfg: LLMConfig, path: str) -> str:
    return f"{cfg.base_url}{path}"


def _headers(cfg: LLMConfig) -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    return headers


async def astream(cfg: LLMConfig, messages: List[Dict[str, str]]) -> AsyncIterator[Dict[str, str]]:
    """流式补全，逐段 yield {"type": "reasoning"|"content", "text": str}。"""
    if not cfg.enabled:
        raise LLMError("AI 功能已关闭", "可在「模型与密钥」页启用本地部署或 API 通道")
    openai_style = _openai_style(cfg)
    path = "/chat/completions" if openai_style else "/api/chat"
    body = _payload(cfg, messages, True)
    try:
        async with httpx.AsyncClient(timeout=cfg.timeout) as client:
            async with client.stream("POST", _url(cfg, path), json=body, headers=_headers(cfg)) as resp:
                if resp.status_code >= 400:
                    raw = (await resp.aread()).decode("utf-8", "ignore")
                    raise LLMError(f"模型服务返回 {resp.status_code}", raw[:400])
                async for line in resp.aiter_lines():
                    line = (line or "").strip()
                    if not line:
                        continue
                    if not openai_style:
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        msg = chunk.get("message") or {}
                        if msg.get("thinking"):
                            yield {"type": "reasoning", "text": msg["thinking"]}
                        if msg.get("content"):
                            yield {"type": "content", "text": msg["content"]}
                        if chunk.get("done"):
                            break
                    else:
                        if line.startswith("data:"):
                            line = line[5:].strip()
                        if line in ("", "[DONE]"):
                            if line == "[DONE]":
                                break
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices") or []
                        if choices:
                            delta = choices[0].get("delta") or {}
                            if delta.get("reasoning_content"):
                                yield {"type": "reasoning", "text": delta["reasoning_content"]}
                            if delta.get("content"):
                                yield {"type": "content", "text": delta["content"]}
    except httpx.ConnectError as exc:
        raise LLMError("无法连接模型服务", f"{cfg.base_url} 未启动或地址错误：{exc}") from exc
    except httpx.TimeoutException as exc:
        raise LLMError("模型响应超时", f"超过 {cfg.timeout:.0f}s") from exc


async def complete(cfg: LLMConfig, messages: List[Dict[str, str]]) -> str:
    """非流式语义的补全：复用 astream 汇总正文，便于拿完整 JSON 做结构化处理。"""
    parts: List[str] = []
    async for chunk in astream(cfg, messages):
        if chunk["type"] == "content":
            parts.append(chunk["text"])
    return "".join(parts).strip()


async def probe(cfg: LLMConfig) -> Dict[str, Any]:
    """连通性探测：返回可用状态、可用模型列表、耗时。"""
    started = time.time()
    info: Dict[str, Any] = {"provider": cfg.provider, "base_url": cfg.base_url, "model": cfg.model,
                            "ok": False, "models": [], "message": "", "latency_ms": 0}
    info["think"] = cfg.think
    if not cfg.enabled:
        info["message"] = "AI 功能已关闭"
        return info
    try:
        async with httpx.AsyncClient(timeout=min(cfg.timeout, 20)) as client:
            if cfg.provider == "local" and not _openai_style(cfg):
                resp = await client.get(_url(cfg, "/api/tags"))
                if resp.status_code >= 400:
                    raise LLMError(f"服务返回 {resp.status_code}", resp.text[:200])
                models = [m.get("name", "") for m in (resp.json().get("models") or [])]
                info["models"] = models
                matched = any(m.split(":")[0] == cfg.model.split(":")[0] for m in models)
                info["ok"] = True
                info["message"] = "本地模型服务可用" if matched else f"服务可用，但未找到模型 {cfg.model}"
                info["model_ready"] = matched
            else:
                resp = await client.get(_url(cfg, "/models"), headers=_headers(cfg))
                if resp.status_code >= 400:
                    raise LLMError(f"服务返回 {resp.status_code}", resp.text[:200])
                models = [m.get("id", "") for m in (resp.json().get("data") or [])]
                info["models"] = models
                info["ok"] = True
                # 服务商的 /models 不一定是真实可调用清单，缺失不作为不可用判定
                info["model_ready"] = cfg.model in models if models else True
                info["message"] = "本地模型服务可用" if cfg.provider == "local" else "API 服务可用"
    except Exception as exc:  # noqa: BLE001 - 需要把失败原因返回给前端
        info["message"] = getattr(exc, "message", str(exc))
        info["detail"] = getattr(exc, "detail", "")
    info["latency_ms"] = int((time.time() - started) * 1000)
    return info


async def model_capabilities(cfg: LLMConfig) -> Dict[str, Any]:
    """当前模型的能力清单。本地 Ollama 用 /api/show 读 capabilities（含 vision）。"""
    info: Dict[str, Any] = {"vision": False, "capabilities": [], "source": "unknown", "message": ""}
    if not cfg.enabled:
        info["message"] = "AI 功能已关闭"
        return info
    if cfg.provider == "local" and not _openai_style(cfg):
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                resp = await client.post(_url(cfg, "/api/show"), json={"model": cfg.model}, headers=_headers(cfg))
                if resp.status_code < 400:
                    caps = (resp.json().get("capabilities") or [])
                    info["capabilities"] = caps
                    info["vision"] = "vision" in caps
                    info["source"] = "ollama"
                    info["message"] = "支持图片输入" if info["vision"] else "当前模型不支持图片，需换用视觉模型（如 qwen3-vl）"
                    return info
                info["message"] = f"读取模型能力失败：HTTP {resp.status_code}"
        except Exception as exc:  # noqa: BLE001 - 探测失败不影响对话
            info["message"] = f"读取模型能力失败：{exc}"
        return info
    # 标准补全接口无法统一探测，按支持处理；真不支持时模型会返回错误，前端会提示
    info["vision"] = True
    info["source"] = "assumed"
    info["message"] = "按接口能力假定支持图片"
    return info


def log_ai(kind: str, cfg: LLMConfig, prompt: str, response: str, latency_ms: int,
           question_id: Optional[str] = None, ok: bool = True, error: str = "") -> None:
    try:
        db.execute(
            "INSERT INTO ai_logs(kind,question_id,provider,model,prompt,response,latency_ms,ok,error,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (kind, question_id, cfg.provider, cfg.model, prompt[:4000], response[:8000],
             latency_ms, 1 if ok else 0, error[:400], db.now()),
        )
    except Exception:  # noqa: BLE001 - 日志失败不影响主流程
        pass
