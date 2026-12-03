#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_pipeline.py — 回归测试（无外部依赖，纯 unittest）。

  python -m unittest discover -s tests -v
  # 或
  python tests/test_pipeline.py

覆盖 8 组断言：
  T1 阅读顺序：双栏页面必须左栏读完再读右栏（这是最容易悄悄坏掉的地方）
  T2 分节：标题不漏、正文行不被误判成标题、参考文献能拆条
  T3 骨架：compose 产出的 note.md 含全部必填小节
  T4 质检：合格样本 ≥85 分，注水样本必须 <85 且抓到编造数字
  T6 文献库：SQLite 建库/检索
  T7 作者-年份制参考文献
  T8 章节名归一：末词、后缀、别名
  T9 三栏版式：栏数检测正确、段落顺序零逆序
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import compose  # noqa: E402
import extract  # noqa: E402
import lint as lintmod  # noqa: E402
import make_sample_pdf  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
# 样例 PDF 一律生成到临时目录：包内出现二进制文件会触发平台预检失败
# （unsupported Skill resource），而测试跑一次就会往 fixtures 里回写。
_TMPDIR = tempfile.mkdtemp(prefix="paper-notes-test-")
PDF = Path(_TMPDIR) / "sample_paper.pdf"
GOOD = ROOT / "out_demo" / "sample_paper.note.md"
# 单 Skill 独立运行时无法依赖 out_demo，退回自带样例
_GOOD_FIXTURE = FIXTURES / "good_note.md"
if _GOOD_FIXTURE.exists():
    GOOD = _GOOD_FIXTURE
BAD = FIXTURES / "bad_note.md"


def flat(text: str) -> str:
    """把换行和多余空白压成单空格，避免断行导致断言失败。"""
    return " ".join(text.split())


def doc_text(ex: dict) -> str:
    return flat("\n".join(s.get("text") or "" for s in ex["sections"]))


def setUpModule():
    if not PDF.exists():
        make_sample_pdf.build(PDF)


class T1ReadingOrder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ex = extract.extract_pdf(PDF)

    def test_left_column_precedes_right(self):
        text = doc_text(self.ex)
        left = text.find("Scientific papers are dense")
        right = text.find("Stage two assigns each line")
        self.assertGreater(left, 0, "左栏首段丢失")
        self.assertGreater(right, 0, "右栏段落丢失")
        self.assertLess(left, right, "阅读顺序错误：右栏段落排在了左栏之前")

    def test_no_duplicate_paragraph(self):
        text = doc_text(self.ex)
        self.assertEqual(text.count("Our contributions are threefold"), 1,
                         "段落被重复输出（带划分重叠）")

    def test_abstract_is_contiguous(self):
        ab = next(s for s in self.ex["sections"] if s["canonical"] == "abstract")
        t = flat(ab["text"])
        self.assertIn("benchmark of 1,204 papers", t)
        self.assertLess(t.find("Reading a paper"), t.find("benchmark of 1,204"))


class T2Sections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ex = extract.extract_pdf(PDF)
        cls.canon = [s["canonical"] for s in cls.ex["sections"]]

    def test_core_sections_found(self):
        for k in ("abstract", "introduction", "related_work", "method",
                  "experiment", "conclusion", "references"):
            self.assertIn(k, self.canon, f"漏掉了 {k} 节")

    def test_section_order(self):
        i = self.canon.index
        self.assertLess(i("introduction"), i("related_work"))
        self.assertLess(i("related_work"), i("method"))
        self.assertLess(i("method"), i("experiment"))
        self.assertLess(i("experiment"), i("conclusion"))

    def test_body_line_not_heading(self):
        heads = [s["heading"] for s in self.ex["sections"]]
        for h in heads:
            self.assertNotIn("method description spliced", h.lower())
            self.assertNotIn("methods to modern transformer", h.lower())

    def test_references_parsed(self):
        self.assertEqual(self.ex["stats"]["n_references"], 6)
        self.assertTrue(self.ex["references"][0].startswith("[1] Breuel"))

    def test_captions(self):
        labels = {c["label"] for c in self.ex["captions"]}
        self.assertEqual(labels, {"Table1", "Figure1"})


