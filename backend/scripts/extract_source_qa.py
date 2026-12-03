"""把「考试资料」里的问答型文档抽成结构化素材，供批量出题使用。

产出 data/source_qa.json：
  [{"doc": "...docx", "module": "二、市场条线", "q": "...", "a": "...", "locator": "P123"}]

用法：python backend/scripts/extract_source_qa.py
"""
import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]          # …/转正考试
DOC_DIR = ROOT / "考试资料"
OUT = Path(__file__).resolve().parent.parent / "app" / "data" / "source_qa.json"

SKIP_PREFIX = ("PPT页码", "图片 ", "新图", "⚠", "【", "（一）", "（二）", "（三）", "（四）", "整理说明", "本文按")
MODULE_RE = re.compile(r"^[一二三四五六七八九十]+、")
STOP_MODULE = "十一、"


def read_docx(path: Path) -> list:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    xml = xml.replace("</w:p>", "\n")
    text = re.sub(r"<[^>]+>", "", xml)
    text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&").replace("&quot;", '"')
    return [line.strip() for line in text.split("\n") if line.strip()]


def parse_qa(path: Path) -> list:
    lines = read_docx(path)
    records, module, cur = [], "", None
    for line in lines:
        if MODULE_RE.match(line):
            if line.startswith(STOP_MODULE):
                break
            module = line
            cur = None
            continue
        if line.startswith(SKIP_PREFIX):
            if cur is not None and line.startswith("PPT页码"):
                loc = line.replace("PPT页码：", "").replace("⚠️", "").strip()
                if loc and not re.search(r"不确定|无", loc):
                    cur["locator"] = loc
            continue
        if line.endswith("？") or line.endswith("?"):
            cur = {"doc": path.name, "module": module, "q": line, "a": "", "locator": ""}
            records.append(cur)
            continue
        if cur is not None:
            body = line.replace("参考答案（以旧文档为主）：", "").replace("参考答案：", "")
            cur["a"] = (cur["a"] + "\n" + body).strip()
    return [r for r in records if len(r["a"]) >= 12]


def plain_doc(path: Path) -> list:
    """非问答结构的资料：按「（一）小节」切块，整段作为素材。"""
    lines = read_docx(path)
    blocks, head, buf = [], "", []
    for line in lines:
        if re.match(r"^（[一二三四五六七八九十]+）", line):
            if buf:
                blocks.append((head, "\n".join(buf)))
            head, buf = line, []
        else:
            buf.append(line)
    if buf:
        blocks.append((head, "\n".join(buf)))
    return [
        {"doc": path.name, "module": head or path.stem, "q": head or path.stem,
         "a": body, "locator": ""}
        for head, body in blocks if len(body) >= 30
    ]


def split_long(records: list, limit: int = 900) -> list:
    """超长素材按段落切成多块，避免一次塞给模型太多内容。"""
    out = []
    for r in records:
        body = r["a"]
        if len(body) <= limit:
            out.append(r)
            continue
        paras = [p for p in body.split("\n") if p.strip()]
        buf, idx = "", 0
        for p in paras:
            if buf and len(buf) + len(p) > limit:
                item = dict(r, a=buf.strip(), locator=(r["locator"] + f"·{idx}" if r["locator"] else f"块{idx + 1}"))
                out.append(item)
                buf, idx = "", idx + 1
            buf += p + "\n"
        if buf.strip():
            out.append(dict(r, a=buf.strip(),
                            locator=(r["locator"] + f"·{idx}" if r["locator"] else f"块{idx + 1}")))
    return out


def main() -> None:
    srcs = []
    qa_doc = DOC_DIR / "移动各条线知识点问题清单.docx"
    if qa_doc.exists():
        srcs += parse_qa(qa_doc)
    for name in ("企业文化与党建引领.docx", "政企部分.docx", "网络部分.docx",
                 "培训考点0807(纯文字).docx", "一班复习资料(1).docx",
                 "业务类：基于客户满意的服务运营体系.docx"):
        p = DOC_DIR / name
        if p.exists():
            srcs += [r for r in plain_doc(p) if len(r["a"]) >= 40]
    srcs = split_long(srcs)

    OUT.write_text(json.dumps(srcs, ensure_ascii=False, indent=1), encoding="utf-8")
    by_mod = {}
    for r in srcs:
        by_mod.setdefault(r["module"], []).append(r)
    print(f"素材合计 {len(srcs)} 条 -> {OUT}")
    for mod, items in by_mod.items():
        print(f"  {mod[:26]:28s} {len(items):3d} 条，平均 {sum(len(i['a']) for i in items)//len(items)} 字")


if __name__ == "__main__":
    main()
