"""接口请求/响应模型（Pydantic v2）。"""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class SessionCreate(BaseModel):
    exam_id: Optional[str] = Field(None, description="考试 id，缺省用当前激活考试")
    kp: List[str] = Field(default_factory=list, description="知识点 id 列表，空表示全部")
    types: List[str] = Field(default_factory=list, description="single/multiple/judge/blank/short")
    difficulty: List[str] = Field(default_factory=list, description="easy/medium/hard")
    mode: str = Field("sequence", description="sequence|random|wrong|unanswered|bookmark|weak|exam")
    limit: int = Field(20, ge=1, le=500)
    duration_min: int = Field(0, ge=0, le=600, description="模拟考试时长（分钟），0 表示不限时")
    only_unanswered: bool = Field(False, description="只抽没做过的题（模拟考试常用）")
    title: Optional[str] = None


class AnswerSubmit(BaseModel):
    question_id: str
    session_id: Optional[str] = None
    user_answer: List[str] = Field(default_factory=list)
    duration_ms: int = 0
    # 模拟考试时只记录、不立即返回答案
    defer: bool = False


class BatchAnswer(BaseModel):
    question_id: str
    user_answer: List[str] = Field(default_factory=list)
    duration_ms: int = 0


class BatchSubmit(BaseModel):
    session_id: Optional[str] = None
    items: List[BatchAnswer] = Field(default_factory=list)


class SessionFinish(BaseModel):
    duration_ms: int = Field(0, ge=0, description="本次练习实际用时")


class ExamPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)
    description: str = ""
    exam_at: str = Field("", description="考试日期 YYYY-MM-DD，用于时间轴排序")


class ExamUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=40)
    description: Optional[str] = None
    exam_at: Optional[str] = None


class GeneratePayload(BaseModel):
    """材料自动生成题库：给一段原文或几张材料照片，让模型按指定题型出题。"""
    material: str = Field("", description="材料原文，可空（此时用题目/知识点做扩写）")
    images: List[str] = Field(default_factory=list, description="材料照片 dataURL，最多 4 张")
    kp: str = Field("", description="归入的知识点名称，空则按关键词自动归类")
    count: int = Field(5, ge=1, le=30)
    types: List[str] = Field(default_factory=lambda: ["single", "judge"])


class NotePayload(BaseModel):
    content: str = ""


class AIConfigPayload(BaseModel):
    provider: Optional[str] = None
    local_base_url: Optional[str] = None
    local_model: Optional[str] = None
    local_think: Optional[str] = None
    api_base_url: Optional[str] = None
    api_model: Optional[str] = None
    api_key: Optional[str] = None
    temperature: Optional[str] = None
    max_tokens: Optional[str] = None
    timeout: Optional[str] = None
    system_prompt: Optional[str] = None


class AIOverride(BaseModel):
    """单次请求的模型覆盖项，不写回全局设置。"""
    profile_id: Optional[str] = Field(None, description="model_profiles.id，指定则用该条模型配置")
    provider: Optional[str] = Field(None, description="local|api|off")
    model: Optional[str] = None
    think: Optional[bool] = None
    temperature: Optional[float] = Field(None, ge=0, le=2)


class ExplainRequest(AIOverride):
    question_id: str
    mode: str = Field("explain", description="explain|wrong|hint|extend")
    user_answer: List[str] = Field(default_factory=list)
    images: List[str] = Field(default_factory=list, description="dataURL 列表，最多 4 张")


class ChatMessage(BaseModel):
    role: str
    content: str
    images: List[str] = Field(default_factory=list)


class ChatRequest(AIOverride):
    messages: List[ChatMessage] = Field(default_factory=list)
    question_id: Optional[str] = None
    scope: Optional[str] = Field(None, description="可选：限定知识点上下文")
    images: List[str] = Field(default_factory=list, description="附在最后一条用户消息上的图片")


class RecommendRequest(AIOverride):
    limit: int = 10


class QuestionCreate(BaseModel):
    exam_id: Optional[str] = None
    type: str
    stem: str
    options: List[Dict[str, str]] = Field(default_factory=list)
    answer: List[str]
    kp: str = ""
    explanation: str = ""
    score: int = 2
    difficulty: str = "easy"
    tags: List[str] = Field(default_factory=list)
    source_note: str = "手动录入"


class QuestionUpdate(BaseModel):
    """人工修订题目：题干、选项、答案、解析、知识点都可改，保存后锁定不再被题库覆盖。"""
    type: str = "single"
    stem: str
    options: List[Dict[str, str]] = Field(default_factory=list)
    answer: List[str] = Field(default_factory=list)
    explanation: str = ""
    kp: str = ""
    difficulty: str = "easy"
    score: int = 2
    tags: List[str] = Field(default_factory=list)


class ModelProfilePayload(BaseModel):
    name: str = ""
    provider: str = Field("api", description="local|api")
    base_url: str = ""
    model: str = ""
    api_key: Optional[str] = Field(None, description="留空或传掩码表示沿用已保存的密钥")
    think: bool = False
    note: str = ""


class FeedbackCreate(BaseModel):
    question_id: str
    kind: str = Field("other", description="stem|option|answer|explain|other")
    content: str = ""
    user_answer: List[str] = Field(default_factory=list)


class FeedbackStatus(BaseModel):
    status: str = Field("resolved", description="open|resolved")


class AIResponse(BaseModel):
    content: str
    provider: str
    model: str
    latency_ms: int
    fallback: bool = False
    message: Optional[str] = None
    usage: Dict[str, Any] = Field(default_factory=dict)
