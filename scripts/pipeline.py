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


def run_one(pdf: Path, outdir: Path, note: Path | None = None) -> dict:
    ex = extract.process_one(pdf, outdir)
    stem = pdf.stem
    note_path, prompt_path = compose.compose(outdir / f"{stem}.extract.json", outdir)
    rec = {
        "pdf": pdf.name,
        "extract": str(outdir / f"{stem}.extract.json"),
        "digest": str(outdir / f"{stem}.digest.md"),
        "note_skeleton": str(note_path),
        "prompt": str(prompt_path),
        "stats": ex["stats"],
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
    a = ap.parse_args(argv)

    outdir = Path(a.outdir)
    files = extract.collect_inputs(a.inputs, a.recursive)
    if not files:
        print("✗ 没找到 PDF", file=sys.stderr)
        return 2

    recs = [run_one(f, outdir, Path(a.note) if a.note else None) for f in files]
    if a.json:
        print(json.dumps(recs, ensure_ascii=False, indent=2))
        return 0

    for r in recs:
        print(f"✓ {r['pdf']}")
        print(f"   digest   {r['digest']}")
        print(f"   骨架     {r['note_skeleton']}")
        print(f"   协议     {r['prompt']}")
        if "lint" in r:
            print(lintmod.render(r["lint"]))
    print("\n下一步：把 digest + 协议交给模型填骨架，然后")
    print(f"  python scripts/lint.py {outdir}/<stem>.note.md --source {outdir}/<stem>.extract.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
