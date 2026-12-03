# paper-notes · 文献总结与结构化笔记

> 玻尔高校挑战赛 · 郑大分站赛（第一期）赛题 03 参赛作品
> 输入一个论文 PDF，输出一份**每句话都能追溯到原文页码**的结构化笔记，并给出可打分的质检结果。

---

## 一、解决了什么问题

「让 AI 读论文」看着已经很好用了，实际交付时反复出现三个问题，而且都不报错：

1. **阅读顺序被打乱。** 双栏 PDF 直接抽文本，右栏的段落会插进左栏句子的中间。模型照样能生成通顺的总结，但总结的是它自己拼出来的那篇文章。
2. **结构没有落点。** 模型不知道哪句属于方法、哪句属于结论，最后写成段落复述，想回头查「这个方法用了什么数据集」得重读原文。
3. **数字查不到出处。** 总结里出现 87.4%、1,204 篇，究竟来自原文还是模型顺手写的？没有机制能回答，所以也没人去查。

这三件事都不是「模型不够强」的问题，而是**输入给模型的材料不对**。所以本作品的取舍是：
**确定性的事交给代码（顺序、结构、溯源），语义的事交给模型（判断、压缩、表达），两边不越界。**

## 二、带来多大改善（可复现，非自评）

### 1. 阅读顺序：段落逆序对 18 → 0

指标：已知样本的真实段落顺序，把解析器输出映射回段落编号，统计有多少对段落的相对顺序被弄反（inversion，越小越好）。

```
$ python tests/eval_order.py

页面    算法        逆序对     顺序
--------------------------------------------------------------
p1    baseline  18      [6, 0, 7, 1, 8, 2, 3, 9, 4, 10, 5]
p1    band      0       [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
--------------------------------------------------------------
合计逆序对：baseline=18  band=0  → 下降 100%
```

`baseline` = 只按纵向坐标排序（多数「直接抽文本」的做法）；`band` = 本作品的水平带算法。
样本是 `tests/fixtures/sample_paper.pdf`（自动生成，双栏 + 全宽摘要 + 跨栏表格 + 公式 + 参考文献，**离线可复现**）。

### 2. 分节：8/8 命中，且不误判

同一份样本上，8 个真实章节（Abstract / 1–5 / References）全部正确切分，正文行没有被误判成标题。
分节用的是「编号模式 + 章节名短标题 + 字号/字重」三重判据，其中两条是踩坑后加的：

- 只按 `^method` 这类正则匹配 → 正文句 "method description spliced into the conclusion…" 会被当成 Method 标题；
- 只按字号加粗 → 表格单元 "Method"（7.2pt 加粗）会被当成标题。

### 3. 抗幻觉：编造的数字会被拦下

`lint.py` 把笔记里出现的每个数字（含小数、百分比、千分位）与原文做归一化比对，对不上就判 F 级。
仓库里带一份**故意注水的反例** `tests/fixtures/bad_note.md`（编造了 5000 篇、92.3%、98%、30%），实测拦截结果：

```
$ python scripts/lint.py tests/fixtures/bad_note.md --source out_demo/sample_paper.extract.json
✗ bad_note.md  得分 54.5/100  （字 297，锚点覆盖 54%，未溯源数字 6）
  [F] C2 证据锚点覆盖 54%（7/13）
  [F] C3 6 个数字无法在原文定位（疑似幻觉）：['30%', '5000', '92.3%', '98%']
  [F] C5 术语表仅 1 行，要求 ≥5 行
  → 未通过，修完上面的 F 级问题再交
```

而合规样本 `out_demo/sample_paper.note.md` 为 **100/100**（锚点覆盖 100%，未溯源数字 0）。

### 4. 交付物从「一段话」变成「可校验的文件」

`note.md` 有固定的 12 个小节、固定 frontmatter、固定锚点语法，因此可以：
批量入库、做检索、跨论文对齐（同一小节横向比较）、当 CI 卡点。

### 5. 真实文档压测：假章节 37 个 → 5 个

合成样本干净，所以我拿三份**真实的中文 PDF**（54 页试卷、19 页讲义、3 页练习题）压了一遍。
第一版在真实文档上大面积误判——正文里的题号被当成章节标题：

| 文档 | 修复前"章节"数 | 修复后 | 实际应该是什么 |
| --- | --- | --- | --- |
| 练习题（3 页） | 20（全是题号） | 0 → 判为 `other` | 单流文档，无章节结构 |
| 讲义（19 页） | 7（页眉 + 折行句） | 2 | 正文段落 |
| 试卷（54 页） | 10（页眉 + 题号） | 5 | 4 个真实分卷标题 + 前言 |

