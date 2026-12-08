"""判题与题目序列化：答案规范化、判分、对前端的安全脱敏。"""
import json
import re
from typing import Any, Dict, List

JUDGE_TRUE = {"正确", "对", "T", "TRUE", "YES", "√", "A"}
JUDGE_FALSE = {"错误", "错", "F", "FALSE", "NO", "×", "B"}

CHOICE_TYPES = {"single", "multiple", "judge"}
ALL_TYPES = {"single", "multiple", "judge", "blank", "short"}
# 简答题按关键词命中率判分，达到该比例视为答对
SHORT_PASS_RATIO = 0.6

_PUNCT = re.compile(r"[\s,，。;；:：!！?？\"'“”‘’()（）\[\]【】、·…—-]+")


def _norm_text(text: Any) -> str:
    """归一化文本：去空白与标点、全角字母数字转半角、转小写。"""
    s = str(text or "")
    s = s.translate(str.maketrans(
        "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ",
        "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
    ))
    return _PUNCT.sub("", s).lower()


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
    if qtype == "blank":
        return items
    if qtype == "short":
        return [" ".join(items)] if items else []
    return sorted({x.upper() for x in items})


def _blank_alternatives(item: Any) -> List[str]:
    """填空答案可用 / 分隔多个可接受写法。"""
    return [x for x in (_norm_text(part) for part in re.split(r"[/|]", str(item))) if x]


def is_correct(qtype: str, answer: List[str], user: List[str]) -> bool:
    """单选/判断完全一致；多选完全命中；填空逐空命中；简答按关键词比例。"""
    if not user:
        return False
    if qtype == "blank":
        if len(user) < len(answer):
            return False
        return all(
            bool(mine := _norm_text(user[i])) and mine in _blank_alternatives(expected)
            for i, expected in enumerate(answer)
        )
    if qtype == "short":
        keywords = [k for k in answer if _norm_text(k)]
        if not keywords:
            return bool(_norm_text(user[0]))
        text = _norm_text(user[0])
        hits = sum(1 for k in keywords if _norm_text(k) in text)
        return hits / len(keywords) >= SHORT_PASS_RATIO
    return sorted(answer) == sorted(user)


def grade_detail(qtype: str, answer: List[str], user: List[str]) -> Dict[str, Any]:
    """判分附加信息：填空题的逐空结果、简答题的关键词命中情况。"""
    if qtype == "blank":
        return {
            "blanks": [
                {
                    "expected": answer[i] if i < len(answer) else "",
                    "ok": bool(i < len(user) and _norm_text(user[i])
                              and _norm_text(user[i]) in _blank_alternatives(answer[i])),
                }
                for i in range(len(answer))
            ]
        }
    if qtype == "short":
        text = _norm_text(user[0]) if user else ""
        hits = [k for k in answer if _norm_text(k) and _norm_text(k) in text]
        return {"hit_keywords": hits, "keywords": list(answer),
                "ratio": round(len(hits) / len(answer), 2) if answer else 0.0}
    return {}


def load_answer(row: Any) -> List[str]:
    return json.loads(row["answer"]) if isinstance(row["answer"], str) else list(row["answer"])


def fills_text(qtype: str) -> bool:
    return qtype in ("blank", "short")


def question_out(row: Any, reveal: bool = False, extra: Dict[str, Any] = None) -> Dict[str, Any]:
    """题库行 -> 前端 DTO。reveal=False 时不返回答案与解析，避免练习时泄题。"""
    answer = load_answer(row)
    data = {
        "id": row["id"],
        "exam": row["exam_id"] if "exam_id" in row.keys() else "",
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
    if row["type"] == "blank":
        # 只暴露空的数量，不暴露答案
        data["blank_count"] = len(answer)
    if reveal:
        data["answer"] = answer
        data["answer_text"] = row["answer_text"]
        data["explanation"] = row["explanation"]
        data["original_answer"] = row["original_answer"]
        if row["type"] == "short":
            data["keywords"] = answer
    if extra:
        data.update(extra)
    return data
