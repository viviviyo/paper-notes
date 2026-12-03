#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_case.py — 平台评测入口：/input → /app/output/result.json

  python scripts/run_case.py                       # 默认 /input /app/output
  python scripts/run_case.py --input ./case --out ./out --work ./work

为什么需要这个脚本：
评测方（Harbor）把 Skill 装到 /skills/weekly-skill，然后在每个固定案例上跑一次。
案例的输入是 /input/case.json + /input/task.md + 真实 PDF，验收入口是
/app/output/result.json —— 里面必须带 case_id 和 output_contract 要求的每个字段。
模型自己记得住这些约定是运气，脚本记住才是确定性。

本脚本只做机械部分，且**不依赖模型**：即使模型一次都没调用，也能产出一份
带章节结构、页码锚点和自检结论的可用笔记，状态如实标注。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

# 主链路依赖 pymupdf；评测镜像不保证有。缺了就退到标准库兜底链路，
# 而不是在 import 阶段崩掉——交白卷比交降级产物严重得多。
try:
    import compose  # noqa: E402,F401
    import extract  # noqa: E402
    import lint as lintmod  # noqa: E402
    import pipeline  # noqa: E402
    _MAIN_IMPORT_ERROR = ""
except Exception as _e:  # pragma: no cover
    compose = extract = lintmod = pipeline = None
    _MAIN_IMPORT_ERROR = f"{type(_e).__name__}: {_e}"

import fallback_extract  # noqa: E402

# output_contract 的键名各家写法不一，先按别名归位；归不上的字段单独记账，不静默丢弃。
CONTRACT_ALIASES: dict[str, tuple[str, ...]] = {
    "case_id": ("case_id", "caseid", "sample_id", "id", "case"),
    "note_markdown": ("note", "notes", "note_markdown", "markdown", "note_md",
                      "final_note", "output", "result_text", "text"),
    "sections": ("sections", "section_notes", "chapter_notes", "structured_notes",
                 "outline", "structure"),
    "key_findings": ("key_points", "findings", "takeaways", "key_findings",
                     "main_findings", "insights"),
    "sources": ("sources", "evidence", "anchors", "citations", "references",
                "evidence_links"),
    "uncertainty": ("uncertainty", "uncertainties", "limitations", "open_questions",
                    "unknowns"),
    "change_records": ("change_records", "changes", "revision_log", "edit_log"),
    "summary": ("summary", "abstract", "one_line", "tldr", "conclusion",
                "one_sentence"),
    "status": ("status", "run_status", "state"),
}


def _read_json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {"value": d}
    except Exception:
        return {}


def _case_meta(indir: Path) -> tuple[str, dict, str]:
    """返回 (case_id, output_contract, task_text)。字段名各家不一，逐个兜底。"""
    case = {}
    for name in ("case.json", "input.json", "task.json"):
        p = indir / name
        if p.exists():
            case = _read_json(p)
            break
    case_id = str(
        case.get("case_id") or case.get("caseId") or case.get("id")
        or case.get("sample_id") or case.get("key") or indir.name or "case-unknown"
    )
    contract = case.get("output_contract") or case.get("outputContract") or {}
    if isinstance(contract, list):
        contract = {str(k): "" for k in contract}
    if not isinstance(contract, dict):
        contract = {}
    task = ""
    for name in ("task.md", "TASK.md", "prompt.md", "README.md"):
        p = indir / name
        if p.exists():
            task = p.read_text(encoding="utf-8", errors="ignore")
            break
    if not task:
        task = str(case.get("task") or case.get("instruction") or "")
    return case_id, contract, task


def _find_inputs(indir: Path) -> list[Path]:
    pdfs = sorted(p for p in indir.rglob("*") if p.suffix.lower() == ".pdf")
    return pdfs


