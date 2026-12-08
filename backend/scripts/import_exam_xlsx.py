"""把一份 Excel 题库导入成一场新考试（缺知识点时按题干关键词自动归类）。

用法：
    python3 backend/scripts/import_exam_xlsx.py "合并题库.xlsx" "算力业务部考试"

表格列名支持：题型 / 题目(题干) / 选项A~F / 答案 / 解析 / 知识点 / 难度 / 标签。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db                          # noqa: E402
from app.routers.admin import _parse_rows   # noqa: E402


def main(path: str, exam_name: str) -> None:
    import pandas as pd

    db.migrate()
    row = db.query_one("SELECT id FROM exams WHERE name=?", (exam_name,))
    exam_id = row["id"] if row else db.create_exam(exam_name, "由 Excel 题库导入")
    df = pd.read_excel(path, sheet_name=0, header=0).fillna("")
    result = _parse_rows(df.to_dict(orient="records"), exam_id, "")
    print(f"考试：{exam_name}（{exam_id}）")
    print(f"总行数 {result['total']} / 新增 {result['inserted']} / 覆盖 {result['updated']} / 跳过 {result['skipped']}")
    for err in result["errors"]:
        print("  ", err)
    counts = db.query(
        "SELECT k.name, COUNT(q.id) c FROM knowledge_points k"
        " LEFT JOIN questions q ON q.kp_id=k.id WHERE k.exam_id=? GROUP BY k.id ORDER BY c DESC", (exam_id,))
    for r in counts:
        print(f"  {r['name']}: {r['c']}")
    print(f"题库总量：{db.query_one('SELECT COUNT(*) c FROM questions WHERE exam_id=?', (exam_id,))['c']}")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("用法：python3 backend/scripts/import_exam_xlsx.py 文件.xlsx 考试名称")
        raise SystemExit(1)
    main(sys.argv[1], sys.argv[2])
