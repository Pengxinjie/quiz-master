"""判题与题目序列化：答案规范化、判分、对前端的安全脱敏。"""
import json
from typing import Any, Dict, List

JUDGE_TRUE = {"正确", "对", "T", "TRUE", "YES", "√", "A"}
JUDGE_FALSE = {"错误", "错", "F", "FALSE", "NO", "×", "B"}


def normalize_answer(qtype: str, raw: List[str]) -> List[str]:
    """把用户作答归一化为与题库同构的答案数组。"""
    items = [str(x).strip() for x in (raw or []) if str(x).strip()]
    if qtype == "judge":
        if not items:
            return []
        v = items[0].upper()
        if items[0] in JUDGE_TRUE or v in JUDGE_TRUE:
            return ["T"]
        if items[0] in JUDGE_FALSE or v in JUDGE_FALSE:
            return ["F"]
        return []
    if qtype == "single":
        return [items[0].upper()] if items else []
    return sorted({x.upper() for x in items})


def is_correct(qtype: str, answer: List[str], user: List[str]) -> bool:
    """单选/判断完全一致；多选需完全命中（不设漏选得分）。"""
    if not user:
        return False
    return sorted(answer) == sorted(user)


def load_answer(row: Any) -> List[str]:
    return json.loads(row["answer"]) if isinstance(row["answer"], str) else list(row["answer"])


def question_out(row: Any, reveal: bool = False, extra: Dict[str, Any] = None) -> Dict[str, Any]:
    """题库行 -> 前端 DTO。reveal=False 时不返回答案与解析，避免练习时泄题。"""
    data = {
        "id": row["id"],
        "type": row["type"],
        "stem": row["stem"],
        "options": json.loads(row["options"]),
        "score": row["score"],
        "difficulty": row["difficulty"],
        "kp": row["kp_id"],
        "tags": json.loads(row["tags"] or "[]"),
        "origin": row["origin"],
        "verify_status": row["verify_status"],
        "verify_note": row["verify_note"],
        "source": {
            "file": row["source_file"],
            "locator": row["source_locator"],
            "quote": row["source_quote"],
            "note": row["verify_note"],
        },
    }
    if reveal:
        data["answer"] = load_answer(row)
        data["answer_text"] = row["answer_text"]
        data["explanation"] = row["explanation"]
        data["original_answer"] = row["original_answer"]
    if extra:
        data.update(extra)
    return data