def _parse_note(text: str) -> tuple[list[dict], list[dict]]:
    """从 markdown 笔记里抽出章节与「- 论点 ｜ 证据 锚点」条目，作为结构化视图。"""
    sections: list[dict] = []
    sources: list[dict] = []
    cur = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("## "):
            head = s[3:].strip()
            anchor = ""
            if "｜ 证据" in head:      # 小标题自带锚点（兜底链路就是这种写法）
                head, _, anchor = head.partition("｜ 证据")
                head, anchor = head.strip(), anchor.strip()
            cur = {"heading": head, "anchor": anchor, "points": []}
            sections.append(cur)
            continue
        if cur is None:
            continue
        if s.startswith("- "):
            body = s[2:]
            claim, _, ev = body.partition("｜ 证据")
            anchor = ev.strip() if ev else cur.get("anchor", "")
            cur["points"].append(claim.strip())
            if anchor:
                if not cur["anchor"]:
                    cur["anchor"] = anchor
                sources.append({"claim": claim.strip(), "locator": anchor})
    return sections, sources


def _fill_contract(contract: dict, canon: dict, filled: dict) -> dict:
    """把 output_contract 的每个键都填上；填不上的写进 filled['_unmapped']，绝不假装有值。"""
    out: dict = {}
    unmapped: list[str] = []
    for key in contract:
        k = str(key)
        low = k.lower()
        val = None
        for ck, aliases in CONTRACT_ALIASES.items():
            if low == ck or low in aliases:
                val = canon.get(ck)
                break
        if val is None:
            # 二级兜底：键名里含关键词也算命中
            for ck, aliases in CONTRACT_ALIASES.items():
                if any(a in low for a in aliases) or ck in low:
                    val = canon.get(ck)
                    break
        if val is None or val == "":
            unmapped.append(k)
            val = None
        out[k] = val
    filled["_unmapped"] = unmapped
    return out


