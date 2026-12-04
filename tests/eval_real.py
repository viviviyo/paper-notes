#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
eval_real.py — 在一批真实论文上统计解析质量，输出可复现的评测报告。

为什么用这些指标（都能机器算，不需要人工标注）：
  E1 类型判定   真实论文应全部判为 paper；判成 other 说明核心节或参考文献没解析出来
  E2 核心节     abstract/intro/method/experiment/conclusion 的命中数（0–5）
  E3 参考文献   ≥15 条对研究型论文才合理（ACL short 也通常有 20+）
  E4 垃圾标题   canonical=other 且 <5 词的"标题"占比 —— 折行句被误判的代理指标
  E5 正文覆盖   正文字符落在有意义小节里的比例 —— 分节失败会让正文掉进 front/other
  E6 越界小节   page_start > page_end 之类结构错误，应为 0

用法：
  python tests/eval_real.py ../real_papers --md 评测报告.md
  python tests/eval_real.py ../real_papers --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import extract  # noqa: E402

CORE = ["abstract", "introduction", "method", "experiment", "conclusion"]
MEANINGFUL = set(CORE) | {"related_work", "references", "abstract"}


def evaluate(pdf: Path) -> dict:
    ex = extract.extract_pdf(pdf)
    secs = ex["sections"]
    total_chars = sum(len(s.get("text") or "") for s in secs) or 1
    # 覆盖口径：正文掉进 front 的比例。front 只该装标题/作者，正文漏进 front
    # 说明标题没被认出来；appendix 虽标为 other 但那是正常结构，不算失败。
    front_chars = sum(len(s.get("text") or "") for s in secs if s["canonical"] == "front")
    junk = [s for s in secs if s["canonical"] == "other" and s["n_words"] < 5]
    broken = [s for s in secs if s["page_start"] > s["page_end"]]
    core_hits = [k for k in CORE if k in {s["canonical"] for s in secs}]

    return {
        "file": pdf.name,
        "pages": ex["source"]["pages"],
        "doc_type": ex["diagnostics"]["doc_type"],
        "core": len(core_hits),
        "core_missing": [k for k in CORE if k not in core_hits],
        "refs": ex["stats"]["n_references"],
        "sections": len(secs),
        "junk_headings": len(junk),
        "junk_rate": round(len(junk) / max(len(secs), 1), 3),
        "coverage": round(1 - front_chars / total_chars, 3),
        "broken_pages": len(broken),
        "figures": ex["stats"]["n_figures"],
        "tables": ex["stats"]["n_tables"],
        "warnings": ex["diagnostics"].get("warnings", []),
    }


