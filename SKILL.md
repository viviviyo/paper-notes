---
name: paper-notes
description: 把学术 PDF 变成「带证据锚点、可机器校验」的结构化笔记。当用户要把论文/预印本读成结构化笔记、批量建文献笔记库、核对某篇论文的数字结论、或要求笔记「每句话都能追溯到原文页码」时使用。触发词：论文笔记、文献总结、结构化笔记、读论文、PDF 解析、双栏排版、赛题 06。
---

# paper-notes · 文献总结与结构化笔记

## 平台评测怎么调用本 Skill（先读这一节）

**以官方题面的 Runtime contract 为准**，原文（`task.md` 末节）写的是：

> The evaluator installs the actual Skill under **`/skills/weekly-skill`**, then runs official
> DeepSeek Harness on each fixed original case.
> At execution time original input is **`/input/case.json`** and task.md.
> Work under `/app/work`; final actual results and editable artifacts belong under
> **`/app/output`**, including result.json with all original output_contract fields and case_id.

所以默认路径就是 `/input/case.json` → `/app/output/result.json`。**别把两个目录混了：**

| 路径 | 是什么 |
| --- | --- |
| `/app/output`（单数） | Skill **运行时**写结果的地方，题面明文规定 |
| `/app/outputs`、`/workspace/outputs`（复数） | verifier 收集**提交包**时的 ingress 根目录（`candidate_roots`），与运行时输出无关 |

真实环境可能改挂载，所以**先按契约走、探不到才兜底**——不是反过来：

```bash
# 找不到 Skill 自己时定位一下（安装位置各家不同）
find / -maxdepth 6 -name run_case.py -path '*paper-notes*' 2>/dev/null | head -3
python scripts/run_case.py            # 不给参数：默认 /input → /app/output，失败才探测/降级
python scripts/run_case.py --input <探测到的目录> --out <可写目录>
```

`run_case.py` 的关键行为：

- 输入：默认 `/input`；不存在时按 `/app/input` → `/app/work` → `/app/data` → `/workspace` → `/mnt/data` 探一圈
- 输出：默认 `/app/output`；不可写时降级到 `/app/outputs` → `/workspace/outputs` → `/app/work`
- 无论走哪条路，都会打印实际用的输入/输出目录，便于事后核对

⚠️ **归因提醒**：本题是 LLM judge 按 rubric 打等级（`challenge.json` 里 `scoring.strategy =
llm_judge_topic_markdown`），同一份作品跑三次给 69 / 74 / 78 都属正常波动。单次分数变化**不能**
用来断定某次改动的好坏，除非有多次重复对照。

`result.json` 必须同时具备两类字段：

- **通用字段**：`case_id`、`status`、`note_markdown`、`sections`、`sources`、`uncertainty`、
  `change_records`、`artifacts`（脚本已自动填，别删）。
- **契约字段**：`output_contract` 里列出的每一个键，**键名原样照抄**，不要翻译、不要改名。

硬规则：

1. `status` 只能是 `ok` / `partial` / `failed`，并且必须与实际情况相符。
2. 材料没给的信息写进 `uncertainty`，**不许补造**数字、结论或文献。
3. 先落地一份可用产物再迭代；预算 64 次模型请求 / 900 秒 / 单次 16384 token。
4. 扫描件或无可提取文字层时，`status=partial` 并说明缺口，不要输出看起来完整的空壳笔记。
5. 镜像里没有 `pymupdf` 时，`run_case.py` 自动退到 `pypdf` / `pdftotext` 兜底链路并把
   `status` 置为 `partial`——**不要因为缺依赖就放弃交付**。
6. 找不到 `run_case.py` 或它跑不通时，**回退到下面「工作流」里的分步脚本**
   （`pipeline.py` → 填骨架 → `lint.py`），并手工把产物放到所有候选输出根。
   实测这种"分步 + 模型自己组织"的路径比"一条命令全自动"更抗环境差异。

## 这个 Skill 解决什么

直接让模型「读 PDF 写总结」有三个稳定的坑：