def run(indir: Path, outdir: Path, workdir: Path) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    workdir.mkdir(parents=True, exist_ok=True)
    case_id, contract, task = _case_meta(indir)

    pdfs = _find_inputs(indir)
    notes: list[str] = []
    all_sections: list[dict] = []
    all_sources: list[dict] = []
    uncertainty: list[str] = []
    artifacts: list[str] = []
    lints: list[dict] = []
    status = "ok"

    if not pdfs:
        status = "failed"
        uncertainty.append("未在输入目录找到 PDF；请把论文 PDF 放到 /input 下重跑。")

    for pdf in pdfs:
        rec = None
        if pipeline is not None:
            try:
                rec = pipeline.run_one(pdf, workdir, allow_empty=True)
            except extract.NoTextLayerError as e:  # 扫描件：不编造内容，如实降级
                status = "partial"
                uncertainty.append(f"{pdf.name}：{e}。{e.advice()}")
                continue
            except Exception as e:  # 主链路任何异常都不许让整单失败
                status = "partial"
                uncertainty.append(f"{pdf.name}：主链路异常（{type(e).__name__}: {e}），改走兜底链路。")

        if rec is None:
            text, meta = fallback_extract.build_note(pdf)
            if not text:
                status = "failed"
                uncertainty.append(f"{pdf.name}：{meta['warning']}")
                continue
            status = "partial"
            uncertainty.append(
                f"{pdf.name}：主链路不可用（{_MAIN_IMPORT_ERROR or '提取失败'}），"
                f"已用 {meta['engine']} 兜底提取 {meta['n_pages']} 页；"
                "栏序未恢复，长文建议在装好 pymupdf 的环境重跑。")
            target = outdir / "notes" / f"{pdf.stem}.note.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            notes.append(text)
            artifacts.append(str(target.relative_to(outdir)).replace("\\", "/"))
            secs, srcs = _parse_note(text)
            all_sections.extend(secs)
            all_sources.extend(srcs)
            continue

        if rec["text_coverage"] < 0.5:
            status = "partial"
            uncertainty.append(
                f"{pdf.name}：可提取文本覆盖率仅 {rec['text_coverage']:.0%}，"
                "疑似扫描件或双栏错序，笔记内容可能有缺口。")
        for w in rec.get("warnings", []):
            uncertainty.append(f"{pdf.name}：{w}")

        note_path = Path(rec["note_skeleton"])
        text = note_path.read_text(encoding="utf-8")
        notes.append(text)
        target = outdir / "notes" / note_path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        artifacts.append(str(target.relative_to(outdir)).replace("\\", "/"))
        arts = [Path(rec["digest"]), Path(rec["extract"]), Path(rec["prompt"])]
        for a in arts:
            if a.exists():
                d = outdir / "debug" / a.name
                d.parent.mkdir(parents=True, exist_ok=True)
                d.write_text(a.read_text(encoding="utf-8", errors="ignore"), encoding="utf-8")
                artifacts.append(str(d.relative_to(outdir)).replace("\\", "/"))

        secs, srcs = _parse_note(text)
        all_sections.extend(secs)
        all_sources.extend(srcs)
        try:
            lints.append({"file": note_path.name,
                          "score": lintmod.lint(note_path,
                                                json.loads(Path(rec["extract"]).read_text(encoding="utf-8")))["score"]})
        except Exception as e:  # 自检失败不拖垮交付
            uncertainty.append(f"{pdf.name}：自检未完成（{e}）。")

    note_md = "\n\n---\n\n".join(notes).strip()
    conclusion = ""
    lines = note_md.splitlines()
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("#") and ("一句话结论" in s or "核心结论" in s):
            for nxt in lines[i + 1:i + 6]:          # 标题下面的第一行实质内容
                t = nxt.strip().lstrip("-*").strip()
                if t and not t.startswith("#"):
                    conclusion = t.split("｜ 证据")[0].strip()
                    break
            break

    canon = {
        "case_id": case_id,
        "note_markdown": note_md,
        "sections": all_sections,
        "key_findings": [p for s in all_sections for p in s["points"]][:40],
        "sources": all_sources,
        "uncertainty": uncertainty,
        "change_records": [],
        "summary": conclusion or (all_sections[0]["points"][0] if all_sections and all_sections[0]["points"] else ""),
        "status": status,
    }

    filled: dict = {}
    contract_vals = _fill_contract(contract, canon, filled)
    unmapped = filled.get("_unmapped", [])
    if unmapped:
        uncertainty.append(
            "output_contract 中以下字段未能由脚本确定性填充，需模型按 task.md 补齐："
            + "、".join(unmapped))

    result = {
        "case_id": case_id,
        "status": status,
        "task_excerpt": task[:600],
        "note_markdown": note_md,
        "sections": all_sections,
        "key_findings": canon["key_findings"],
        "summary": canon["summary"],
        "sources": all_sources,
        "uncertainty": uncertainty,
        "change_records": [],
        "self_check": {
            "lint": lints,
            "anchor_coverage": round(
                sum(1 for s in all_sections if s["anchor"]) / max(1, len(all_sections)), 3),
            "sections_with_anchor": sum(1 for s in all_sections if s["anchor"]),
            "sections_total": len(all_sections),
        },
        "artifacts": artifacts,
        "field_provenance": {
            "script_filled": [k for k in contract if contract_vals.get(k) is not None],
            "needs_model": unmapped,
        },
    }
    result.update({k: v for k, v in contract_vals.items() if v is not None})
    # 核心字段以脚本计算值为准，契约里同名但为空的键不得覆盖
    result["case_id"] = case_id
    result["status"] = status
    if contract_vals:
        result["output_contract_echo"] = list(contract.keys())

    rp = outdir / "result.json"
    rp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (outdir / "note.md").write_text(note_md or "（无可用笔记）", encoding="utf-8")
    return result


#: 平台验收侧实际扫描的输出根（见 verifier 日志 candidate_roots）。
#: 各家 harness 拼法不一致，所以不一概而论地"选一个"：优先写 `/app/outputs`，
#: 再把同一份交付物镜像到其余候选根，避免"写对了但没人收"。
#: 题面 Runtime contract 规定的输出根是 `/app/output`（单数），排第一。
#: `/app/outputs`、`/workspace/outputs` 是 verifier 收集提交包的 ingress 根，作降级用。
OUTPUT_ROOTS = ("/app/output", "/app/outputs", "/workspace/outputs")

