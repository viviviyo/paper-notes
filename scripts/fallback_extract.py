#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fallback_extract.py — 没有 pymupdf 时的纯标准库兜底提取。

为什么需要：主链路 scripts/extract.py 依赖 pymupdf（fitz）。评测镜像不一定装它，
一旦 import 失败，整个 Skill 会连一份交付物都产不出来。这个模块只用标准库：
优先调系统 pdftotext（poppler），其次用 pypdf，都没有就解压 PDF 里的文本流，
最差也交一份「说明缺口」的结果——而不是崩溃。

它不做栏序恢复（那是主链路的活），只保证**有字可读、有页码可回链**。
"""
from __future__ import annotations

import re
import shutil
import subprocess
import zlib
from pathlib import Path

HEAD_NUM = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2})*)\s+([A-Z][^\n]{2,70})$")
HEAD_CAP = re.compile(r"^\s*((?:Abstract|Introduction|Related Work|Method|Methods|"
                      r"Experiments?|Results?|Discussion|Conclusion|References|"
                      r"Background|Evaluation|Limitations)\b[^\n]{0,40})$", re.I)


def _pdftotext(pdf: Path) -> list[str] | None:
    exe = shutil.which("pdftotext")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "-layout", str(pdf), "-"], capture_output=True,
                             text=True, encoding="utf-8", errors="ignore", timeout=120)
        if out.returncode != 0 or not out.stdout.strip():
            return None
        # pdftotext 用 \f 分页
        return [p for p in out.stdout.split("\f")]
    except Exception:
        return None


def _pypdf(pdf: Path) -> list[str] | None:
    try:
        from pypdf import PdfReader  # noqa: WPS433
    except Exception:
        return None
    try:
        return [pg.extract_text() or "" for pg in PdfReader(str(pdf)).pages]
    except Exception:
        return None


def _raw_streams(pdf: Path) -> list[str] | None:
    """最后手段：直接解压 FlateDecode 流，抽 (...) Tj / TJ 里的字符串。"""
    try:
        data = pdf.read_bytes()
    except Exception:
        return None
    chunks: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = m.group(1)
        try:
            raw = zlib.decompress(raw)
        except Exception:
            continue
        parts = re.findall(rb"\((?:\\.|[^()\\])*\)", raw)
        if not parts:
            continue
        text = " ".join(p[1:-1].decode("latin-1", "ignore") for p in parts)
        if text.strip():
            chunks.append(text)
    return chunks or None


def extract(pdf: Path) -> tuple[list[str], str]:
    """返回 (每页文本, 引擎名)。"""
    for fn, name in ((_pdftotext, "pdftotext"), (_pypdf, "pypdf"), (_raw_streams, "raw-streams")):
        pages = fn(pdf)
        if pages and any(p.strip() for p in pages):
            return pages, name
    return [], "none"


def _clean(s: str) -> str:
    s = s.replace("\u00ad", "")
    s = re.sub(r"-\n(?=[a-z])", "", s)          # 断词连字符
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def sections_from_pages(pages: list[str]) -> list[dict]:
    """按「编号 + 标题」或常见章节名切分，锚点用真实页码。"""
    secs: list[dict] = []
    cur = {"heading": "Abstract/前置", "page": 1, "lines": []}
    for pno, raw in enumerate(pages, start=1):
        for line in _clean(raw).split("\n"):
            s = line.strip()
            if not s:
                continue
            m = HEAD_NUM.match(s) or HEAD_CAP.match(s)
            if m and len(s) < 80:
                if cur["lines"]:
                    secs.append(cur)
                title = (m.group(2) if m.re is HEAD_NUM else m.group(1)).strip()
                cur = {"heading": title, "page": pno, "lines": []}
                continue
            cur["lines"].append(s)
    if cur["lines"]:
        secs.append(cur)
    return secs


def build_note(pdf: Path) -> tuple[str, dict]:
    """产出一份带页码锚点的笔记（结构化，但不是主链路那种深度）。"""
    pages, engine = extract(pdf)
    if not pages:
        return "", {"engine": engine, "n_sections": 0, "n_pages": 0,
                    "warning": "无可提取文本：可能是扫描件或加密 PDF，需要 OCR 或人工接管。"}
    secs = sections_from_pages(pages)
    lines = [f"# {pdf.stem} · 结构化笔记（兜底链路）", "",
             f"> 提取引擎：`{engine}`；页数 {len(pages)}。"
             "本文件由无依赖兜底链路生成，栏序未做恢复，长文建议在主链路重跑。", ""]
    for s in secs:
        body = " ".join(s["lines"])[:600]
        lines.append(f"## {s['heading']} ｜ 证据 [§{s['heading']}, p.{s['page']}]")
        lines.append("")
        if body:
            lines.append(f"- {body}")
        else:
            lines.append("- 原文该节无可摘录文本 ｜ 证据 缺失")
        lines.append("")
    return "\n".join(lines), {"engine": engine, "n_sections": len(secs),
                              "n_pages": len(pages), "warning": ""}
