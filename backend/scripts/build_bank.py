"""合并主题库与示例库，生成 app/data/bank.json（含 15 个知识点）。

用法：python backend/scripts/build_bank.py
主题库 questions_docs.json 由考试资料整理；示例库 questions_sample.json 取自
题库/学习资料.xlsx，仅作为出题风格参考。
"""
import json
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "app" / "data"

KNOWLEDGE_POINTS = [
    ("kp-culture", "企业文化与党建引领", "核心价值观、使命愿景、精神主线、三红模式、红色教育基地"),
    ("kp-market", "市场与客户服务", "三大主业、服务属性、心级服务、三个一、清源行动、FTTR、福小伴"),
    ("kp-brand", "品牌与产品体系", "全球通、移动爱家、移动智企、咪咕、九天、移动云、梧桐大数据"),
    ("kp-ai-ict", "政企与算力（大模型行业）", "Token、大模型训练、Transformer、智算中心、移动云布局、AI智能体、RAG"),
    ("kp-policy-ict", "政企市场与自主集成", "四个自主转型、政企项目全生命周期管理"),
    ("kp-ai", "人工智能与大模型基础", "大模型能力边界、AI+网络、提示词、数字人、幻觉与通用性"),
    ("kp-network", "网络与通信技术", "网络云8+X、传输网演进、5G-A、TCP/IP、PON、FTTR、路由与IP"),
    ("kp-ops", "网络运维与故障处理", "故障分级、三个第一/四个先后、割接窗口、装维抢修"),
    ("kp-service", "服务规范与现场处置", "上门服务行为、工艺检查、故障处理原则、专线投诉"),
    ("kp-security", "保密与信息安全", "密级与保密期限、涉密文件与设备、移动办公、终端与邮件管控"),
    ("kp-legal", "法律法规合规", "广告法、酒驾醉驾、赌博罪、个人信息保护、民法典合同、四法二条例"),
    ("kp-integrity", "廉洁从业", "礼品礼金、利益冲突、五个不准、四种形态、业务接待标准"),
    ("kp-writing", "公文写作与行文规范", "写作要素与程序、文种、主送与抄送、联合行文、办文时限"),
    ("kp-comm", "沟通表达与项目化运作", "沟通定义与5W、理性宣传、项目要素与项目化运作"),
    ("kp-safety", "安全生产与现场作业", "安全用电与安全电压、机房管理、登高作业、事故调查"),
]


def load(name: str):
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    docs = load("questions_docs.json")
    sample = load("questions_sample.json")
    extra_path = DATA / "questions_extra.json"
    extra = json.loads(extra_path.read_text(encoding="utf-8")) if extra_path.exists() else []

    kp_ids = {k[0] for k in KNOWLEDGE_POINTS}
    problems = []
    ids = set()
    for q in docs + sample + extra:
        if q["kp"] not in kp_ids:
            problems.append(f"未知知识点 {q['id']} -> {q['kp']}")
        if q["id"] in ids:
            problems.append(f"重复题目 ID {q['id']}")
        ids.add(q["id"])
        if not q["answer"]:
            problems.append(f"缺少答案 {q['id']}")
        if q["type"] != "judge" and not q.get("options"):
            problems.append(f"缺少选项 {q['id']}")
    if problems:
        raise SystemExit("题库校验失败：\n" + "\n".join(problems))

    payload = {
        "meta": {
            "title": "转正考试智能刷题题库",
            "based_on": "考试资料/（7 份培训资料）为主；题库/学习资料.xlsx 仅作出题风格参考",
            "docs_count": len(docs),
            "sample_count": len(sample),
            "extra_count": len(extra),
            "total": len(docs) + len(sample) + len(extra),
            "built_at": "2026-12-01",
        },
        "knowledge_points": [
            {"id": k, "name": n, "description": d, "sort": i} for i, (k, n, d) in enumerate(KNOWLEDGE_POINTS)
        ],
        "questions": docs + sample + extra,
    }
    (DATA / "bank.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    allq = docs + sample + extra
    print(f"题库合计 {len(allq)} 题（主题库 {len(docs)} / 示例库 {len(sample)} / 扩写 {len(extra)}）")
    print("题型分布：", dict(Counter(q["type"] for q in allq)))
    print("知识点 × 题型：")
    grid = {}
    for q in allq:
        grid.setdefault(q["kp"], Counter())[q["type"]] += 1
    for k, _n, _d in [(x[0], x[1], x[2]) for x in KNOWLEDGE_POINTS]:
        c = grid.get(k, Counter())
        print(f"  {k:15s} 单{c['single']:3d} 多{c['multiple']:3d} 判{c['judge']:3d} 合{sum(c.values()):3d}")


if __name__ == "__main__":
    main()
