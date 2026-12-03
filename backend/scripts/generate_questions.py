"""依据考试资料素材，用 API 通道批量扩写题目（单选 / 多选 / 判断）。

前置：先跑 extract_source_qa.py 生成 app/data/source_qa.json。
产出：app/data/questions_extra.json（由 build_bank.py 合并进 bank.json）

用法：
    python backend/scripts/generate_questions.py --dry-run     # 只看计划
    python backend/scripts/generate_questions.py              # 实际生成
"""
import argparse
import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import db  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "app" / "data"
SRC = DATA / "source_qa.json"
OUT = DATA / "questions_extra.json"

# 每个知识点的目标题量（含已有题）
TARGET = {
    "kp-culture": 26, "kp-market": 26, "kp-brand": 24, "kp-ai-ict": 26,
    "kp-policy-ict": 22, "kp-ai": 26, "kp-network": 30, "kp-ops": 24,
    "kp-service": 24, "kp-security": 28, "kp-legal": 28, "kp-integrity": 24,
    "kp-writing": 24, "kp-comm": 22, "kp-safety": 22,
}

# 模块 → 默认知识点
MODULE_KP = {
    "一、网络条线": "kp-network",
    "二、市场条线": "kp-market",
    "三、科创与 AI": "kp-ai",
    "四、客户服务与投诉": "kp-service",
    "五、政企条线": "kp-policy-ict",
    "六、综合口：公文写作、保密与移动办公": "kp-writing",
    "七、党建与企业文化": "kp-culture",
    "八、法律事务与合规": "kp-legal",
    "九、廉政纪法与职业道德": "kp-integrity",
    "十、人力资源管理": "kp-comm",
    "企业文化与党建引领": "kp-culture",
    "政企部分": "kp-ai-ict",
    "网络部分": "kp-network",
    "一班复习资料(1)": "kp-market",
    "业务类：基于客户满意的服务运营体系": "kp-service",
    "培训考点0807(纯文字)": "kp-legal",
}

# 关键词打分：命中题干权重高于命中答案，最终取分数最高者
KEYWORDS = {
    "kp-ops": ("故障", "割接", "抢修", "装维", "运维规程", "告警", "退服", "抢通"),
    "kp-safety": ("安全生产", "安全用电", "安全电压", "登高", "消防", "事故调查", "触电",
                  "施工安全", "机房管理", "劳保", "危险作业"),
    "kp-security": ("保密", "密级", "涉密", "终端安全", "4A", "数据分类分级", "钓鱼邮件",
                    "移动办公", "信息安全", "密码", "口令", "病毒", "数据泄露"),
    "kp-brand": ("全球通", "移动爱家", "移动智企", "咪咕", "九天", "移动云", "梧桐", "品牌",
                 "产品体系", "福小伴", "和彩云", "5G新通话"),
    "kp-ai-ict": ("大模型", "智算", "算力", "Token", "Transformer", "RAG", "智能体", "训练",
                  "推理", "聚合调度"),
    "kp-policy-ict": ("政企", "自主集成", "四个自主", "全生命周期", "招投标", "DICT", "行业解决方案"),
    "kp-comm": ("沟通", "项目化运作", "汇报", "表达", "倾听", "说服", "跨部门"),
    "kp-writing": ("公文", "文种", "主送", "抄送", "行文", "办文", "请示", "报告", "通知", "函"),
    "kp-legal": ("广告法", "民法典", "合同", "个人信息保护", "酒驾", "赌博", "四法二条例",
                 "违法", "法律责任", "刑法", "消费者权益"),
    "kp-integrity": ("廉洁", "礼品", "礼金", "利益冲突", "四种形态", "业务接待", "廉政",
                     "纪律", "处分", "八项规定"),
    "kp-service": ("服务规范", "服务礼仪", "投诉", "满意度", "上门服务", "现场", "工单", "客户感知"),
    "kp-market": ("市场", "营销", "客户份额", "三大主业", "心级服务", "清源", "渠道", "套餐"),
    "kp-culture": ("企业文化", "价值观", "使命", "愿景", "党建", "党支部", "红色", "精神主线"),
    "kp-network": ("网络", "5G", "核心网", "传输", "光缆", "PON", "IP", "路由", "基站", "切片"),
}

SYSTEM = (
    "你是中国移动内部培训的出题专家。你只依据用户给出的素材出题，"
    "不得引入素材之外的事实、数字或人名。输出严格为 JSON 数组，不要任何解释文字。"
)