四个根因与对应修法（都已锁进回归测试）：

1. **编号规则无条件成立** → 正文 `1. 正文指出，线性回归…。` 被判标题。
   加长度上限（≤60 字）+ 句末标点否决 + 中文标题不含逗号。
2. **零宽字符** → `。\u200b` 让 `endswith("。")` 失效。抽取阶段统一清 `\u200b/\u2060/\ufeff`。
3. **中文关键词前缀匹配** → `模型比作一个天赋异禀的婴儿…` 命中别名「模型」被判为 Method。
   改为「扩展部分 ≤12 字符且以 and/of/与/和 开头」才允许前缀匹配。
4. **没有 running header 识别** → 每页重复的 `2026 年攻读硕士学位研究生入学卷…试题` 变成章节。
   统计跨页重复短行，≥30% 页数出现即剔除。

同时加了**文档类型守卫**：核心节命中 <3 且参考文献 <3 时判为 `other`，
在 `extract.json` 的 `diagnostics.warnings`、`digest.md` 注释、`note.md` 顶部三处显式提示——
非论文文档照跑不报错，但不会假装自己是论文。

### 6. 外文双栏验证：三篇真实 ACL 论文

中文样本修完后，又从 ACL Anthology 取了三篇真实英文论文（双栏、作者-年份制参考文献）：

| 论文 | 页数 | 首版结果 | 修复后 |
| --- | --- | --- | --- |
| `2022.acl-long.1`（AdapLeR） | 15 | 参考文献 **0** 条，类型 `other` | 5/5 核心节、**58** 条参考、图 6 表 5 |
| `2023.acl-long.1`（多用户模拟器） | 21 | 参考 **0** 条，作者名当标题 | 4/5 核心节、**29** 条参考 |
| `2022.emnlp-main.1`（知识图谱综述） | 17 | 参考 **1** 条 | 3/5 核心节、**78** 条参考 |

四个新根因（都已进回归测试）：

1. **参考文献只认编号制** → ACL 用 `Abnar and Zuidema. 2020. …`，一条都解不出。
   补作者-年份切分：姓氏开头 + 三行内出现 `. 20xx.` 判为条目起点；
   并用「上一条未以句号收尾 → 当前行是续行」避免把末位作者拆成新条目。
2. **参考文献跨页后被截断** → 只解析到第一个 section 就停。改为从 `References` 标题一路取到文末，
   遇附录/勾选框截断，再用「含年份」硬条件滤掉残片。
3. **年份行被当编号标志** → `2002. Finite-time analysis…` 命中 `^\d+\.`，导致整段走错分支。
   编号制判定收紧为 `[n]` 或 1–2 位编号；同时 `2017 IEEE International Conference…` 也不再被当成章节标题。
4. **首页题录区 + 断词** → 作者名（加粗大字）被判标题；`stel-\nlar` 之类断词污染正文。
   摘要之前的一律归入 front 不做标题判定；正文统一做去断词（只在小写字母间处理，避免误伤 `state-of-the-art`）。

同一篇 AdapLeR 的完整笔记（`out_acl/acl2022_long1.note.md`）经 lint 得 **100/100**，
锚点覆盖 100%、未溯源数字 0 —— 即：**真实双栏论文、真实数字，也能做到每句可追溯**。

### 7. 规模评测：20 篇真实论文，含留出集

三篇不够看，所以扩到 **20 篇**（ACL / EMNLP / NAACL / COLING / EACL / Findings / TACL / ACL-short），
用 `tests/eval_real.py` 做**无需人工标注、可重跑**的五项指标评测，完整报告见 `评测报告.md`。

| 指标 | 调参集（15 篇） | **留出集（5 篇）** |
| --- | --- | --- |
| 类型判为 paper | 15/15 | **5/5** |
| 核心节 ≥4/5 | 15/15 | **5/5** |
| 参考文献 ≥15 条 | 15/15 | **5/5** |
| 垃圾标题 ≤15% | 15/15 | **5/5** |
| 正文未掉进 front | 15/15 | **5/5** |
| 五项全过 | 15/15 | **5/5** |

**必须先说清可信度**：调参集的 15/15 是我看着那批数据修出来的，属 in-sample，天然乐观。
所以修复完成后又新下载了 5 篇**未参与调参**的论文（含单栏 TACL）。留出集立刻抓到一个调参集没有的 bug：