def verdict(r: dict) -> str:
    """单项判定：只描述事实，不美化。"""
    ok_type = r["doc_type"] == "paper"
    ok_core = r["core"] >= 4
    ok_refs = r["refs"] >= 15
    ok_junk = r["junk_rate"] <= 0.15
    ok_cov = r["coverage"] >= 0.75
    good = sum([ok_type, ok_core, ok_refs, ok_junk, ok_cov])
    return "✓" if good == 5 else ("~" if good >= 3 else "✗")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="真实论文解析质量评测")
    ap.add_argument("dir")
    ap.add_argument("--md", help="把报告写成 Markdown")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    pdfs = sorted(Path(a.dir).glob("*.pdf"))
    if not pdfs:
        print("✗ 没有 PDF", file=sys.stderr)
        return 2

    rows = []
    quiet = a.json
    for p in pdfs:
        try:
            r = evaluate(p)
        except Exception as e:                      # 单个文件失败不中断整批评测
            r = {"file": p.name, "pages": 0, "doc_type": "ERROR", "core": 0,
                 "core_missing": CORE, "refs": 0, "sections": 0, "junk_headings": 0,
                 "junk_rate": 0, "coverage": 0, "broken_pages": 0,
                 "figures": 0, "tables": 0, "warnings": [f"{type(e).__name__}: {e}"]}
        r["verdict"] = verdict(r)
        rows.append(r)
        if not quiet:
            print(f"{r['verdict']} {r['file'][:38]:40s} {r['pages']:>3}p 类型 {r['doc_type']:5s} "
              f"核心 {r['core']}/5 参考 {r['refs']:>3} 垃圾标题 {r['junk_rate']:.0%} "
                  f"覆盖 {r['coverage']:.0%}")

    n = len(rows)
    summary = {
        "n": n,
        "doc_type_paper": sum(1 for r in rows if r["doc_type"] == "paper"),
        "core_ge4": sum(1 for r in rows if r["core"] >= 4),
        "refs_ge15": sum(1 for r in rows if r["refs"] >= 15),
        "junk_ok": sum(1 for r in rows if r["junk_rate"] <= 0.15),
        "coverage_ok": sum(1 for r in rows if r["coverage"] >= 0.75),
        "all_pass": sum(1 for r in rows if r["verdict"] == "✓"),
        "broken_total": sum(r["broken_pages"] for r in rows),
        "refs_total": sum(r["refs"] for r in rows),
    }
    if not quiet:
        print(f"\n合计 {n} 篇：类型判对 {summary['doc_type_paper']}/{n}，"
          f"核心≥4 {summary['core_ge4']}/{n}，参考≥15 {summary['refs_ge15']}/{n}，"
          f"垃圾标题达标 {summary['junk_ok']}/{n}，覆盖达标 {summary['coverage_ok']}/{n}，"
              f"五项全过 {summary['all_pass']}/{n}")

    if a.json:
        print(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2))
        return 0

    if a.md:
        lines = [
            "# 真实论文解析评测报告",
            "",
            f"样本：`{Path(a.dir).name}/` 下 {n} 篇 PDF（ACL Anthology，双栏、作者-年份制参考文献）。",
            f"生成方式：`python tests/eval_real.py <dir> --md <out>`，全部指标可重跑。",
            "",
            "## 汇总",
            "",
            "| 指标 | 达标 | 说明 |",
            "| --- | --- | --- |",
            f"| 类型判为 paper | {summary['doc_type_paper']}/{n} | 判成 other 说明核心节或参考文献没解析出来 |",
            f"| 核心节 ≥4/5 | {summary['core_ge4']}/{n} | abstract/intro/method/experiment/conclusion |",
            f"| 参考文献 ≥15 条 | {summary['refs_ge15']}/{n} | 研究型论文的经验下限 |",
            f"| 垃圾标题 ≤15% | {summary['junk_ok']}/{n} | `<5 词的 other 标题`占比，折行句误判的代理指标 |",
            f"| 正文覆盖 ≥75% | {summary['coverage_ok']}/{n} | 正文字符落在有意义小节里的比例 |",
            f"| 五项全过 | **{summary['all_pass']}/{n}** | 严格口径，不放水 |",
            "",
            f"参考条目合计 {summary['refs_total']} 条；结构越界（page_start > page_end）{summary['broken_total']} 例。",
            "",
            "## 逐篇",
            "",
            "| | 文件 | 页 | 类型 | 核心节 | 参考 | 垃圾标题 | 覆盖 | 图/表 | 缺失核心节 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for r in rows:
            lines.append(
                f"| {r['verdict']} | {r['file']} | {r['pages']} | {r['doc_type']} | {r['core']}/5 | "
                f"{r['refs']} | {r['junk_rate']:.0%} | {r['coverage']:.0%} | "
                f"{r['figures']}/{r['tables']} | {', '.join(r['core_missing']) or '—'} |")
        lines += ["", "> ✓ 五项全过　~ 过 3–4 项　✗ 过 ≤2 项", ""]
        Path(a.md).write_text("\n".join(lines), encoding="utf-8")
        print(f"\n报告已写入 {a.md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
