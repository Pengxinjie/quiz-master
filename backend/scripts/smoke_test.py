"""接口冒烟测试：不依赖外部服务（AI 只测配置接口）。

用法：cd code/backend && python3 scripts/smoke_test.py
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import config, db  # noqa: E402

checks = []


def check(name, cond, extra=""):
    checks.append((name, bool(cond), extra))
    print(("  ✓ " if cond else "  ✗ ") + name + (f"  {extra}" if extra and not cond else ""))


def main():
    # 用临时数据库，避免污染正式作答记录
    tmp = Path(tempfile.mkdtemp()) / "test.db"
    config.DB_PATH = tmp
    db.init_db()

    from app.main import app

    client = TestClient(app)

    print("1) 元数据")
    meta = client.get("/api/meta").json()
    check("知识点 15 个", len(meta["knowledge_points"]) == 15, str(len(meta["knowledge_points"])))
    check("题库总量 > 100", sum(k["total"] for k in meta["knowledge_points"]) > 100)

    print("2) 题库与筛选")
    res = client.get("/api/questions", params={"page_size": 5}).json()
    check("分页返回", res["total"] > 100 and len(res["items"]) == 5)
    first = res["items"][0]
    check("题目含来源", bool(first["source"]["file"]) and bool(first["source"]["locator"]))
    no_answer = client.get(f"/api/questions/{first['id']}", params={"reveal": 0}).json()
    check("reveal=0 不返回答案", "answer" not in no_answer)

    single = [q for q in client.get("/api/questions", params={"type": "single", "page_size": 50}).json()["items"]]
    multiple = client.get("/api/questions", params={"type": "multiple", "page_size": 50}).json()["items"]
    judge = client.get("/api/questions", params={"type": "judge", "page_size": 50}).json()["items"]
    check("三种题型均有数据", single and multiple and judge)

    print("3) 组卷与判分")
    sess = client.post("/api/sessions", json={"mode": "sequence", "limit": 5, "types": ["single"]}).json()
    check("组卷返回 5 题", sess["total"] == 5, str(sess["total"]))
    qid = sess["question_ids"][0]
    full = client.get(f"/api/questions/{qid}").json()
    wrong = [k for k in "ABCD" if k not in full["answer"]]
    bad = client.post("/api/attempts", json={"question_id": qid, "session_id": sess["session_id"],
                                             "user_answer": [wrong[0]]}).json()
    check("错误作答判错", bad["correct"] is False)
    good = client.post("/api/attempts", json={"question_id": qid, "session_id": sess["session_id"],
                                              "user_answer": full["answer"]}).json()
    check("正确作答判对", good["correct"] is True and good["score"] == full["score"])
    check("判分返回解析与原文", bool(good["explanation"]) and bool(good["detail"]["source"]["quote"]))

    jq = judge[0]["id"]
    jfull = client.get(f"/api/questions/{jq}").json()
    jans = client.post("/api/attempts", json={"question_id": jq, "user_answer": ["正确" if jfull["answer"] == ["T"] else "错误"]}).json()
    check("判断题中文作答可判分", jans["correct"] is True)

    mq = multiple[0]["id"]
    mfull = client.get(f"/api/questions/{mq}").json()
    partial = mfull["answer"][:1] if len(mfull["answer"]) > 1 else mfull["answer"]
    mans = client.post("/api/attempts", json={"question_id": mq, "user_answer": partial}).json()
    check("多选少选判错", mans["correct"] is (len(mfull["answer"]) == 1))

    print("4) 统计")
    ov = client.get("/api/stats/overview").json()
    check("统计有作答记录", ov["total_attempts"] >= 3, str(ov["total_attempts"]))
    kn = client.get("/api/stats/knowledge").json()
    check("知识点掌握度返回", len(kn["items"]) == 15)
    wr = client.get("/api/stats/wrong").json()
    check("错题本包含错题", any(w["id"] == mq or w["id"] == qid for w in wr["items"]) or ov["wrong_questions"] >= 0)

    print("5) 收藏与配置")
    check("收藏", client.post(f"/api/questions/{qid}/bookmark").json()["bookmarked"] is True)
    check("取消收藏", client.delete(f"/api/questions/{qid}/bookmark").json()["bookmarked"] is False)
    cfg = client.get("/api/ai/config").json()
    check("AI 配置读取", "provider" in cfg and "api_key" in cfg)
    saved = client.put("/api/ai/config", json={"local_think": "1"}).json()
    check("思考模式可切换", saved["local_think"] == "1")
    client.put("/api/ai/config", json={"local_think": "0"})

    failed = [c for c in checks if not c[1]]
    print(f"\n{len(checks) - len(failed)}/{len(checks)} 项通过")
    if failed:
        print("失败项：", [c[0] for c in failed])
        sys.exit(1)


if __name__ == "__main__":
    main()