> TACL 的参考文献以 DOI 网址结尾、**没有句号**，而「上一条未以句号收尾即视作续行」的规则
> 把整段并成了 12 条（实际 40+）。修法：数字、斜杠、右括号也算条目收尾。

这才是留出集的用处——**它证明能泛化，而不是证明我会调参**。

样本合计解析出 667 + 148 条参考文献、结构越界 0 例。

### 8. 交稿前补的两处硬伤

自查时发现两个会让使用者"以为工具坏了"的场景，都属于**沉默失败**：

**（1）扫描件会产出一份空骨架。** 没有文字层的 PDF，所有分节都失败，最后生成一份字段全空的
`note.md`，使用者分不清是文件的问题还是工具的问题。现在按页统计文字覆盖率：
整本无字直接抛 `NoTextLayerError` 并给出 OCR 命令；少数页无字（正文有文本、附录是扫描页）
只告警并把页码写进 `diagnostics.pages_without_text`——笔记里就不该引用那些页。

```
✗ scan.pdf: 2 页均无可抽取文字（图片 0 张）
  → 这是扫描件/图片型 PDF，本 Skill 不做 OCR。两种处理：
     1) ocrmypdf --language chi_sim+eng in.pdf out.pdf   （推荐，保留版式）
```

**（2）真实论文经常不写「Conclusion」。** 20 篇评测里有两篇（`2020_acl-main`、`2023_eacl-main`）
缺 conclusion 核心节。补了 `Concluding Remarks` / `Summary` / `Closing Remarks` / `结论与展望`
这类别名后重跑——**命中率没有变，还是 18/20**。

这个结果值得写下来：说明漏的不是同义词，那两篇确实**没有独立的结论节**，
正文在 Results / Discussion 之后直接进 References。所以正确的处理不是继续加规则猜，
而是让笔记如实写「原文未给出独立结论节」，`lint.py` 的 C1 检查允许这种写法，但禁止留 TODO。
别名表仍然保留——它是给那些写了 "Concluding Remarks" 的论文用的，只是这批语料里恰好没有。

（如果哪天要补，正确做法是在 compose 阶段把 Discussion 末段作为「结论素材」显式标出来，
而不是在 extract 阶段硬判一个 conclusion——后者会让「没有结论」的论文凭空多出一节。）

两个改动都配了测试：扫描件断言抛异常、`--allow-empty` 断言能降级、
部分扫描页断言只告警不报错、六个结论节别名逐个断言。

## 三、别人能否受益

| 场景 | 怎么用 |
| --- | --- |
| 个人读文献 | `pipeline.py paper.pdf` → 填骨架 → `lint.py`，5 分钟出一份可查笔记 |
| 组会 / 综述 | 批量跑目录，用固定小节的 `note.md` 直接拼综述素材表 |
| 任何 LLM 生成的文档 | `lint.py` 的数字溯源与锚点检查**与方法无关**，可单独拿去当质检层 |
| 教材 / 课程作业 | 反例机制天然适合教「什么叫有依据的总结」 |

## 四、输入输出

**输入**：带文本层的学术 PDF（单个文件或目录）。不含 OCR——整本无字会直接报错并给 OCR 命令，
部分页无字则告警并列出页码（`diagnostics.pages_without_text`），不会静默交出空骨架。

**输出**（`out_demo/` 里有完整示例）：

| 文件 | 内容 |
| --- | --- |
| `<stem>.extract.json` | 章节树（含页码区间）、图注、表格单元、公式行、参考文献 |
| `<stem>.extract.md` | 按真实阅读顺序排好的全文 |
| `<stem>.digest.md` | 给模型的分节投喂包（每节标页码，超长中段折叠） |
| `<stem>.note.md` | 结构化笔记（12 小节，每行带 `[§章节, p.N]`） |
| `<stem>.prompt.md` | 填写协议（硬约束、字数上限、自检命令） |

`lint.py` 额外输出 0–100 分与问题清单，支持 `--json` 供 CI 使用。

### 平台评测入口：`/input` → `/app/output/result.json`

```bash
python scripts/run_case.py --input /input --out /app/output --work /app/work
```

一条命令产出的 `result.json` 字段字典：