#: 输入可能被放在哪。verifier 的 candidate_roots 里**没有** /input，
#: 说明这条路不能写死——必须运行时探测。
INPUT_ROOTS = ("/input", "/app/input", "/app/work", "/app/data", "/workspace/input",
               "/workspace", "/mnt/data", "/data", "/app", ".")


def _writable_dir(p: Path) -> bool:
    # 只在父目录已存在时才算候选：避免在 Windows 上把 /app 解析成 C://app 乱建目录
    if not p.parent.is_dir():
        return False
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def pick_output_root(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit)
    for cand in OUTPUT_ROOTS:
        p = Path(cand)
        if _writable_dir(p):
            return p
    fb = Path("outputs")
    fb.mkdir(parents=True, exist_ok=True)
    return fb


def discover_input(explicit: str | None = None) -> tuple[Path, str]:
    """先找 case.json / task.md 所在目录，再退到"有 PDF 的目录"。

    返回 (目录, 依据)。找不到就返回第一个存在的候选根，让上层如实报 failed。
    """
    if explicit:
        return Path(explicit), "显式指定"

    seen: list[Path] = []
    for cand in INPUT_ROOTS:
        root = Path(cand)
        if not root.is_dir():
            continue
        seen.append(root)
        for depth in ("case.json", "*/case.json", "*/*/case.json"):
            hits = sorted(root.glob(depth))
            if hits:
                return hits[0].parent, f"{cand} 下找到 case.json"
    for cand in INPUT_ROOTS:
        root = Path(cand)
        if not root.is_dir():
            continue
        for pat in ("*.pdf", "*/*.pdf", "*/*/*.pdf"):
            hits = sorted(root.glob(pat))
            if hits:
                return hits[0].parent, f"{cand} 下找到 PDF"
    for cand in INPUT_ROOTS:
        p = Path(cand)
        if p.is_dir():
            return p, "未找到 case.json/PDF，退回首个候选根"
    return Path("."), "退回当前目录"


def mirror_outputs(outdir: Path) -> list[str]:
    """把 outdir 里的交付物复制到其余候选输出根。纯兜底，失败不致命。"""
    done: list[str] = []
    for cand in OUTPUT_ROOTS:
        root = Path(cand)
        try:
            if root.resolve() == outdir.resolve():
                continue
            if not root.parent.is_dir():
                continue
            root.mkdir(parents=True, exist_ok=True)
            for src in outdir.rglob("*"):
                if not src.is_file():
                    continue
                dst = root / src.relative_to(outdir)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src.read_bytes())
            done.append(str(root))
        except OSError:
            continue
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="平台评测入口：自动探测输入 → 写到验收侧认可的 output 根")
    ap.add_argument("--input", default=None, help="输入目录；不给就自动探测")
    ap.add_argument("--out", default=None, help="输出目录；不给就取首个可写的候选根")
    ap.add_argument("--work", default=None, help="中间文件目录；不给就用 <out>/.work")
    a = ap.parse_args(argv)

    indir, why = discover_input(a.input)
    outdir = pick_output_root(a.out)
    workdir = Path(a.work) if a.work else (outdir / ".work")
    print(f"[探测] 输入 {indir}（{why}）→ 输出 {outdir}")
    res = run(indir, outdir, workdir)
    if not a.out:
        mirrored = mirror_outputs(outdir)
        if mirrored:
            print("  ↳ 已同步到：" + "、".join(mirrored))
    print(f"✓ result.json  status={res['status']}  case_id={res['case_id']}  "
          f"章节 {len(res['sections'])}  锚点 {len(res['sources'])}")
    if res["field_provenance"]["needs_model"]:
        print("  ! 需模型补齐字段：" + "、".join(res["field_provenance"]["needs_model"]))
    return 0 if res["status"] != "failed" else 1


if __name__ == "__main__":
    sys.exit(main())
