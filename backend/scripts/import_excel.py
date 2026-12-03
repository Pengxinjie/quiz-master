"""把 题库/学习资料.xlsx 解析为 questions_sample.json（示例题库，仅作出题风格参考）。

用法：python backend/scripts/import_excel.py [xlsx路径]
输出：backend/app/data/questions_sample.json
说明：答案以 xlsx 为准；已按题意核对的问题在 verify 中标注 corrected/flagged。
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "app" / "data"
DEFAULT_SRC = Path(__file__).resolve().parents[3] / "题库" / "学习资料.xlsx"

TYPE_MAP = {"单选": "single", "多选": "multiple", "判断": "judge"}
DIFF_MAP = {"低": "easy", "中": "medium", "高": "hard"}

# 题干关键词 -> (知识点, 标签, 解析, 核对状态, 说明)
CURATED = json.loads((DATA / "sample_curation.json").read_text(encoding="utf-8"))


def norm(text) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()


def main(src: Path) -> None:
    df = pd.read_excel(src, sheet_name=0, header=0)
    df.columns = ["q", "type", "options", "answer", "score", "level", "analysis"]

    items, used = [], set()
    for i, row in df.iterrows():
        stem = norm(row["q"])
        hits = [k for k in CURATED if k in stem]
        if len(hits) != 1:
            raise SystemExit(f"第 {i + 2} 行无法唯一定位知识点：{stem[:40]} -> {hits}")
        entry = CURATED[hits[0]]
        used.add(hits[0])

        qtype = TYPE_MAP[norm(row["type"])]
        raw_answer = norm(row["answer"])
        if qtype == "judge":
            options = [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}]
            answer = ["T"] if raw_answer == "正确" else ["F"]
        else:
            options = [{"key": chr(65 + j), "text": norm(t)}
                       for j, t in enumerate(str(row["options"]).split("|"))]
            answer = sorted({c for c in raw_answer.upper() if "A" <= c <= chr(64 + len(options))})
        if entry.get("fix"):
            answer = entry["fix"]

        items.append({
            "id": "S%03d" % (i + 1),
            "type": qtype,
            "stem": stem,
            "options": options,
            "answer": answer,
            "answer_text": ("正确" if answer == ["T"] else "错误") if qtype == "judge" else "".join(answer),
            "original_answer": raw_answer,
            "score": int(row["score"]),
            "difficulty": DIFF_MAP[norm(row["level"])],
            "kp": entry["kp"],
            "tags": entry["tags"],
            "explanation": entry["explanation"],
            "origin": "sample",
            "source": {"file": "题库/学习资料.xlsx", "locator": f"试题表第 {i + 2} 行", "quote": stem},
            "verify": {"status": entry["status"], "note": entry["note"]},
        })

    missing = [k for k in CURATED if k not in used]
    if missing:
        raise SystemExit(f"校对表中有未匹配条目：{missing}")

    out = DATA / "questions_sample.json"
    out.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {out.relative_to(DATA.parents[1])}：{len(items)} 题")
    print("题型：", dict(Counter(q["type"] for q in items)))
    print("核对状态：", dict(Counter(q["verify"]["status"] for q in items)))


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SRC)