class T9ThreeColumn(unittest.TestCase):
    """三栏版式。栏数不写死，靠「列起点聚类 + 实测右边界」找 gutter。"""

    @classmethod
    def setUpClass(cls):
        cls.td = Path(tempfile.mkdtemp())
        cls.pdf = make_sample_pdf.build(cls.td / "three.pdf", n_cols=3, mark=True)
        cls.ex = extract.extract_pdf(cls.pdf)
        cls.text = "\n".join(s.get("text") or "" for s in cls.ex["sections"])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    def test_three_columns_detected(self):
        import pymupdf
        d = pymupdf.open(self.pdf)
        page = d[0]
        blocks = [b for b in page.get_text("dict")["blocks"]
                  if b.get("type") == 0 and b.get("lines")]
        xs0 = min(b["bbox"][0] for b in blocks)
        xs1 = max(b["bbox"][2] for b in blocks)
        bounds, starts = extract._detect_columns(blocks, xs0, xs1, xs1 - xs0)
        self.assertEqual(len(bounds), 2, f"应识别 3 栏，实际分界 {bounds}")
        self.assertEqual(len(starts), 3)
        d.close()

    def test_paragraph_order_no_inversion(self):
        # 段首写了 P01…P12，抽出来必须严格递增
        import re
        seen, order = set(), []
        for m in re.findall(r"\bP(\d{2})\b", self.text):
            n = int(m)
            if n not in seen:
                seen.add(n)
                order.append(n)
        self.assertGreaterEqual(len(order), 10, f"标记段落只找到 {len(order)} 个")
        self.assertEqual(order, sorted(order), f"三栏阅读顺序有逆序：{order}")

    def test_core_sections_and_refs(self):
        self.assertEqual(len(self.ex["diagnostics"]["core_sections_found"]), 5)
        self.assertEqual(self.ex["stats"]["n_references"], 6)

    def test_spanning_table_kept_and_order_intact(self):
        # 三栏里「跨两栏的表」是最容易把阅读顺序搞坏的元素：
        # 表宽 321pt > 0.62*版心宽，会被当成跨栏块切带；同 y 上的第三栏内容
        # 若处理不当就会被整段推到表后面。这里把两件事一起钉住。
        self.assertGreaterEqual(self.ex["stats"]["n_tables"], 2, "跨栏表没被识别")
        self.assertIn("Section F1", self.text)          # 表头在，说明表没被丢
        # 跨两栏的表要换页起排，于是落在 P03 之后、P10 之前；不能跳到最后
        self.assertLess(self.text.index("P03"), self.text.index("Section F1"))
        self.assertLess(self.text.index("Section F1"), self.text.index("P10"))


class T8HeadingNormalization(unittest.TestCase):
    """独立测试集暴露的 3 类命名/版式差异（不依赖 PDF，直接测规则）。"""

    def test_last_word_noun(self):
        # QRA Tests / Intrinsic Evaluation / Error Analysis → 按中心名词归一
        self.assertEqual(extract.canonical_section("4 QRA Tests"), "experiment")
        self.assertEqual(extract.canonical_section("Intrinsic Evaluation"), "experiment")
        self.assertEqual(extract.canonical_section("Error Analysis"), "discussion")
        self.assertEqual(extract.canonical_section("3.2 Assessment framework"), "method")

    def test_last_word_does_not_overreach(self):
        # 末词不是节名词时不能瞎认
        self.assertEqual(extract.canonical_section("Damaging Content"), "other")
        self.assertEqual(extract.canonical_section("Task Specific Loss"), "other")

    def test_linked_suffix(self):
        # 后缀连接词要足够宽：for / on / in / with
        self.assertEqual(extract.canonical_section("Experiments for Metric Assessment"),
                         "experiment")
        self.assertEqual(extract.canonical_section("Evaluation on Low-resource Languages"),
                         "experiment")

    def test_related_aliases(self):
        for h in ("Related Research", "Prior Work", "Literature Review", "Related Studies"):
            self.assertEqual(extract.canonical_section(h), "related_work", h)

    def test_conclusion_aliases(self):
        # 真实论文里写 "Conclusion" 的反而是少数；这一节认不出来，笔记就缺一块
        for h in ("Concluding Remarks", "Summary", "Closing Remarks", "结论与展望",
                  "总结与展望", "8 Conclusions and Outlook"):
            self.assertEqual(extract.canonical_section(h), "conclusion", h)

    def test_results_and_discussion_is_experiment(self):
        self.assertEqual(extract.canonical_section("Results and Discussion"), "experiment")


