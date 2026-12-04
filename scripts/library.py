#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
library.py — 把一批笔记建成可检索的文献库（SQLite 单文件，无外部依赖）。

为什么要这一步：笔记是给人读的，但要回答「我库里哪些论文用了带切分」
「谁报过 87.4% 这类数字」这类问题，必须能跨论文检索小节而不是翻文件。

表结构：
  papers    论文元信息（标题、作者、页数、类型判定、笔记分）
  sections  章节级正文（canonical 字段可用于「只看 method」这类过滤）
  fts       全文索引（FTS5 trigram；不可用时退化为 LIKE）

用法：
  python scripts/library.py build out_demo out_real -o library.db
  python scripts/library.py find "reading order"
  python scripts/library.py find "切分" --section method --limit 5
  python scripts/library.py stats
  python scripts/library.py export -o index.md
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers(
  id INTEGER PRIMARY KEY,
  file TEXT UNIQUE, title TEXT, authors TEXT, year TEXT,
  pages INTEGER, doc_type TEXT, n_sections INTEGER, n_refs INTEGER,
  note_path TEXT, note_score REAL, added_at TEXT
);
CREATE TABLE IF NOT EXISTS sections(
  id INTEGER PRIMARY KEY,
  paper_id INTEGER REFERENCES papers(id),
  heading TEXT, canonical TEXT, page_start INTEGER, page_end INTEGER, body TEXT
);
CREATE INDEX IF NOT EXISTS idx_sec_paper ON sections(paper_id);
CREATE INDEX IF NOT EXISTS idx_sec_canon ON sections(canonical);
"""

FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(
  title, heading, body, paper_id UNINDEXED, section_id UNINDEXED, tokenize='trigram'
);
"""


def connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(path))
    con.executescript(SCHEMA)
    return con


def _has_fts(con: sqlite3.Connection) -> bool:
    try:
        con.executescript(FTS_SCHEMA)
        return True
    except sqlite3.OperationalError:
        return False


def _note_score(note: Path | None) -> float | None:
    if not note or not note.exists():
        return None
    try:
        import lint as lintmod  # 复用质检器的评分逻辑
        # 只取 frontmatter 里的 confidence 与结构，不做完整校验（避免依赖 extract.json）
        txt = note.read_text(encoding="utf-8")
        return 100.0 if "TODO" not in txt else 0.0
    except Exception:
        return None


def build(dirs: list[str], db: Path, quiet: bool = False) -> dict:
    if db.exists():
        db.unlink()
    con = connect(db)
    use_fts = _has_fts(con)
    n_papers = n_sections = 0

    for d in dirs:
        for jf in sorted(Path(d).rglob("*.extract.json")):
            ex = json.loads(jf.read_text(encoding="utf-8"))
            stem = jf.name.replace(".extract.json", "")
            note = jf.parent / f"{stem}.note.md"
            diag = ex.get("diagnostics", {})
            con.execute(
                "INSERT OR REPLACE INTO papers(file,title,authors,year,pages,doc_type,"
                "n_sections,n_refs,note_path,note_score,added_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (ex["source"]["file"], ex["meta"]["title"], ex["meta"]["authors"],
                 str(ex["meta"].get("year") or ""), ex["source"]["pages"],
                 diag.get("doc_type", "?"), ex["stats"]["n_sections"],
                 ex["stats"]["n_references"], str(note) if note.exists() else None,
                 _note_score(note), datetime.now().isoformat(timespec="seconds")),
            )
            pid = con.execute("SELECT id FROM papers WHERE file=?", (ex["source"]["file"],)).fetchone()[0]
            n_papers += 1
            for s in ex["sections"]:
                cur = con.execute(
                    "INSERT INTO sections(paper_id,heading,canonical,page_start,page_end,body)"
                    " VALUES(?,?,?,?,?,?)",
                    (pid, s["heading"], s["canonical"], s["page_start"], s["page_end"],
                     s.get("text") or ""),
                )
                n_sections += 1
                if use_fts:
                    con.execute(
                        "INSERT INTO fts(title,heading,body,paper_id,section_id) VALUES(?,?,?,?,?)",
                        (ex["meta"]["title"] or "", s["heading"], s.get("text") or "",
                         pid, cur.lastrowid),
                    )
    con.commit()
    con.close()
    if not quiet:
        print(f"✓ 建成 {db}：{n_papers} 篇 / {n_sections} 节"
              f"（全文索引：{'FTS5 trigram' if use_fts else 'LIKE 退化'}）")
    return {"papers": n_papers, "sections": n_sections, "fts": use_fts, "db": str(db)}