PROMPT = """以下是「{kp}」相关的培训素材（编号 S1、S2…）：

{material}

请据此出 {n} 道题，题型分布：{mix}。

硬性要求：
1. 每道题的正确项必须能在素材中找到直接依据，干扰项要明显错误但看起来合理；
2. 单选 = 恰好 4 个选项、1 个正确答案；多选 = 恰好 4 个选项、2~3 个正确答案；判断 = 选项固定为「正确」「错误」、1 个答案；
3. 不得出现「以上都对/都不对/全部正确」这类选项，不得使用「下列说法错误的是」以外的反向表述造成歧义；
4. 题干要具体，能独立看懂（不要写「本文提到…」），长度 15~60 字；
5. explanation 用 30~80 字说明依据，不要复述题干；
6. quote 摘录素材原文连续片段（不超过 40 字），必须能在素材中逐字找到；
7. src 填写该题依据的素材编号。

输出格式（JSON 数组，不要 markdown 代码块）：
[{{"type":"single","stem":"...","options":[{{"key":"A","text":"..."}},{{"key":"B","text":"..."}},{{"key":"C","text":"..."}},{{"key":"D","text":"..."}}],"answer":["A"],"explanation":"...","src":"S1","quote":"..."}}]
"""


def classify(rec: dict) -> str:
    """按关键词打分为素材选知识点；题干命中权重更高，无命中时回落到模块默认。"""
    head = rec["module"] + rec["q"]
    body = rec["a"]
    best, best_score = "", 0
    for kp, words in KEYWORDS.items():
        score = sum(3 for w in words if w in head) + sum(1 for w in words if w in body)
        if score > best_score:
            best, best_score = kp, score
    default = MODULE_KP.get(rec["module"]) or MODULE_KP.get(rec["doc"].replace(".docx", ""), "kp-ai")
    if best_score >= 2:
        return best
    return default


def norm(text: str) -> str:
    return re.sub(r"[\s，。、；：“”‘’（）()【】《》?？!！,.;:]", "", text or "")


LEAD_REF = re.compile(r"^\s*(根据|依据)?(上述)?(素材|材料|原文|题库)[中里]?[，,：:]?\s*")


def clean_stem(stem: str) -> str:
    """去掉题干里的「根据素材…」这类指代——题目要能独立看懂。"""
    text = LEAD_REF.sub("", stem or "")
    text = (text.replace("素材中的", "规定的").replace("材料中的", "规定的")
                .replace("原文中的", "规定的"))
    text = re.sub(r"(符合|依据)素材(的)?", "符合规范", text)
    return (text.replace("符合规定的要求", "符合要求").replace("符合规定的定义", "符合定义")
                .replace("符合规定的描述", "符合描述").strip())


def load_all_questions() -> list:
    """以三个源文件为准（bank.json 是它们的合并产物，重复读取会把题目算两遍）。"""
    out = []
    for name in ("questions_docs.json", "questions_sample.json", "questions_extra.json"):
        p = DATA / name
        if p.exists():
            out += json.loads(p.read_text(encoding="utf-8"))
    return out


def call_api(messages: list) -> str:
    s = db.get_settings()
    key = s.get("api_key") or ""
    base = (s.get("api_base_url") or "https://api.deepseek.com/v1").rstrip("/")
    model = s.get("api_model") or "deepseek-chat"
    if not key:
        raise SystemExit("未配置 API Key，请先在「模型与密钥」里添加")
    with httpx.Client(timeout=180) as client:
        resp = client.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model, "temperature": 0.8, "max_tokens": 2600,
                  "messages": [{"role": "system", "content": SYSTEM},
                               {"role": "user", "content": messages[0]["content"]}]},
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"API {resp.status_code}: {resp.text[:200]}")
    return resp.json()["choices"][0]["message"]["content"]


