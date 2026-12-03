#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pipeline.py — 一条命令跑完「PDF → 骨架 → 质检」的机械部分。

  python pipeline.py paper.pdf -o out/            # 提取 + 生成骨架与协议
  python pipeline.py paper.pdf -o out/ --note out/paper.note.md   # 顺手质检
  python pipeline.py papers/ -o out/ --recursive --json           # 批量 + 机器可读

模型负责的那一步（读 digest、填骨架）不在本脚本内 —— 这是刻意设计：
机械部分确定性可复现，语义部分交给模型，边界清晰，出错好定位。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import compose  # noqa: E402
import extract  # noqa: E402
import lint as lintmod  # noqa: E402


def run_one(pdf: Path, outdir: Path, note: Path | None = None,
            allow_empty: bool = False) -> dict:
    ex = extract.process_one(pdf, outdir, allow_empty=allow_empty)
    stem = pdf.stem
    note_path, prompt_path = compose.compose(outdir / f"{stem}.extract.json", outdir)
    rec = {
        "pdf": pdf.name,
        "extract": str(outdir / f"{stem}.extract.json"),
        "digest": str(outdir / f"{stem}.digest.md"),
        "note_skeleton": str(note_path),
        "prompt": str(prompt_path),
        "stats": ex["stats"],
        "text_coverage": ex["diagnostics"].get("text_coverage", 1.0),
        "warnings": ex["diagnostics"].get("warnings", []),
    }
    if note and note.exists():
        rep = lintmod.lint(note, ex)
        rec["lint"] = rep
    return rec


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="PDF → 结构化笔记（机械部分）")
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("-o", "--outdir", default="notes_out")
    ap.add_argument("--recursive", action="store_true")
    ap.add_argument("--note", help="填好的 note.md，给了就顺手质检")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--allow-empty", action="store_true",
                    help="扫描件不报错，照常生成空骨架（笔记将没有证据）")
    a = ap.parse_args(argv)

    outdir = Path(a.outdir)
    files = extract.collect_inputs(a.inputs, a.recursive)
    if not files:
        print("✗ 没找到 PDF", file=sys.stderr)
        return 2

    recs, failed = [], 0
    for f in files:
        try:
            recs.append(run_one(f, outdir, Path(a.note) if a.note else None, a.allow_empty))
        except extract.NoTextLayerError as e:
            # 批量跑时一个扫描件不该拖垮整批：跳过它、报清楚原因，最后用退出码汇总。
            failed += 1
            print(f"✗ {e}", file=sys.stderr)
            print(e.advice(), file=sys.stderr)
    if a.json:
        print(json.dumps(recs, ensure_ascii=False, indent=2))
        return 1 if failed else 0

    for r in recs:
        print(f"✓ {r['pdf']}")
        print(f"   digest   {r['digest']}")
        print(f"   骨架     {r['note_skeleton']}")
        print(f"   协议     {r['prompt']}")
        for w in r.get("warnings", []):
            print(f"   ⚠ {w}")
        if "lint" in r:
            print(lintmod.render(r["lint"]))
    print("\n下一步：把 digest + 协议交给模型填骨架，然后")
    print(f"  python scripts/lint.py {outdir}/<stem>.note.md --source {outdir}/<stem>.extract.json")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
