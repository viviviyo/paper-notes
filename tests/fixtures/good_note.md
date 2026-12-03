---
title: "Layout-Aware Section Recovery for Structured Note Generation"
authors: "Y. Lin, K. Zhao, M. Iqbal"
year: "2026"
venue: "Preprint · Under review"
pages: 2
source_file: "sample_paper.pdf"
tags: [文献阅读, 版面分析, 结构化笔记]
confidence: high
---

# Layout-Aware Section Recovery for Structured Note Generation · 结构化笔记

> 本文件由 compose.py 生成骨架，本节由模型按 .prompt.md 协议填写；lint.py 已校验。

## 一句话结论

- SNAP 用「跨栏块切水平带 + 字号/编号启发式」恢复 PDF 的阅读顺序与章节结构，输出带页码锚点的类型化中间件；在 1,204 篇论文上把章节边界 F1 从 0.63 提到 0.81，跨栏错序下降 87.4%。 [§Abstract, p.1]

## 研究问题

- 多栏 PDF 拍平成线性文本后阅读顺序被打乱：左栏句子的后半段排到了右栏段落之后。 [§1 Introduction, p.1]
- 笔记的可信度受制于上下文顺序——方法段被拼进结论里时，模型给出的总结会「流畅但错」。 [§1 Introduction, p.1]
- 分节常被当作标题字符串分类问题，在缺字体元数据的扫描件或重排文档上失效。 [§2 Related Work, p.1]

## 动机与背景

- 作者的目标很具体：恢复作者写作时的顺序，并让下游能引用「章节」而不是「页码」。 [§1 Introduction, p.1]
- 规则法（如 XY-cut）虽老，但离线可跑、无需权重、失败可读，在可复现性上仍有价值。 [§2 Related Work, p.1]

## 方法（核心思路）

- 阶段一（阅读顺序）：用跨栏块把页面切成水平带，带内先输出左栏再输出右栏；块宽超过文本区 62% 即视为跨栏块。 [§3 Method, p.1]
- 阶段二（分节）：行短、不以终止标点结尾、且命中编号模式或字号超正文 6% 以上 → 判为标题；正文字号取所有行字号的字符加权众数。 [§3 Method, p.1]
- 阶段三（类型化表示）：输出元数据、带页码锚点的有序章节、图注、表格单元、公式行、参考文献字符串；下游不再接触原始 PDF 文本。 [§3 Method, p.1]
- 整条管线是确定性代码，不需要训练数据与模型权重。 [§5 Conclusion, p.1]

## 关键公式

- `score(s) = a*size(s) + b*bold(s) + c*num(s)`：s 为一行，三项特征分别是字号比、加粗占比、编号模式命中，a/b/c 为权重。 [§3 Method, p.1]
- 原文未给出 a、b、c 的具体取值，也未给阈值。 [§3 Method, p.1]

## 实验设置

- 数据：三家出版社共 1,204 篇论文，带人工标注的章节边界与阅读顺序置换。 [§4 Experiments, p.1]
- 基线：B0 仅按纵向位置排序；B1 使用现成的版面检测器。 [§4 Experiments, p.1]
- 指标：章节边界 F1、每页跨栏错序数、40 名标注者的成对偏好率。 [§4 Experiments, p.1]

## 主要结果

- 章节边界 F1：B0 为 0.63，B1 为 0.77，SNAP 为 0.81。 [§4 Experiments, p.1]
- 跨栏错序：B0 每页 4.82 降到 SNAP 的 0.61，相对下降 87.4%。 [§4 Experiments, p.1]
- 笔记质量：40 名标注者的成对比较中，基于 SNAP 输出的笔记被偏好 71.5%。 [§4 Experiments, p.1]
- 数字溯源检查使无依据数字声明减少 12.6 个百分点，代价是合法数字召回损失 3.1%。 [§4 Experiments, p.1]

## 结论与贡献

- 立场：阅读顺序不是预处理细节，而是下游每个断言的基础。 [§5 Conclusion, p.1]
- 结论：几百行确定性代码即可拿到版面模型的大部分收益，配上溯源检查得到「组织更好且更诚实」的笔记。 [§5 Conclusion, p.1]
- 三项贡献：带式阅读顺序恢复、免训练分节检测、数字溯源校验。 [§1 Introduction, p.1]

## 局限性

- 作者承认：溯源检查以 3.1% 的合法数字召回损失为代价。 [§4 Experiments, p.1]
- 作者承认：收益集中在「跨栏块与分栏混排」的页面（推断：干净单栏文档收益有限）。 [§4 Experiments, p.1]
- 我推断：a/b/c 权重与阈值未给，第三方难以复现同一打分。 [§3 Method, p.1]
- 我推断：评测仅覆盖三家出版社的 PDF，纯图像或扫描件未纳入。 [§4 Experiments, p.1]

## 术语表

| 术语 | 原文定义 | 我的理解 | 证据 |
| --- | --- | --- | --- |
| 水平带 band | 由跨栏块界定的页面水平区段 | 分栏页的「横向切片」，切片内再按左右栏读 | [§3 Method, p.1] |
| 跨栏块 spanning block | 宽度超过文本区 62% 的文本块 | 常见于标题、摘要、跨栏表格 | [§3 Method, p.1] |
| 正文字号 body font size | 所有行字号的字符加权众数 | 判断标题的基准线 | [§3 Method, p.1] |
| 章节边界 F1 | 章节切分的准确率指标（原文未给公式） | 章节起止位置判对的比例 | [§4 Experiments, p.1] |
| 跨栏错序 inversions | 每页中被排错顺序的块数 | 越小说明阅读顺序越接近真实 | [§4 Experiments, p.1] |
| 数字溯源 traceability | 拒绝原文中不存在的数字声明的检查 | 抗幻觉的最后一道闸 | [§4 Experiments, p.1] |

## 图表清单

- Table1（table, p.1）：B0/B1/SNAP 在章节 F1、每页错序、偏好率三项上的对比 → 直接支撑「主要结果」全部数字 ｜ 证据 [§4 Experiments, p.1]
- Figure1（figure, p.1）：混排页面的带分解示意 → 用于解释阶段一机制，属示意图而非实验证据 ｜ 证据 [§4 Experiments, p.1]

## 可复用点与后续问题

- 带式切分可直接搬到我自己的双栏期刊模板预处理上（推断：三栏以上需重写带内排序）。 [§3 Method, p.1]
- 数字溯源检查与具体方法无关，可作为任何 LLM 生成文档的通用质检层。 [§4 Experiments, p.1]
- 需要复现验证：a/b/c 与阈值未公布，F1 增益中分节与顺序各贡献多少无法拆分。 [§3 Method, p.1]

## 引用信息

- [1] Breuel, T. Two geometric algorithms for layout analysis. DAS, 2002.
- [2] Zhong, X. et al. PubLayNet: largest dataset ever for document layout analysis. ICDAR, 2019.
- [3] Li, M. et al. DocBank: a benchmark dataset for document layout analysis. COLING, 2020.
- [4] Pfahler, L. and Morik, K. Self-supervised document representation learning. 2021.
- [5] Smith, R. An overview of the Tesseract OCR engine. ICDAR, 2007.

<!-- stats: sections=8 figures=1 tables=1 formulas=1 refs=6 -->