| 字段 | 类型 | 谁填 | 含义 |
| --- | --- | --- | --- |
| `case_id` | str | 脚本 | 从 `/input/case.json` 原样复制，用于对账 |
| `status` | str | 脚本 | `ok` / `partial` / `failed`，与覆盖率和文字层情况一致 |
| `note_markdown` | str | 脚本 | 完整结构化笔记（12 小节，每行带 `[§章节, p.N]`） |
| `sections` | list | 脚本 | `[{heading, anchor, points[]}]`，供程序消费的章节视图 |
| `key_findings` | list | 脚本 | 全部章节论点的扁平清单，便于检索与并排比较 |
| `sources` | list | 脚本 | `[{claim, locator}]`，每条论断回到原文位置 |
| `uncertainty` | list | 脚本 | 扫描件、覆盖率不足、字段缺料等如实记录 |
| `self_check` | dict | 脚本 | `lint` 分数 + `anchor_coverage`（有锚点的章节占比） |
| `artifacts` | list | 脚本 | 相对路径清单：笔记、digest、extract、prompt |
| `field_provenance` | dict | 脚本 | `script_filled` / `needs_model`：哪些字段还需模型补 |
| `<output_contract 的键>` | 任意 | 脚本 | 键名原样照抄，值按别名表映射；映射不上记 `needs_model` 而非瞎填 |

## 五、如何验证（3 条命令）

```bash
cd skills/paper-notes

# 1) 一键跑机械部分（自动用自带样本验证）
python tests/make_sample_pdf.py
python scripts/pipeline.py tests/fixtures/sample_paper.pdf -o out_demo

# 2) 质检示例笔记（应为 100 分）与注水反例（应 <85 分且报 C3）
python scripts/lint.py out_demo/sample_paper.note.md --source out_demo/sample_paper.extract.json
python scripts/lint.py tests/fixtures/bad_note.md   --source out_demo/sample_paper.extract.json

# 3) 回归测试与顺序对比
python tests/test_pipeline.py                  # 42 项断言，全绿（无需 pytest）
python tests/eval_order.py                  # 18 → 0
```

依赖：Python ≥3.10，`pymupdf`、`pyyaml`。无网络依赖（测试样本本地生成）。

## 六、局限（自己先说清）

- **三栏及以上**：带算法按两栏假设写，三栏会把中间栏排到最后。已知，未修。
- **跨页表格 / 合并单元格**：矩形网格还原，合并单元被拆平。
- **公式**：只收集疑似公式行，不做 LaTeX 还原。
- **中文混排**：正文字号用字符加权众数估计，注脚密集时可能偏低，导致标题判定偏严（选择宁可漏判，不误判正文）。
- **评测规模**：上述数字来自单一自动生成样本，**不是**跨出版商 benchmark。它证明的是「机制有效、可复现」，不构成泛化性能声明。

## 七、批量：笔记 → 可检索文献库

单篇笔记好用，十篇之后就变成"文件夹里一堆 md"。`library.py` 把笔记的章节结构吃进 SQLite：

```bash
python scripts/library.py build out_demo -o library.db
# ✓ 建成 library.db：1 篇 / 8 节（全文索引：FTS5 trigram）

python scripts/library.py find "reading order" --limit 3
# · Layout-Aware Section Recovery for Structured Note Genera…
#   [method] 3 Method p.1
#   …Stage one recovers reading order by cutting each page into horizontal bands at spanning blocks…

python scripts/library.py find "band" --section method
python scripts/library.py stats      # 论文数、类型分布、小节分布
python scripts/library.py export -o index.md
```

检索按**小节**返回而非整篇，因为读文献真正的问题是「哪篇论文的方法里提到 X」。
短查询（中文双字）自动退回 `LIKE` —— FTS5 trigram 至少要 3 个字符，这是它的硬限制。

## 八、目录

```
paper-notes/
├── SKILL.md                 使用说明（工作流、硬约束、边界）
├── README.md                本文件：提交说明
├── scripts/
│   ├── extract.py           PDF → 结构（628 行）
│   ├── compose.py           结构 → 骨架 + 协议（175 行）
│   ├── lint.py              七项质检（267 行）
│   ├── library.py           笔记 → SQLite 文献库（263 行）
│   ├── run_case.py          平台入口：/input → /app/output/result.json（约 290 行）
│   └── pipeline.py          串起机械部分
├── tests/
│   ├── make_sample_pdf.py   生成双栏样本
│   ├── eval_real.py         真实论文五项指标评测（20 篇）
│   ├── test_pipeline.py     42 项断言
│   ├── eval_order.py        逆序对对比
│   └── fixtures/            bad_note.md · good_note.md（样例 PDF 由 make_sample_pdf 现生成到临时目录）
└── 评测报告.md              20 篇真实论文的评测（含留出集）
```