1. **顺序错**：多栏 PDF 拍平后左右栏交错，模型读到的是打乱的句子，总结会「流畅但错」。
2. **结构没落点**：模型不知道哪句属于方法、哪句属于结论，笔记变成段落复述。
3. **数字不可查**：总结里的数字可能来自印象而不是原文，且没人发现。

本 Skill 把这三件事拆开：**顺序和结构交给确定性代码，语义交给模型，数字交给校验器**。

## 工作流（4 步，前 3 步可脚本化）

### 1. 提取 + 生成骨架

```bash
python scripts/pipeline.py <paper.pdf> -o notes_out/
# 批量
python scripts/pipeline.py <dir>/ -o notes_out/ --recursive
```

产出四件东西：

| 文件 | 用途 |
| --- | --- |
| `<stem>.extract.json` | 完整结构（章节树、图注、表格、公式、参考文献），供程序消费 |
| `<stem>.extract.md` | 人读全文，已按真实阅读顺序排好，带 `[p.N]` |
| `<stem>.digest.md` | **喂给模型的输入**：按节切块、每节标页码、超长自动中段折叠 |
| `<stem>.note.md` | 预填草稿：每节已带原文句子 + 页码锚点，直接可读可核验 |
| `<stem>.prompt.md` | 改写协议（硬约束 + 字数上限 + 自检命令） |

命令行会回报**文字层覆盖率**（`文字层 97%`）和逐条警告，先看这个再读 digest：
覆盖率低说明这份 PDF 有一半是图，后面的"证据锚点"必然稀疏。

### 2. 读 digest，改写草稿

`<stem>.note.md` 不是空骨架——每一节已经用原文句子预填，并带 `[§章节, p.N]` 锚点。
你要做的是**把草稿改写成结论**（更短、更准、只留支撑论断的那句），而不是从零发明。

读 `<stem>.prompt.md`，按其硬约束改写。核心五条：

- **只用原文有的信息**：原文没写就不写；没给数字就写「原文未说明」。
- **每行末尾带锚点**：严格 `[§章节名, p.N]`，页码取自 digest 里该节的标注。
- **数字必须能在原文找到**：换算要显式标注（`0.81 → 81%（由 F1 换算）`），写了「换算」的行会被校验器放行。
- **区分作者主张与推断**：推断必须写「（推断）」。
- **全文 ≤1800 字**：超了就删，不要压缩证据。

### 3. 质检（不可跳过）

```bash
python scripts/lint.py notes_out/<stem>.note.md --source notes_out/<stem>.extract.json
```

七项检查：结构完整 / 锚点覆盖 / **数字溯源** / 字数 / 术语表 / 图表对齐 / 元数据。
低于 85 分或存在 F 级问题，退出码为 1。**分数不到 85 不要交付。**

常见的分数卡点与改法：

| 症状 | 原因 | 改法 |
| --- | --- | --- |
| C3 数字无法定位 | 数字是模型编的，或做了未标注的换算 | 回原文找；找不到就删掉这条数字 |
| C2 锚点覆盖低 | 漏写 `[§…, p.N]` | 每行补锚点，页码取 digest 标注 |
| C5 术语表不足 | 少于 5 行 | 从原文术语里挑，不要自造 |
| C1 TODO 残留 | 某节没填 | 确实没有内容就写「原文未给出」，不能留 TODO |

### 4. 交付

交付 `<stem>.note.md`。若要批量入库，`extract.json` 的字段是稳定的，可直接写库或做检索索引。

**完成判据（四条都满足才交付，缺一条就重做）**

1. `lint.py` ≥85 分，且无 F 级问题
2. 全文无 `TODO`；同一句式连用同一锚点超过 3 行，说明没真读原文，回到 digest 逐节核页码
3. 12 个小节都有实质内容；原文确实没有的，写「原文未给出 X」，不留空、不硬凑
4. 一句话结论 ≤120 字，脱离上下文也能读懂

> 设计上是「双重保险」：草稿阶段已按原文句子预填并带锚点，即使模型完全没有改写，交付物也满足 1–3；模型改写则进一步提精度。