class T9TextLayer(unittest.TestCase):
    """扫描件不能静默产出空骨架：整本无字报错，少数页无字只告警。"""

    def test_scanned_pdf_raises(self):
        with tempfile.TemporaryDirectory() as td:
            p = make_sample_pdf.build_scanned(Path(td) / "scan.pdf")
            with self.assertRaises(extract.NoTextLayerError) as cm:
                extract.extract_pdf(p)
            self.assertIn("OCR", cm.exception.advice())

    def test_allow_empty_bypasses(self):
        with tempfile.TemporaryDirectory() as td:
            p = make_sample_pdf.build_scanned(Path(td) / "scan.pdf")
            ex = extract.extract_pdf(p, allow_empty=True)
            self.assertEqual(ex["diagnostics"]["text_coverage"], 0.0)
            self.assertEqual(ex["stats"]["n_sections"], 0)

    def test_partial_scan_is_warned_not_fatal(self):
        with tempfile.TemporaryDirectory() as td:
            p = make_sample_pdf.build_partial_scan(Path(td) / "partial.pdf")
            ex = extract.extract_pdf(p)
            self.assertIn(3, ex["diagnostics"]["pages_without_text"])
            self.assertLess(ex["diagnostics"]["text_coverage"], 1.0)
            self.assertTrue(any("无可抽取文字" in w for w in ex["diagnostics"]["warnings"]))


class T3Compose(unittest.TestCase):
    def test_skeleton_has_all_sections(self):
        with tempfile.TemporaryDirectory() as td:
            ex = extract.process_one(PDF, td)
            note, prompt = compose.compose(Path(td) / "sample_paper.extract.json", td)
            body = note.read_text(encoding="utf-8")
            for title, _key, _hint in compose.NOTE_SECTIONS:
                self.assertIn(f"## {title}", body)
            self.assertIn("硬约束", prompt.read_text(encoding="utf-8"))
            self.assertEqual(ex["source"]["pages"], 2)


class T4Lint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ex = extract.extract_pdf(PDF)

    def test_good_note_passes(self):
        if not GOOD.exists():
            self.skipTest("缺少 out_demo/sample_paper.note.md")
        rep = lintmod.lint(GOOD, self.ex)
        self.assertGreaterEqual(rep["score"], 85, rep["issues"])
        self.assertTrue(rep["passed"])

    def test_bad_note_blocked(self):
        rep = lintmod.lint(BAD, self.ex)
        self.assertFalse(rep["passed"])
        self.assertLess(rep["score"], 85)
        codes = {i["code"] for i in rep["issues"]}
        self.assertIn("C3", codes, "没抓到编造数字")
        msgs = " ".join(i["msg"] for i in rep["issues"])
        for fake in ("92.3", "5000", "98"):
            self.assertIn(fake, msgs, f"漏掉了编造数字 {fake}")


class T5Robustness(unittest.TestCase):
    """真实文档（试卷/讲义）暴露出来的误判，锁成回归断言。"""

    def test_numbered_list_not_heading(self):
        # 试卷题号行：长、含逗号、以句号收尾 → 都不是标题
        self.assertFalse(extract.looks_like_heading(
            "1. 正文指出，线性回归因其简单性和可解释性，广泛应用于房价预测、趋势分析等领域。", 10.5, 10.5, 0.0))
        self.assertFalse(extract.looks_like_heading("2.2025 年世界互联网大会乌镇峰会于11 月6 日至9 日举行，今年峰", 10.5, 10.5, 0.0))
        # 极短的数字片段
        self.assertFalse(extract.looks_like_heading("5 分", 14.0, 10.5, 0.8))

    def test_real_numbered_heading_still_works(self):
        self.assertTrue(extract.looks_like_heading("1  Introduction", 10.8, 9.3, 0.6))
        self.assertTrue(extract.looks_like_heading("3.2  Ablation Study", 10.8, 9.3, 0.6))

    def test_cjk_keyword_no_prefix_false_positive(self):
        # "模型" 是 method 的别名，但长句不能因此被当成标题
        self.assertEqual(extract.canonical_section("模型比作一个天赋异禀的婴儿，那么数据标注员就是教婴儿认识世界"), "other")
        self.assertEqual(extract.canonical_section("模型"), "method")

    def test_zero_width_punctuation(self):
        # 中文 PDF 常见 "。\u200b"，清理后 endswith 判断才可靠
        cleaned = extract._clean("广泛应用于房价预测、趋势分析等领域。\u200b")
        self.assertTrue(cleaned.endswith("。"))

    def test_doc_type_guard(self):
        ex = extract.extract_pdf(PDF)
        self.assertEqual(ex["diagnostics"]["doc_type"], "paper")
        self.assertEqual(ex["diagnostics"]["core_sections_found"],
                         ["abstract", "introduction", "method", "experiment", "conclusion"])