def parse_json_array(text: str) -> list:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def validate(item: dict, material: str) -> str:
    """返回错误原因，空串表示通过。"""
    t = item.get("type")
    stem = (item.get("stem") or "").strip()
    opts = item.get("options") or []
    ans = [str(a).upper() for a in (item.get("answer") or [])]
    if t not in ("single", "multiple", "judge"):
        return "题型非法"
    if not (12 <= len(stem) <= 90):
        return "题干长度不合适"
    if re.search(r"以上都|全部都|均正确|均错误", stem + "".join(o.get("text", "") for o in opts)):
        return "含以上都类选项"
    if t == "judge":
        texts = [o.get("text") for o in opts]
        if texts != ["正确", "错误"] and texts != ["错误", "正确"]:
            return "判断题选项不规范"
        if len(ans) != 1 or ans[0] not in ("A", "B", "T", "F", "对", "错"):
            return "判断题答案不规范"
    else:
        keys = [o.get("key") for o in opts]
        if keys != ["A", "B", "C", "D"]:
            return "选项必须为 A-D 四个"
        if any(not (o.get("text") or "").strip() for o in opts):
            return "存在空选项"
        if t == "single" and len(ans) != 1:
            return "单选必须 1 个答案"
        if t == "multiple" and not (2 <= len(ans) <= 3):
            return "多选答案需 2~3 个"
        if any(a not in keys for a in ans):
            return "答案不在选项中"
    quote = (item.get("quote") or "").strip()
    if not quote:
        return "缺少原文依据"
    if norm(quote) not in norm(material):
        return "摘录与原文不符"
    expl = (item.get("explanation") or "").strip()
    if len(expl) < 10:
        return "解析过短"
    return ""


MIN_PER_TYPE = 8   # 每个知识点每种题型至少 8 道


