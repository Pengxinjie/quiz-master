"""提示词模板：所有 AI 能力都围绕“题目 + 知识点 + 官方答案”构造，保证输出可核对。"""
from typing import Any, Dict, List

TYPE_LABEL = {"single": "单选题", "multiple": "多选题", "judge": "判断题"}

BASE_SYSTEM = (
    "你是中国移动新员工培训的辅导老师，负责讲解练习题的答案与知识点。要求：\n"
    "1. 以给定的“正确答案”为准，不得质疑或改写；若你认为答案可能有误，只在最后用一句话提示“建议核对”。\n"
    "2. 讲清“为什么对”和“为什么其他选项错”，语言简洁口语化，避免空话套话。\n"
    "3. 不确定的细节不要编造，直接说“该细节需以培训教材为准”。\n"
    "4. 使用中文，纯文本，不要输出 Markdown 表格；可用 1. 2. 3. 分点。\n"
    "5. 全文控制在 350 字以内，除非用户要求展开。\n"
    "6. 若开启深度思考，推理过程控制在 120 字以内，不要反复自我检查。"
)


def _option_lines(question: Dict[str, Any]) -> str:
    return "\n".join(f"{o['key']}. {o['text']}" for o in question.get("options") or [])


def _answer_text(question: Dict[str, Any]) -> str:
    return question.get("answer_text") or "".join(question.get("answer") or [])


def _keys_text(question: Dict[str, Any], keys: List[str]) -> str:
    """把 A/T 之类的键位翻成人话，避免模型把 T 当成“正确”而误判学员答对。"""
    if not keys:
        return "未作答"
    qtype = question.get("type")
    if qtype == "judge":
        return "正确" if "T" in keys else "错误"
    if qtype in ("single", "multiple"):
        mapping = {o["key"]: o["text"] for o in question.get("options") or []}
        return "；".join(f"{k}（{mapping[k]}）" if k in mapping else k for k in keys)
    return "；".join(str(k) for k in keys)


def question_context(question: Dict[str, Any], kp_name: str = "") -> str:
    src = question.get("source") or {}
    lines = [
        f"知识点：{kp_name or question.get('kp', '')}",
        f"题型：{TYPE_LABEL.get(question.get('type'), question.get('type'))}",
        f"题干：{question.get('stem', '')}",
    ]
    if question.get("type") != "judge":
        lines.append("选项：\n" + _option_lines(question))
    else:
        lines.append("说明：判断题的 T 表示“正确”，F 表示“错误”。")
    lines.append(f"正确答案：{_answer_text(question)}")
    if question.get("explanation"):
        lines.append(f"题库解析（已校对，可作为事实依据）：{question['explanation']}")
    if src.get("file"):
        lines.append(f"来源：{src.get('file')} 第 {src.get('row')} 行")
    return "\n".join(lines)


def explain_messages(question: Dict[str, Any], kp_name: str, mode: str, user_answer: List[str]) -> List[Dict[str, str]]:
    ctx = question_context(question, kp_name)
    picked = _keys_text(question, user_answer)
    if mode == "hint":
        user = (
            f"{ctx}\n\n学员选择：{picked}\n"
            "请只给一条“解题思路提示”，点出题干关键词与判断依据，不要直接说出正确选项。80 字以内。"
        )
    elif mode == "wrong":
        user = (
            f"{ctx}\n\n"
            f"学员选择：{picked}\n"
            f"正确答案：{_answer_text(question)}\n"
            "本题系统判定为「学员答错」。请严格按此判定讲解，不要说“你选对了”。\n"
            "结构：①指出学员选择与正确答案的差异（错在哪）②正确答案的依据 ③一句话记忆点。260 字以内。"
        )
    elif mode == "extend":
        user = f"{ctx}\n\n请围绕该知识点补充 2 个易混淆点或延伸考点，并各用一句话说明区别。200 字以内。"
    else:
        user = (
            f"{ctx}\n\n请生成一段解析：①正确答案的依据 ②逐个排除干扰项（可用一句话合并）③易错提醒。280 字以内。"
        )
    return [{"role": "system", "content": BASE_SYSTEM}, {"role": "user", "content": user}]


def recommend_messages(weak: List[Dict[str, Any]], stats: Dict[str, Any], limit: int = 10) -> List[Dict[str, str]]:
    kp_lines = "\n".join(
        f"- {w['name']}：作答 {w['attempts']} 次，正确率 {w['accuracy']}%，待掌握题目 {w['unmastered']} 道"
        for w in weak
    ) or "- 暂无作答记录"
    user = (
        "以下是学员的知识点掌握情况（正确率越低越薄弱）：\n"
        f"{kp_lines}\n\n总体：已作答 {stats.get('total_attempts', 0)} 次，总体正确率 {stats.get('accuracy', 0)}%。\n\n"
        f"请给出今天的复习方案：①优先攻克的 2 个知识点及理由 ②建议练习的题型与题量（总量约 {limit} 题）"
        "③一条可执行的记忆方法。用 1. 2. 3. 分点，250 字以内。"
    )
    return [{"role": "system", "content": BASE_SYSTEM}, {"role": "user", "content": user}]


def chat_messages(history: List[Dict[str, str]], question: Dict[str, Any] = None,
                  kp_name: str = "", bank_hint: str = "") -> List[Dict[str, str]]:
    system = BASE_SYSTEM
    if question:
        system += "\n\n当前正在讲解的题目：\n" + question_context(question, kp_name)
    if bank_hint:
        system += "\n\n题库概况：\n" + bank_hint
    msgs = [{"role": "system", "content": system}]
    # 只带最近 6 轮、每条截断到 800 字：本地 4B 模型 prefill 很贵，长上下文会明显拖慢首字
    for m in history[-6:]:
        role = m.get("role") if m.get("role") in ("user", "assistant") else "user"
        item = {"role": role, "content": str(m.get("content", ""))[:800]}
        images = m.get("images") or []
        if images and role == "user":
            item["images"] = list(images)[:4]      # 图片直接透传给模型，用于看图讲解
        msgs.append(item)
    return msgs


def generate_messages(kp_name: str, kp_desc: str, samples: List[Dict[str, Any]], count: int = 3,
                      qtype: str = "") -> List[Dict[str, str]]:
    sample_text = "\n\n".join(
        f"[示例{idx + 1}] 题型：{TYPE_LABEL.get(s.get('type'))}\n题干：{s.get('stem')}\n"
        f"选项：{'/'.join(o['text'] for o in s.get('options') or []) if s.get('type') != 'judge' else '正确/错误'}\n"
        f"答案：{_answer_text(s)}"
        for idx, s in enumerate(samples)
    )
    type_hint = f"题型统一为{TYPE_LABEL.get(qtype, qtype)}。" if qtype else "题型可混合单选、多选、判断。"
    user = (
        f"知识点：{kp_name}（{kp_desc}）\n{type_hint}\n"
        f"以下是该题库的示例题，请学习其出题风格与难度：\n{sample_text}\n\n"
        f"请仿照上述风格，新出 {count} 道同知识点练习题，难度接近，不得与示例重复。\n"
        "严格按以下格式输出，每题之间空一行：\n"
        "【题型】单选/多选/判断\n【题干】...\n【选项】A. ...|B. ...|C. ...|D. ...（判断题写“正确|错误”）\n"
        "【答案】...\n【解析】...（60 字内）\n最后追加一行“以上题目由 AI 生成，请核对后再使用。”"
    )
    return [
        {"role": "system", "content": "你是企业培训出题专家，熟悉中国移动品牌、网络、安全与公文等条线知识。"},
        {"role": "user", "content": user},
    ]