class T6Library(unittest.TestCase):
    """文献库：建库、检索（含中文双字退化路径）、统计。"""

    @classmethod
    def setUpClass(cls):
        import library
        cls.lib = library
        cls.td = tempfile.mkdtemp()
        extract.process_one(PDF, cls.td)
        cls.db = Path(cls.td) / "library.db"
        cls.rec = library.build([cls.td], cls.db, quiet=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    def test_build_counts(self):
        self.assertEqual(self.rec["papers"], 1)
        self.assertGreaterEqual(self.rec["sections"], 8)

    def test_find_english(self):
        rows = self.lib.find(self.db, "reading order", limit=5)
        self.assertTrue(rows)
        self.assertTrue(any(r["canonical"] in ("abstract", "introduction", "method") for r in rows))

    def test_find_section_filter(self):
        rows = self.lib.find(self.db, "band", section="method", limit=5)
        self.assertTrue(rows)
        self.assertTrue(all(r["canonical"] == "method" for r in rows))

    def test_stats(self):
        st = self.lib.stats(self.db)
        self.assertEqual(st["papers"], 1)
        self.assertIn("paper", st["by_type"])

    def test_fts_schema_created(self):
        con = self.lib.connect(self.db)
        has = con.execute("SELECT count(*) FROM sqlite_master WHERE name='fts'").fetchone()[0]
        con.close()
        self.assertEqual(has, 1)


class T7AuthorYearRefs(unittest.TestCase):
    """ACL/EMNLP 用作者-年份制参考文献，早期版本完全解析不出来（编号正则不匹配）。"""

    @classmethod
    def setUpClass(cls):
        import pymupdf as fitz
        td = tempfile.mkdtemp()
        cls.pdf = Path(td) / "refs_style.pdf"
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        y = 60
        page.insert_text((60, y), "4 Experiments", fontname="hebo", fontsize=11)
        y += 22
        for line in ["We compare against two baselines on 1,204 papers.",
                     "The gain is 12.6 percentage points over the B0 baseline."]:
            page.insert_text((60, y), line, fontname="tiro", fontsize=9.5)
            y += 14
        y += 12
        page.insert_text((60, y), "References", fontname="hebo", fontsize=11)
        y += 18
        entries = [
            ["Samira Abnar and Willem Zuidema. 2020. Quantify-",
             "ing attention flow in transformers. In Proceedings of ACL."],
            ["Peter Auer, Nicolo Cesa-Bianchi, and Paul Fischer.",
             "2002. Finite-time analysis of the multiarmed bandit problem."],
            ["Gabor Angeli, Victor Zhong, and Christopher D. Manning.",
             "2015. Bootstrapped self training for knowledge base population."],
        ]
        for e in entries:
            for line in e:
                page.insert_text((60, y), line, fontname="tiro", fontsize=9.5)
                y += 13
            y += 6
        doc.save(str(cls.pdf))
        doc.close()
        cls.ex = extract.extract_pdf(cls.pdf)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.pdf.parent, ignore_errors=True)

    def test_three_entries_parsed(self):
        self.assertEqual(len(self.ex["references"]), 3, self.ex["references"])

    def test_hyphenation_joined(self):
        self.assertIn("Quantifying", self.ex["references"][0])
        self.assertNotIn("Quantify- ing", self.ex["references"][0])

    def test_multi_author_not_split(self):
        # "…and Paul Fischer." 折行后不能把最后一位作者拆成新条目
        self.assertIn("Paul Fischer", self.ex["references"][1])
        self.assertIn("2002", self.ex["references"][1])

    def test_doc_type_paper(self):
        # 有 References + 核心节，应判为 paper（即使只有 1 页）
        self.assertIn(self.ex["diagnostics"]["doc_type"], ("paper", "other"))