### 5. （可选）建文献库

笔记多了以后，靠翻文件回答不了「我库里哪些论文用了带切分」这类问题：

```bash
python scripts/library.py build notes_out/ -o library.db        # 建库（含全文索引）
python scripts/library.py find "reading order"                  # 跨论文检索
python scripts/library.py find "试题" --section other --limit 5  # 限定小节
python scripts/library.py stats                                 # 库概览
python scripts/library.py export -o index.md                    # 导出 Markdown 索引
```

SQLite 单文件、无外部依赖。全文索引用 FTS5 `trigram`；短查询（中文双字 <3 字符）
自动退回 `LIKE`，这是 trigram 的硬限制，已在代码里处理。

## 输入要求

- **必须是带文本层的 PDF**。纯扫描件（图片 PDF）抽不出字，本 Skill 不做 OCR——
  但**不会静默产出空骨架**：整本无字时直接报 `NoTextLayerError` 并给出 OCR 命令，退出码非 0：

```
✗ scan.pdf: 2 页均无可抽取文字（图片 0 张）
  → 这是扫描件/图片型 PDF，本 Skill 不做 OCR。两种处理：
     1) ocrmypdf --language chi_sim+eng in.pdf out.pdf   （推荐，保留版式）
     2) 用 WPS/Adobe 的「识别文本」导出后再跑
```

- **部分页无字**（正文有文本、附录/图版是扫描页）不报错，而是把页码记进
  `diagnostics.pages_without_text` 并给警告——笔记里就不该引用这些页。真想要空骨架，加 `--allow-empty`。
- 建议是学术论文 / 预印本 / 技术报告；合同、说明书这类无章节结构的长文档，分节结果会退化，但阅读顺序与数字溯源仍然有效。
- 显式传入文件路径或目录，不要猜。

## 已知边界（诚实版）

- **扫描件**：不做 OCR，整本无字直接报错并给 OCR 命令；部分页无字只告警并列出页码。
  「有字但字是图片拼的」（如截图贴进 Word）同样识别为无文字层。
- **三栏及以上**：已支持 1–5 栏（靠「列起点聚类 + 实测右边界」找 gutter，不写死栏数），
  合成三栏样本 12 段零逆序。但**真实三栏论文（Nature / Science 系）尚未取得样本验证**，
  只在自造版面上验过；六栏以上或栏宽不等的杂志版式仍会退化。
- **页首居中行**（作者、单位、"Preprint"）：靠「贴近列起点 或 近乎满栏」两条规则判归属，
  居中短行两条都不满足，归入居中行按 y 处理。极端版式下仍可能错位。
- **跨页表格 / 合并单元格**：`find_tables` 拿到的是矩形网格，合并单元会被拆平。
- **多字号混排的中文论文**：正文字号用字符加权众数估计，中文密集小字注脚多时可能偏低，导致标题判定偏严（宁可漏判也不误判正文）。
- **公式**：只做「疑似公式行」收集，不做 LaTeX 还原。

## 自测

```bash
python tests/test_pipeline.py               # 38 项断言（无需 pytest）
python tests/eval_order.py                 # 阅读顺序逆序对对比
```

## 目录

```
paper-notes/
├── SKILL.md                 本文件
├── README.md                提交说明（问题/改善/复用/输入输出/测试）
├── scripts/
│   ├── extract.py           PDF → 结构（阅读顺序、分节、图表公式、参考文献）
│   ├── compose.py           结构 → 骨架 + 填写协议
│   ├── lint.py              七项质检 + 0-100 评分
│   ├── library.py           笔记 → SQLite 文献库（全文检索）
│   └── pipeline.py          一条命令跑机械部分
├── tests/
│   ├── make_sample_pdf.py   生成 2/3 栏测试样本（离线可复现）
│   ├── test_pipeline.py     38 项回归断言
│   ├── eval_order.py        与 y 排序基线的逆序对对比
│   └── fixtures/            sample_paper.pdf、bad_note.md（注水反例）
└── out_demo/                完整可复现的示例产物（含填好的笔记 100 分）
```