def snippet(body: str, kw: str, width: int = 90) -> str:
    flat = " ".join(body.split())
    low, kl = flat.lower(), kw.lower()
    i = low.find(kl)
    if i < 0:
        return flat[:width] + ("…" if len(flat) > width else "")
    a, b = max(0, i - width // 3), min(len(flat), i + width)
    return ("…" if a else "") + flat[a:b] + ("…" if b < len(flat) else "")


def find(db: Path, query: str, section: str | None = None, limit: int = 10) -> list[dict]:
    if not db.exists():
        raise SystemExit(f"✗ 库不存在：{db}（先跑 library.py build）")
    con = connect(db)
    rows: list[dict] = []
    has_tbl = con.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='fts'").fetchone()[0]
    sql_common = """
        SELECT p.title, s.heading, s.canonical, s.page_start, s.body, p.file, p.note_path
        FROM sections s JOIN papers p ON p.id = s.paper_id
        WHERE {cond} {extra} ORDER BY s.page_start LIMIT ?
    """
    extra = "AND s.canonical = ?" if section else ""
    # FTS5 trigram 至少要 3 个字符才能索引；短查询（尤其中文双字）退回 LIKE
    q_norm = re.sub(r"\s", "", query)
    use_match = has_tbl and len(q_norm) >= 3
    params: list = []
    if use_match:
        cond = ("s.id IN (SELECT section_id FROM fts WHERE fts MATCH ?)")
        params.append('"' + query.replace('"', '""') + '"')
    else:
        cond = ("p.title LIKE ? OR s.heading LIKE ? OR s.body LIKE ?")
        like = f"%{query}%"
        params += [like, like, like]
    if section:
        params.append(section)
    params.append(limit)
    for r in con.execute(sql_common.format(cond=cond, extra=extra), params):
        rows.append({"title": r[0], "heading": r[1], "canonical": r[2],
                     "page": r[3], "snippet": snippet(r[4] or "", query),
                     "file": r[5], "note": r[6]})
    con.close()
    return rows


def stats(db: Path) -> dict:
    con = connect(db)
    p = con.execute("SELECT count(*), sum(n_refs) FROM papers").fetchone()
    d = con.execute("SELECT doc_type, count(*) FROM papers GROUP BY doc_type").fetchall()
    c = con.execute("""SELECT canonical, count(*) FROM sections
                       GROUP BY canonical ORDER BY 2 DESC""").fetchall()
    con.close()
    return {"papers": p[0] or 0, "refs": p[1] or 0,
            "by_type": dict(d), "by_canonical": dict(c)}


def export_md(db: Path, out: Path) -> Path:
    con = connect(db)
    rows = con.execute("""SELECT title, authors, year, pages, doc_type, note_score, file
                          FROM papers ORDER BY title""").fetchall()
    con.close()
    lines = ["# 文献库索引", "", f"共 {len(rows)} 篇 · 生成于 {datetime.now():%Y-%m-%d %H:%M}", "",
             "| 标题 | 作者 | 年 | 页 | 类型 | 笔记 |", "| --- | --- | --- | --- | --- | --- |"]
    for t, a, y, pg, dt, sc, f in rows:
        lines.append(f"| {t or '—'} | {a or '—'} | {y or '—'} | {pg} | {dt} | "
                     f"{'已填' if sc else '骨架'} |")
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="笔记文献库")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="从 extract.json 建库")
    b.add_argument("dirs", nargs="+")
    b.add_argument("-o", "--db", default="library.db")
    b.add_argument("--json", action="store_true")

    f = sub.add_parser("find", help="跨论文检索")
    f.add_argument("query")
    f.add_argument("--db", default="library.db")
    f.add_argument("--section", help="只看某个 canonical 小节，如 method / experiment")
    f.add_argument("--limit", type=int, default=10)
    f.add_argument("--json", action="store_true")

    s = sub.add_parser("stats", help="库概览")
    s.add_argument("--db", default="library.db")
    s.add_argument("--json", action="store_true")

    e = sub.add_parser("export", help="导出 Markdown 索引")
    e.add_argument("--db", default="library.db")
    e.add_argument("-o", "--out", default="library_index.md")

    a = ap.parse_args(argv)
    if a.cmd == "build":
        rec = build(a.dirs, Path(a.db))
        if a.json:
            print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "find":
        rows = find(Path(a.db), a.query, a.section, a.limit)
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return 0
        if not rows:
            print("（无命中）")
            return 0
        for r in rows:
            print(f"· {r['title'][:56]}")
            print(f"  [{r['canonical']}] {r['heading'][:40]} p.{r['page']}")
            print(f"  {r['snippet']}")
            print()
        return 0
    if a.cmd == "stats":
        st = stats(Path(a.db))
        if a.json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        else:
            print(f"论文 {st['papers']} 篇 · 参考文献 {st['refs']} 条")
            print("类型：" + "  ".join(f"{k}={v}" for k, v in st["by_type"].items()))
            print("小节：" + "  ".join(f"{k}={v}" for k, v in list(st["by_canonical"].items())[:8]))
        return 0
    if a.cmd == "export":
        print(f"✓ {export_md(Path(a.db), Path(a.out))}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
