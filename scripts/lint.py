#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lint.py — 结构化笔记的质检闸门（这是本 Skill 相对「直接让模型总结」的核心差距）。

七项检查：
  C1 结构完整   固定小节是否齐全、是否还有 TODO 残留
  C2 证据锚点   每个结论行是否以 [§章节, p.N] 结尾
  C3 数字溯源   笔记里出现的每个数字能否在原文找到（抗幻觉）
  C4 长度约束   全文与「一句话结论」是否超限
  C5 术语表     ≥5 行且非空
  C6 图表对齐   图表清单条数与提取结果是否一致
  C7 元数据     frontmatter 必填字段

输出 0–100 分；< 85 或存在 F 级问题时退出码为 1，可直接用于 CI / 提交前自检。

用法：
  python lint.py out/sample_paper.note.md --source out/sample_paper.extract.json
  python lint.py out/*.note.md --source out/ --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

REQUIRED = [
    "一句话结论", "研究问题", "动机与背景", "方法（核心思路）", "关键公式",
    "实验设置", "主要结果", "结论与贡献", "局限性", "术语表", "图表清单",
    "可复用点与后续问题",
]
FRONT_REQUIRED = ["title", "pages", "source_file", "confidence"]

ANCHOR_RE = re.compile(r"\[§[^\]\n]{1,80}?,\s*p\.\s*\d+(?:\s*[–-]\s*\d+)?\s*\]\s*$")
ANCHOR_ANY = re.compile(r"\[§[^\]\n]{1,80}?,\s*p\.\s*\d+(?:\s*[–-]\s*\d+)?\s*\]")
NUM_RE = re.compile(r"\d+(?:[.,]\d+)+%?|\d+%|\d{2,}")
TODO_RE = re.compile(r"TODO|待补充|待填写|\[待")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
LIST_MARK = re.compile(r"^\s*(?:[-*+]|\d+[.)、]|（\d+）|\(\d+\))\s*")


# ---------------------------------------------------------------- 解析

def split_front(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    fm_raw = text[3:end]
    body = text[end + 4:]
    try:
        fm = yaml.safe_load(fm_raw) or {}
    except Exception:
        fm = {}
    return (fm if isinstance(fm, dict) else {}), body


def split_sections(body: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    cur = None
    for line in body.splitlines():
        if line.startswith("## "):
            cur = line[3:].strip()
            out.setdefault(cur, [])
        elif cur:
            out[cur].append(line)
    return out


def content_lines(lines: list[str]) -> list[str]:
    """去掉空行、表头分隔、纯 HTML 注释，留下"结论行"。"""
    out = []
    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("<!--") or s.startswith("| ---"):
            continue
        if s.startswith("|") and ("术语" in s or "原文定义" in s):
            continue          # 表头
        out.append(s)
    return out


def norm_num(tok: str) -> str:
    return re.sub(r"[.,]", "", tok).rstrip("%")


def source_numbers(source: dict) -> set[str]:
    blob = []
    for s in source.get("sections", []):
        blob.append(s.get("text") or "")
    for c in source.get("captions", []):
        blob.append(c.get("text") or "")
    for t in source.get("tables", []):
        for row in t.get("rows", []):
            blob.extend(row)
    text = "\n".join(blob)
    return {norm_num(m.group(0)) for m in re.finditer(r"\d+(?:[.,]\d+)*%?", text)}


def count_chars(text: str) -> int:
    """中文字按字计，英文按词计。"""
    cjk = len(CJK_RE.findall(text))
    latin = len(re.findall(r"[A-Za-z][A-Za-z'\-]*", text))
    return cjk + latin


# ---------------------------------------------------------------- 主检

def lint(note_path: str | Path, source: dict, threshold: int = 85) -> dict:
    text = Path(note_path).read_text(encoding="utf-8")
    fm, body = split_front(text)
    secs = split_sections(body)

    issues: list[dict] = []
    score = 100.0

    def add(level: str, code: str, msg: str, penalty: float):
        nonlocal score
        issues.append({"level": level, "code": code, "msg": msg})
        score -= penalty

    # C7 元数据
    for k in FRONT_REQUIRED:
        if not str(fm.get(k, "")).strip():
            add("F", "C7", f"frontmatter 缺少 `{k}`", 4)
    conf = str(fm.get("confidence", "")).strip().lower()
    if conf and conf not in ("high", "medium", "low"):
        add("W", "C7", f"confidence 取值应为 high/medium/low，当前 `{conf}`", 1)

    # C1 结构
    missing = [s for s in REQUIRED if s not in secs]
    for s in missing:
        add("F", "C1", f"缺少小节「{s}」", 6)

    todo_hits = [s for s in REQUIRED if s in secs for ln in content_lines(secs[s]) if TODO_RE.search(ln)]
    for s in todo_hits:
        add("F", "C1", f"「{s}」仍有未填写内容（TODO）", 5)

    # C2 锚点覆盖
    total = anchor_ok = 0
    uncovered: list[str] = []
    for s in REQUIRED:
        if s not in secs or s in ("术语表", "图表清单"):
            continue
        for ln in content_lines(secs[s]):
            total += 1
            if ANCHOR_RE.search(ln):
                anchor_ok += 1
            elif TODO_RE.search(ln):
                pass
            else:
                uncovered.append(ln[:60])
    if total:
        cov = anchor_ok / total
        if cov < 1.0:
            add("W" if cov >= 0.9 else "F", "C2",
                f"证据锚点覆盖 {cov:.0%}（{anchor_ok}/{total}），未覆盖示例：{uncovered[:3]}",
                round((1 - cov) * 25, 1))

    # C3 数字溯源
    src_nums = source_numbers(source)
    bad_nums: list[tuple[str, str]] = []
    for s in REQUIRED:
        if s == "引用信息":
            continue
        for ln in content_lines(secs.get(s, [])):
            if "换算" in ln:
                continue
            clean = ANCHOR_ANY.sub("", ln)
            clean = LIST_MARK.sub("", clean)
            for m in NUM_RE.finditer(clean):
                tok = m.group(0)
                if norm_num(tok) not in src_nums:
                    bad_nums.append((s, tok))
    if bad_nums:
        uniq = sorted({t for _, t in bad_nums})
        add("F", "C3",
            f"{len(bad_nums)} 个数字无法在原文定位（疑似幻觉）：{uniq[:8]}",
            min(24, 4 * len(uniq)))

    # C4 长度
    n_char = count_chars(ANCHOR_ANY.sub("", body))
    if n_char > 1800:
        add("W", "C4", f"全文 {n_char} 字，超出 1800 字上限", 10)
    one = " ".join(content_lines(secs.get("一句话结论", [])))
    n_one = count_chars(ANCHOR_ANY.sub("", one))
    if n_one > 120:
        add("W", "C4", f"「一句话结论」{n_one} 字，建议 ≤120", 3)

    # C5 术语表
    gl = [ln for ln in content_lines(secs.get("术语表", []))
          if ln.startswith("|") and not TODO_RE.search(ln)]
    if len(gl) < 5:
        add("F", "C5", f"术语表仅 {len(gl)} 行，要求 ≥5 行", 8)

    # C6 图表对齐
    st = source.get("stats", {})
    fig_decl = st.get("n_figures", 0) + st.get("n_tables", 0)
    fig_listed = len([ln for ln in content_lines(secs.get("图表清单", []))
                      if ln.startswith("-") and not TODO_RE.search(ln)])
    if fig_decl and fig_listed < fig_decl:
        add("W", "C6", f"原文有 {fig_decl} 个图表，清单只列了 {fig_listed} 条", 4)

    score = max(0.0, min(100.0, score))
    fatals = [i for i in issues if i["level"] == "F"]
    return {
        "note": Path(note_path).name,
        "score": round(score, 1),
        "passed": score >= threshold and not fatals,
        "stats": {"chars": n_char, "anchor_coverage": round(anchor_ok / total, 3) if total else 1.0,
                  "sections": len(secs), "unsupported_numbers": len(bad_nums)},
        "issues": issues,
    }


def render(rep: dict) -> str:
    icon = "✓" if rep["passed"] else "✗"
    lines = [f"{icon} {rep['note']}  得分 {rep['score']}/100  "
             f"（字 {rep['stats']['chars']}，锚点覆盖 {rep['stats']['anchor_coverage']:.0%}，"
             f"未溯源数字 {rep['stats']['unsupported_numbers']}）"]
    for i in rep["issues"]:
        lines.append(f"  [{'F' if i['level'] == 'F' else 'W'}] {i['code']} {i['msg']}")
    if rep["passed"]:
        lines.append("  → 可提交")
    else:
        lines.append("  → 未通过，修完上面的 F 级问题再交")
    return "\n".join(lines)


def load_source(arg: str) -> dict:
    p = Path(arg)
    if p.is_dir():
        cands = sorted(p.glob("*.extract.json"))
        if not cands:
            raise SystemExit(f"✗ 目录 {p} 下没有 *.extract.json")
        return json.loads(cands[0].read_text(encoding="utf-8"))
    return json.loads(p.read_text(encoding="utf-8"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="结构化笔记质检")
    ap.add_argument("notes", nargs="+")
    ap.add_argument("--source", required=True, help="*.extract.json 或包含它的目录")
    ap.add_argument("--threshold", type=int, default=85)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    src = load_source(a.source)
    reports, ok = [], True
    for n in a.notes:
        rep = lint(n, src, a.threshold)
        reports.append(rep)
        ok = ok and rep["passed"]
        if not a.json:
            print(render(rep))
    if a.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
