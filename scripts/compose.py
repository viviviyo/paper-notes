#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
compose.py — 把 extract.json 变成两样东西：
  1. <stem>.note.md    结构化笔记骨架（字段固定、每个空位带页码提示）
  2. <stem>.prompt.md  喂给 LLM 的填写协议（含硬约束、字数上限、引用锚点格式）

骨架是「机器可校验」的：小节固定、每行必须带 [§章节, p.N] 锚点，
这样 lint.py 才能做数字溯源与覆盖率检查。

用法：
  python compose.py out/sample_paper.extract.json -o out/
  python compose.py out/*.extract.json -o out/
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

NOTE_SECTIONS = [
    ("一句话结论", "one_liner", "≤120 字。说清「这篇论文解决什么问题、怎么解决、结果如何」，不要写背景。"),
    ("研究问题", "problem", "2–4 条。作者要解决的**具体**问题，避免复述标题。"),
    ("动机与背景", "motivation", "1–3 条。为什么这个问题重要、已有方法差在哪。"),
    ("方法（核心思路）", "method", "3–6 条。按可复现的粒度写；关键机制要写清输入→处理→输出。"),
    ("关键公式", "formulas", "0–3 条。只抄原文出现的公式，并给出每个符号的含义；没有就写「原文未给出显式公式」。"),
    ("实验设置", "setup", "2–4 条。数据集、规模、基线、评价指标、超参来源。"),
    ("主要结果", "results", "2–5 条。必须带原文数字；每条注明对比对象。"),
    ("结论与贡献", "conclusion", "2–4 条。作者主张的贡献，与结果区分开。"),
    ("局限性", "limits", "2–4 条。分「作者承认」与「我推断」两类，推断的必须标明。"),
    ("术语表", "glossary", "≥5 行表格：术语 | 原文定义（可压缩） | 我的理解。"),
    ("图表清单", "figures", "逐条列出原文图表：编号 | 它想说明什么 | 是否支撑正文结论。"),
    ("可复用点与后续问题", "reuse", "2–4 条。哪些做法能搬到我的课题、哪些结论需要复现验证。"),
]

FRONT_KEYS = ["title", "authors", "year", "venue", "pages", "source_file", "tags", "confidence"]


def anchors_for(ex: dict) -> dict[str, str]:
    """给每个 canonical 章节一个默认锚点，供骨架预填。"""
    out = {}
    for s in ex["sections"]:
        out.setdefault(s["canonical"], f"[§{s['heading']}, p.{s['page_start']}]")
    return out


# ---------------------------------------------------------------- 预填草稿
# 骨架不再只留 TODO：先用原文句子填一版「草稿」，带真实锚点。
# 好处是即使模型少做事，交付物也是可读、可核验的；模型在此基础上改写即可。

_SENT_SPLIT = re.compile(r"(?<=[。！？!?])\s*|(?<=[.;；])\s+(?=[A-Z])")
_SKIP_HEAD = ("figure", "table", "fig.", "tab.", "http", "doi", "arxiv", "©", "keywords")


def _sentences(text: str) -> list[str]:
    out: list[str] = []
    for raw in _SENT_SPLIT.split(text or ""):
        s = " ".join((raw or "").split())
        if len(s) < 28 or s.lower().startswith(_SKIP_HEAD):
            continue
        if sum(ch.isdigit() for ch in s) > len(s) * 0.4:  # 表格行、编号行
            continue
        out.append(s)
    return out


def _clip(s: str, n: int) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1].rstrip(",，;；、") + "…"


def draft_items(sec: dict | None, anchor: str, max_items: int = 2,
                max_chars: int = 130, offset: int = 0,
                used: set[str] | None = None,
                missing_label: str = "该节") -> list[str]:
    """从章节正文里摘 1–2 句原文，作为可核验的草稿条目。"""
    sents = [s for s in _sentences((sec or {}).get("text", ""))
             if used is None or s not in used]
    picked = sents[offset:offset + max_items] if sents else []
    if not picked:
        return [f"- 原文未给出「{missing_label}」的可摘录内容 ｜ 证据 {anchor}"]
    if used is not None:
        used.update(picked)
    return [f"- {_clip(s, max_chars)} ｜ 证据 {anchor}" for s in picked]


# 笔记小节 → extract 的 canonical 章节（找不到就直接退回摘要）
SECTION_ALIASES: dict[str, list[str]] = {
    "problem": ["introduction"],
    "motivation": ["related_work", "introduction"],
    "formulas": ["method"],
    "setup": ["experiment"],
    "results": ["experiment"],
    "limits": ["conclusion"],
    "reuse": ["conclusion"],
}

# 同一章节被多个小节复用时的摘句起点，避免各节都摘第一句
SECTION_OFFSET = {"motivation": 1, "results": 1, "reuse": 1, "formulas": 2}


def _clean_heading(h: str) -> str:
    return re.sub(r"^\s*\d+(\.\d+)*\s*", "", h or "").strip() or (h or "Front")



def _acronym_rows(ex: dict) -> list[str]:
    """从全文抽缩写词做术语表底稿：有原文定义就写，没有就留「—」。"""
    body = "\n".join(s.get("text", "") for s in ex["sections"])
    counts: dict[str, int] = {}
    for tok in re.findall(r"\b[A-Z][A-Za-z]{1,5}\b", body):
        if tok.isupper() and 2 <= len(tok) <= 6:
            counts[tok] = counts.get(tok, 0) + 1
    order = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    rows: list[str] = []
    default_anchor = anchors_for(ex).get("abstract", f"[§Front, p.1]")
    for term, _ in order:
        if len(rows) >= 6:
            break
        defn = "—"
        for s in _sentences(body):
            if re.search(rf"\b{re.escape(term)}\b", s):
                defn = _clip(s.replace("|", "/"), 60)
                break
        rows.append(f"| {term} | {defn} | — | {default_anchor} |")
    while len(rows) < 5:
        rows.append(f"| （原文未定义缩写） | — | — | {default_anchor} |")
    return rows



def build_skeleton(ex: dict) -> str:
    m, st = ex["meta"], ex["stats"]
    an = anchors_for(ex)
    fm = [
        "---",
        f"title: {json.dumps(m['title'] or '', ensure_ascii=False)}",
        f"authors: {json.dumps(m['authors'] or '', ensure_ascii=False)}",
        f"year: {json.dumps(str(m.get('year') or ''), ensure_ascii=False)}",
        f"venue: \"\"",
        f"pages: {ex['source']['pages']}",
        f"source_file: {json.dumps(ex['source']['file'], ensure_ascii=False)}",
        "tags: []",
        "confidence: medium",
        "---",
    ]
    out = fm + ["", f"# {m['title'] or '(untitled)'} · 结构化笔记", ""]
    diag = ex.get("diagnostics", {})
    if diag.get("doc_type", "paper") != "paper":
        out += [
            "> ⚠ **文档类型判定：非论文**（未检出论文型章节结构与参考文献）。",
            "> 「方法 / 实验设置 / 主要结果 / 局限性」等小节可能不适用，",
            "> 请把不适用的条目写成「原文无对应内容」，不要硬凑。",
            "",
        ]
    out += [
        "> 本文件由 compose.py 预填草稿：条目取自原文句子并附页码锚点，可直接核验。",
        "> 仍建议按同名 .prompt.md 改写成更精炼的结论；每行结尾必须保留 `[§章节, p.N]` 锚点。",
        "",
    ]
    by_can: dict[str, dict] = {}
    for s in ex["sections"]:
        by_can.setdefault(s["canonical"], s)
    fallback_sec = by_can.get("abstract") or (ex["sections"][0] if ex["sections"] else None)
    used_sentences: set[str] = set()

    for title, key, hint in NOTE_SECTIONS:
        src = by_can.get(key)
        if src is None:
            for al in SECTION_ALIASES.get(key, []):
                if al in by_can:
                    src = by_can[al]
                    break
        if src is None:
            src = fallback_sec
        a = (f"[§{_clean_heading(src['heading'])}, p.{src['page_start']}]"
             if src else an.get("abstract", "[§Front, p.1]"))
        out.append(f"## {title}")
        out.append("")
        if key == "glossary":
            out.append("| 术语 | 原文定义 | 我的理解 | 证据 |")
            out.append("| --- | --- | --- | --- |")
            out.extend(_acronym_rows(ex))
        elif key == "figures":
            caps = ex["captions"][:24]
            for cap in caps:
                txt = _clip(cap.get("text", ""), 90)
                out.append(f"- {cap['label']}（{cap['kind']}, p.{cap['page']}）：{txt} "
                           f"｜ 证据 [§{cap['label']}, p.{cap['page']}]")
            if not caps:
                out.append(f"- 原文无图表 ｜ 证据 {a}")
        elif key == "formulas":
            fl = ex.get("formulas") or []
            if fl:
                for f in fl[:3]:
                    out.append(f"- `{_clip(f.get('text', ''), 100)}` "
                               f"｜ 证据 [§{_clean_heading((src or {}).get('heading', 'Body'))}, "
                               f"p.{f.get('page', 1)}]")
            else:
                out.append(f"- 原文未给出显式编号公式 ｜ 证据 {a}")
        elif key == "one_liner":
            out.extend(draft_items(by_can.get(key) or fallback_sec, a,
                                   max_items=1, max_chars=80,
                                   used=used_sentences,
                                   missing_label=title))
        else:
            out.extend(draft_items(src, a, max_items=2,
                                   offset=SECTION_OFFSET.get(key, 0),
                                   used=used_sentences,
                                   missing_label=title))
        out.append("")
    # 引用信息由提取结果直接给，不需要模型写
    out.append("## 引用信息")
    out.append("")
    refs = ex["references"][:5]
    if refs:
        for r in refs:
            out.append(f"- {r}")
    else:
        out.append("- 未检测到参考文献列表")
    out.append("")
    out.append(f"<!-- stats: sections={st['n_sections']} figures={st['n_figures']} "
               f"tables={st['n_tables']} formulas={st['n_formulas']} refs={st['n_references']} -->")
    return "\n".join(out)


def build_prompt(ex: dict, digest_name: str, note_name: str) -> str:
    st = ex["stats"]
    return f"""# 笔记填写协议（供 LLM 执行）

## 输入
- 全文分节包：`{digest_name}`（已按阅读顺序切好节，每节标注页码）
- 待填骨架：`{note_name}`

## 目标
把骨架里的每个 TODO 替换成有证据的结论。产出必须能被人直接读，也能被程序解析。

## 硬约束（违反任一条即判不合格）
1. **只用原文有的信息。** 原文没写数字就不许出现数字；没写数据集名就写「原文未说明」。
2. **每行末尾必须带锚点**，格式严格为 `[§章节名, p.页码]`，页码取自输入里该节标注的范围。
3. **数字必须能在原文找到**，包括小数、百分比、样本量。不要做单位换算后当成原文数字，换算要写明（例：`0.81 → 81%（由 F1 换算）`）。
4. **区分作者主张与你的推断。** 你推断的内容必须写「（推断）」。
5. 术语表 ≥5 行，且必须来自原文的术语，不许自造。
6. 全文 ≤ 1800 字（中文按字计），超过就要删，不要压缩证据。

## 各节要求
| 小节 | 条数 | 要点 |
| --- | --- | --- |
""" + "\n".join(f"| {t} | — | {h} |" for t, k, h in NOTE_SECTIONS) + f"""

## 自检（提交前跑）
```bash
python scripts/lint.py {note_name} --source {digest_name.replace('.digest.md', '.extract.json')}
```
lint 会检查：结构完整性、锚点覆盖率、数字是否能溯源、字数、TODO 残留。
低于 85 分不要交。

## 原文事实（供你核对，勿直接抄进笔记）
- 页数 {ex['source']['pages']}，检出 {st['n_sections']} 节、图 {st['n_figures']}、表 {st['n_tables']}、公式 {st['n_formulas']}、参考文献 {st['n_references']} 条
- 标题：{ex['meta']['title']}
- 正文基准字号：{ex['meta']['body_font_size']}pt
"""


def compose(json_path: str | Path, outdir: str | Path) -> tuple[Path, Path]:
    json_path = Path(json_path)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    ex = json.loads(json_path.read_text(encoding="utf-8"))
    stem = json_path.name.replace(".extract.json", "")
    note = outdir / f"{stem}.note.md"
    prompt = outdir / f"{stem}.prompt.md"
    # 已经填好的笔记绝不覆盖：重跑管线只更新骨架副本，避免毁掉人工/模型成果
    if note.exists() and "TODO" not in note.read_text(encoding="utf-8", errors="ignore"):
        note = outdir / f"{stem}.note.skeleton.md"
        print(f"  ! {stem}.note.md 已填写，骨架写入 {note.name}（未覆盖）", file=sys.stderr)
    note.write_text(build_skeleton(ex), encoding="utf-8")
    prompt.write_text(build_prompt(ex, f"{stem}.digest.md", note.name), encoding="utf-8")
    return note, prompt


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成笔记骨架 + 填写协议")
    ap.add_argument("extracts", nargs="+")
    ap.add_argument("-o", "--outdir", default=".")
    a = ap.parse_args(argv)
    for p in a.extracts:
        note, prompt = compose(p, a.outdir)
        print(f"✓ {Path(p).name} → {note.name} + {prompt.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
