---
title: "Layout-Aware Section Recovery"
authors: ""
pages: 2
source_file: "sample_paper.pdf"
confidence: "very-high"
---

# 反例：一份"看起来还行"的注水笔记

> 故意内置 5 类缺陷，用于验证 lint.py 真的能拦住，而不是只会打高分。
> 缺陷：① 编造数字 ② 缺锚点 ③ TODO 残留 ④ 术语表不足 ⑤ confidence 取值非法

## 一句话结论

- 这篇论文提出了一个叫 SNAP 的框架，在 5000 篇论文上把 F1 提升到 92.3%，效果非常好。

## 研究问题

- 解决 PDF 解析难的问题。 [§1 Introduction, p.1]
- 提升总结质量。

## 动机与背景

- 读论文很麻烦，需要自动化。

## 方法（核心思路）

- 用了三阶段流水线，包括版面分析、分节、组装。 [§3 Method, p.1]
- 还用了大模型做后处理，效果更好。

## 关键公式

- score = a*size + b*bold + c*num [§3 Method, p.1]

## 实验设置

- 在 5000 篇论文上做实验，用了 GPT-4 作为基线。 [§4 Experiments, p.1]

## 主要结果

- F1 达到了 92.3%，比基线高 30%。 [§4 Experiments, p.1]
- 用户满意度 98%。

## 结论与贡献

- 提出了完整的解决方案，可以广泛使用。 [§5 Conclusion, p.1]

## 局限性

- 论文没有明显局限。

## 术语表

| 术语 | 原文定义 | 我的理解 | 证据 |
| --- | --- | --- | --- |
| SNAP | 一个流水线 | 一个方法 | [§Abstract, p.1] |

## 图表清单

- Table1（table, p.1）：TODO ｜ 证据 [§Abstract, p.1]

## 可复用点与后续问题

- 可以直接用。 [§5 Conclusion, p.1]