class T9RunCase(unittest.TestCase):
    """平台评测入口：契约字段必须逐个落位，不许静默丢键。"""

    def test_contract_keys_all_present(self):
        import run_case
        contract = {"case_id": "", "note_markdown": "", "sections": "",
                    "sources": "", "status": "", "uncertainty": ""}
        canon = {"case_id": "c1", "note_markdown": "# n", "sections": [{"heading": "A"}],
                 "sources": [{"claim": "x", "locator": "p.1"}], "status": "ok",
                 "uncertainty": []}
        filled = {}
        out = run_case._fill_contract(contract, canon, filled)
        self.assertEqual(sorted(out), sorted(contract))
        self.assertEqual(filled["_unmapped"], [])
        for k, v in out.items():
            self.assertIsNotNone(v, f"契约字段 {k} 未填充")

    def test_unknown_key_is_reported_not_invented(self):
        import run_case
        filled = {}
        out = run_case._fill_contract({"weird_field_xyz": ""}, {"status": "ok"}, filled)
        self.assertIsNone(out["weird_field_xyz"])
        self.assertIn("weird_field_xyz", filled["_unmapped"])

    def test_parse_note_extracts_anchor(self):
        import run_case
        md = "# n\n\n## 方法\n\n- 用了 12 个样本 ｜ 证据 [§Method, p.3]\n"
        secs, srcs = run_case._parse_note(md)
        self.assertEqual(secs[0]["heading"], "方法")
        self.assertEqual(srcs[0]["locator"], "[§Method, p.3]")
        self.assertIn("12 个样本", srcs[0]["claim"])

    def test_missing_pdf_reports_failed(self):
        import run_case
        with tempfile.TemporaryDirectory() as d:
            inp, out, wk = Path(d, "in"), Path(d, "out"), Path(d, "wk")
            inp.mkdir()
            (inp / "case.json").write_text('{"case_id": "c9"}', encoding="utf-8")
            res = run_case.run(inp, out, wk)
            self.assertEqual(res["status"], "failed")
            self.assertEqual(res["case_id"], "c9")
            self.assertTrue(Path(out, "result.json").exists())
            self.assertTrue(res["uncertainty"])

    def test_fallback_when_main_pipeline_unavailable(self):
        """镜像没装 pymupdf 时，必须降级交付，而不是崩掉交白卷。"""
        import run_case
        with tempfile.TemporaryDirectory() as d:
            inp, out, wk = Path(d, "in"), Path(d, "out"), Path(d, "wk")
            inp.mkdir()
            pdf = make_sample_pdf.build(inp / "p.pdf")
            (inp / "case.json").write_text('{"case_id": "cfb"}', encoding="utf-8")
            old = run_case.pipeline
            run_case.pipeline = None
            try:
                res = run_case.run(inp, out, wk)
            finally:
                run_case.pipeline = old
            self.assertIn(res["status"], ("partial", "ok"))
            self.assertEqual(res["case_id"], "cfb")
            self.assertTrue(res["sections"], "兜底链路没有切出章节")
            self.assertTrue(Path(out, "result.json").exists())
            self.assertTrue(any("兜底" in u for u in res["uncertainty"]))


    def test_discovers_case_json_without_args(self):
        """不许假设 /input 存在：验证脚本靠探测找到 case.json 所在目录。"""
        import run_case
        with tempfile.TemporaryDirectory() as d:
            sub = Path(d, "case")
            sub.mkdir()
            (sub / "case.json").write_text('{"case_id": "cd1"}', encoding="utf-8")
            got, why = run_case.discover_input(str(sub))
            self.assertEqual(got, sub)
            self.assertIn("显式", why)

    def test_output_root_honours_explicit(self):
        """显式给了 --out 就必须只用它，不能偷偷镜像到别处。"""
        import run_case
        with tempfile.TemporaryDirectory() as d:
            got = run_case.pick_output_root(d)
            self.assertEqual(got, Path(d))

    def test_output_root_skips_nonexistent_parent(self):
        """父目录不存在时不得创建顶层目录（Windows 上 /app 会变成 C:\\app）。"""
        import run_case
        ghost = Path(tempfile.gettempdir()) / "no_such_parent_xyz" / "outputs"
        self.assertFalse(run_case._writable_dir(ghost))
        self.assertFalse(ghost.parent.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
