"""题库体检：结构完整性 + 可追溯性审计。

用法：python3 backend/scripts/verify_bank.py
退出码非 0 表示存在阻断性问题（缺答案、答案与选项不匹配等）。
"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]          # 工作目录（含 考试资料/ 题库/）
DATA = Path(__file__).resolve().parents[1] / "app" / "data"

VALID_TYPES = {"single", "multiple", "judge"}
VALID_STATUS = {"verified", "keyed", "flagged", "corrected", "ai", "custom"}


def main() -> int:
    bank = json.loads((DATA / "bank.json").read_text(encoding="utf-8"))
    kps = {k["id"] for k in bank["knowledge_points"]}
    questions = bank["questions"]

    errors, warnings = [], []
    ids = set()

    for q in questions:
        qid = q.get("id", "?")
        if qid in ids:
            errors.append(f"{qid}: 题目 ID 重复")
        ids.add(qid)

        if q.get("type") not in VALID_TYPES:
            errors.append(f"{qid}: 非法题型 {q.get('type')}")
        if q.get("kp") not in kps:
            errors.append(f"{qid}: 知识点不存在 {q.get('kp')}")
        if not q.get("answer"):
            errors.append(f"{qid}: 缺少答案")
        if not q.get("explanation"):
            errors.append(f"{qid}: 缺少解析")

        keys = {o["key"] for o in q.get("options", [])}
        if q["type"] == "judge":
            if keys != {"T", "F"}:
                errors.append(f"{qid}: 判断题选项应为 T/F")
            if not set(q["answer"]) <= {"T", "F"}:
                errors.append(f"{qid}: 判断题答案非法")
        else:
            if len(keys) < 2:
                errors.append(f"{qid}: 选项不足")
            if not set(q["answer"]) <= keys:
                errors.append(f"{qid}: 答案 {q['answer']} 不在选项 {sorted(keys)} 中")
            if q["type"] == "single" and len(q["answer"]) != 1:
                errors.append(f"{qid}: 单选题答案数量应为 1")

        src = q.get("source") or {}
        if not src.get("file"):
            errors.append(f"{qid}: 缺少来源文件（不可追溯）")
        if not src.get("locator"):
            warnings.append(f"{qid}: 缺来源定位（页码/行号）")
        if not src.get("quote"):
            warnings.append(f"{qid}: 缺原文引文")
        if q.get("origin") == "docs":
            name = src.get("file", "")
            cands = [ROOT / "考试资料" / name, ROOT / name]
            if not any(p.exists() for p in cands):
                errors.append(f"{qid}: 引用的资料不存在 {name}")

        if (q.get("verify") or {}).get("status") not in VALID_STATUS:
            warnings.append(f"{qid}: 核对状态未标注")

    print(f"题库：{len(questions)} 题 | 知识点 {len(kps)} 个")
    print("来源：", dict(Counter(q.get("origin") for q in questions)))
    print("题型：", dict(Counter(q.get("type") for q in questions)))
    print("核对状态：", dict(Counter((q.get("verify") or {}).get("status") for q in questions)))

    coverage = Counter(q.get("kp") for q in questions)
    print("知识点覆盖：")
    for k in bank["knowledge_points"]:
        n = coverage.get(k["id"], 0)
        flag = "" if n else "  ← 无题目"
        print(f"  {k['name']:<16} {n:>3}{flag}")
        if not n:
            warnings.append(f"知识点 {k['name']} 没有题目")

    corrected = [q for q in questions if (q.get("verify") or {}).get("status") == "corrected"]
    if corrected:
        print("\n已校正（保留原始答案）：")
        for q in corrected:
            print(f"  {q['id']} 原 {q.get('original_answer')} → 现 {q.get('answer_text')}：{q['stem'][:34]}")

    flagged = [q for q in questions if (q.get("verify") or {}).get("status") == "flagged"]
    if flagged:
        print("\n存在瑕疵（答案保留，已标注）：")
        for q in flagged:
            print(f"  {q['id']}：{(q.get('verify') or {}).get('note', '')[:60]}")

    if warnings:
        print(f"\n提示 {len(warnings)} 条（不影响使用）：")
        for w in warnings[:8]:
            print("  ·", w)
    if errors:
        print(f"\n错误 {len(errors)} 条：")
        for e in errors:
            print("  ✗", e)
        return 1
    print("\n体检通过：结构完整、答案与选项匹配、来源可追溯。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
