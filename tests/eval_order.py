#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
eval_order.py — 阅读顺序的客观对比（不依赖人工打分）。

指标：段落级逆序对（inversion）。已知真实顺序（生成样本时的 BODY 顺序），
把两种解析器的输出映射回段落编号，统计有多少对段落的相对顺序被弄反。

  baseline : 只按 (y, x) 排序，即多数"直接抽文本"的做法
  band     : 本 Skill 的水平带算法

用法：python tests/eval_order.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import pymupdf as fitz  # noqa: E402

import extract as E  # noqa: E402
import make_sample_pdf as S  # noqa: E402


def paragraph_keys() -> list[str]:
    """真实顺序下每个正文段落的指纹（前 40 字符）。"""
    keys = []
    for kind, val in S.BODY:
        if kind == "p" and len(val) > 120:
            keys.append(" ".join(val.split())[:40])
    return keys


def baseline_blocks(page) -> list[dict]:
    d = page.get_text("dict")
    blocks = [b for b in d.get("blocks", []) if b.get("type") == 0 and b.get("lines")]
    return sorted(blocks, key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0]))


def order_of(blocks: list[dict], keys: list[str]) -> list[int]:
    seq = []
    for b in blocks:
        t = " ".join(E._line_text(l) for l in b["lines"])
        t = " ".join(t.split())
        for i, k in enumerate(keys):
            if t.startswith(k[:30]) and i not in seq:
                seq.append(i)
                break
    return seq


def inversions(seq: list[int]) -> int:
    return sum(1 for i in range(len(seq)) for j in range(i + 1, len(seq)) if seq[i] > seq[j])


def main() -> int:
    pdf = Path(__file__).parent / "fixtures" / "sample_paper.pdf"
    if not pdf.exists():
        S.build(pdf)
    keys = paragraph_keys()
    doc = fitz.open(pdf)

    print(f"样本：{pdf.name}，{doc.page_count} 页，可识别正文段落 {len(keys)} 个\n")
    print(f"{'页面':<6}{'算法':<10}{'逆序对':<8}{'顺序'}")
    print("-" * 62)
    totals = {"baseline": 0, "band": 0}
    for pno, page in enumerate(doc, start=1):
        for name, blocks in (("baseline", baseline_blocks(page)),
                             ("band", E.order_page_blocks(page))):
            seq = order_of(blocks, keys)
            inv = inversions(seq)
            totals[name] += inv
            if seq:
                print(f"p{pno:<5}{name:<10}{inv:<8}{seq}")
    doc.close()

    b, g = totals["baseline"], totals["band"]
    print("-" * 62)
    print(f"合计逆序对：baseline={b}  band={g}", end="")
    if b:
        print(f"  → 下降 {(b - g) / b:.0%}")
    else:
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