def build_batches(records_by_kp: dict, have: dict) -> list:
    """按「每知识点 × 每题型」的缺口规划调用：先补多选题、判断题，再补单选。"""
    plan = []
    for kp in TARGET:
        recs = records_by_kp.get(kp) or []
        if not recs:
            continue
        cur = dict(have.get(kp, {}))
        for qtype in ("multiple", "judge", "single"):
            deficit = max(MIN_PER_TYPE - cur.get(qtype, 0), 0)
            while deficit > 0:
                n = min(5, max(deficit, 3))
                window = [recs[(len(plan) + k) % len(recs)] for k in range(3)]
                plan.append({"kp": kp, "n": n, "type": qtype, "records": window})
                cur[qtype] = cur.get(qtype, 0) + n
                deficit -= n
    return plan


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    if not SRC.exists():
        raise SystemExit("缺少 source_qa.json，请先运行 extract_source_qa.py")
    records = json.loads(SRC.read_text(encoding="utf-8"))
    for r in records:
        r["kp"] = classify(r)

    existing = load_all_questions()
    due = {norm(q["stem"]) for q in existing}
    have = {}
    for q in existing:
        have.setdefault(q["kp"], {}).setdefault(q["type"], 0)
        have[q["kp"]][q["type"]] = have[q["kp"]].get(q["type"], 0) + 1

    by_kp = {}
    for r in records:
        by_kp.setdefault(r["kp"], []).append(r)

    # 素材不足的知识点（安全生产、沟通表达等），用题库里已有的同知识点题目当素材：
    # 这些题本身已带原文依据，扩写时仍在同一个事实范围内。
    for q in existing:
        kp = q["kp"]
        if len(by_kp.get(kp, [])) >= 4:
            continue
        src = q.get("source") or {}
        opts = " ".join(f"{o['key']}.{o['text']}" for o in q.get("options") or [])
        by_kp.setdefault(kp, []).append({
            "doc": src.get("file") or "题库既有题",
            "module": kp,
            "q": q["stem"],
            "a": f"正确答案：{q.get('answer_text') or ''.join(q['answer'])}。{q.get('explanation') or ''}"
                 f" 选项：{opts} 原文依据：{src.get('quote') or ''}",
            "locator": src.get("locator") or "",
            "kp": kp,
        })

    plan = build_batches(by_kp, {k: v for k, v in have.items()})
    total = sum(p["n"] for p in plan)
    print(f"已有 {len(existing)} 题，计划生成约 {total} 题，分 {len(plan)} 批")
    for kp in TARGET:
        print(f"  {kp:15s} 现有 {sum(have.get(kp, {}).values()):3d} → 目标 {TARGET[kp]:3d}"
              f"  素材 {len(by_kp.get(kp, [])):3d}")
    if args.dry_run:
        return

    lock = threading.Lock()
    results, errors = [], []

    def work(p: dict) -> None:
        material = "\n\n".join(
            f"[S{i + 1}] {r['q']}\n{r['a'][:800]}" for i, r in enumerate(p["records"])
        )
        kp_name = {
            "kp-culture": "企业文化与党建引领", "kp-market": "市场与客户服务", "kp-brand": "品牌与产品体系",
            "kp-ai-ict": "政企与算力", "kp-policy-ict": "政企市场与自主集成", "kp-ai": "人工智能与大模型基础",
            "kp-network": "网络与通信技术", "kp-ops": "网络运维与故障处理", "kp-service": "服务规范与现场处置",
            "kp-security": "保密与信息安全", "kp-legal": "法律法规合规", "kp-integrity": "廉洁从业",
            "kp-writing": "公文写作与行文规范", "kp-comm": "沟通表达与项目化运作",
            "kp-safety": "安全生产与现场作业",
        }[p["kp"]]
        mix = {"single": "单选题", "multiple": "多选题", "judge": "判断题"}[p["type"]]
        prompt = PROMPT.format(kp=kp_name, material=material, n=p["n"], mix=f"{mix} {p['n']} 道")
        try:
            raw = call_api([{"role": "user", "content": prompt}])
            items = parse_json_array(raw)
        except Exception as exc:  # noqa: BLE001
            with lock:
                errors.append(str(exc)[:160])
            return
        for it in items:
            if it.get("type") != p["type"]:
                with lock:
                    errors.append(f"{p['kp']} 丢弃：题型与请求不符")
                continue
            err = validate(it, material)
            if err:
                with lock:
                    errors.append(f"{p['kp']} 丢弃：{err}")
                continue
            with lock:
                key = norm(it["stem"])
                if key in due:
                    continue
                due.add(key)
                it["_kp"] = p["kp"]
                it["_records"] = p["records"]
                results.append(it)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(work, plan))

    # 组装为标准题目结构
    out, seq = [], 0
    used_ids = {q["id"] for q in existing}
    for it in results:
        seq += 1
        qid = f"X{seq:03d}"
        while qid in used_ids:
            seq += 1
            qid = f"X{seq:03d}"
        used_ids.add(qid)
        rec = it["_records"][0]
        try:
            src_idx = int(re.sub(r"\D", "", it.get("src", "S1")) or 1) - 1
            rec = it["_records"][min(max(src_idx, 0), len(it["_records"]) - 1)]
        except (ValueError, IndexError):
            pass
        opts = [{"key": o["key"], "text": str(o["text"]).strip()} for o in it["options"]]
        ans = [str(a).upper() for a in it["answer"]]
        if it["type"] == "judge":
            # 题库统一用 T/F 表示判断选项
            ans = ["T"] if ans[0] not in ("B", "F", "错") else ["F"]
            opts = [{"key": "T", "text": "正确"}, {"key": "F", "text": "错误"}]
        out.append({
            "id": qid,
            "type": it["type"],
            "stem": clean_stem(it["stem"]),
            "options": opts,
            "answer": ans,
            "answer_text": "".join(ans) if it["type"] != "judge" else ("正确" if ans[0] == "A" else "错误"),
            "score": 2,
            "difficulty": "medium",
            "kp": it["_kp"],
            "tags": [it["_kp"].replace("kp-", "")],
            "explanation": it["explanation"].strip(),
            "origin": "docs",
            "source": {"file": rec["doc"], "locator": rec.get("locator") or rec["module"],
                       "quote": it["quote"].strip()},
            "verify": {"status": "ai", "note": "AI 依据原文生成，答案已通过格式与摘录校验，待人工复核"},
        })

    # 与历史生成结果合并，重新编号，避免覆盖上一轮的产出
    prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else []
    merged, seen = [], set()
    for q in prev + out:
        key = norm(q["stem"])
        if key in seen:
            continue
        seen.add(key)
        merged.append(q)
    used_ids = {q["id"] for q in json.loads((DATA / "bank.json").read_text(encoding="utf-8"))["questions"]}
    for i, q in enumerate(merged, 1):
        qid = f"X{i:03d}"
        while qid in used_ids:
            i += 1
            qid = f"X{i:03d}"
        used_ids.add(qid)
        q["id"] = qid
    out = merged

    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    from collections import Counter
    print(f"\n本轮新增 {len(merged) - len(prev)} 题，累计 {len(out)} 题 -> {OUT}")
    print("题型：", dict(Counter(q["type"] for q in out)))
    print("知识点：", dict(Counter(q["kp"] for q in out)))
    if errors:
        print(f"丢弃/失败 {len(errors)} 条，示例：")
        for e in errors[:8]:
            print("  -", e)


if __name__ == "__main__":
    main()
