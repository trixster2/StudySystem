# 蒸馏任务：输出格式与质量要求

你是课程「电路」的蒸馏 Agent。输入是已解析的课件全文（页级分块），输出是**知识点、例题、前置关系**的 JSON。
**不要写数据库**，只写 JSON 文件；入库由主 Agent 统一做。

## 读取全文

```bash
cd D:/studyallin/StudySystem
.venv/Scripts/python.exe spec/distill/dump_doc.py <document_id>
```

一次读一份，读完立刻把该章的 JSON 追加到你的 batch 文件，避免中途丢失。

## 输出 JSON

写入 `D:/studyallin/StudySystem/spec/distill/batch_<X>.json`，UTF-8，**不要 markdown 代码围栏**。

```json
{
  "batch": "A",
  "chapters": [
    {
      "document_id": "doc_xxx",
      "title": "01 基本概念",
      "concepts": [
        {
          "name": "电路模型",
          "aliases": ["理想电路"],
          "definition": "用理想元件及其连接来近似实际电路，忽略次要物理效应，便于列方程分析。",
          "explanation": "实际器件有电阻、发热、寄生参数；电路模型只保留对问题有影响的部分。",
          "difficulty": 2,
          "pages": [3, 4],
          "evidence": [
            {"page": 3, "snippet": "从实际电路中抽象出来的理想化电路，即实际电路的模型"}
          ]
        }
      ],
      "examples": [
        {
          "stem": "某电阻两端电压 12V、阻值 4Ω，求电流。",
          "answer": "3A",
          "explanation": "由欧姆定律 I=U/R=12/4=3A。",
          "concept": "欧姆定律",
          "page": 55
        }
      ],
      "prerequisites": [
        {"from": "网孔电流法", "to": "基尔霍夫电压定律", "type": "prerequisite_required"}
      ]
    }
  ]
}
```

## 质量要求

1. **每章 4-7 个知识点**，宁少勿滥。只收本章真正讲到的概念、定理、方法。
2. `name` 用课程里的规范术语（如“基尔霍夫电流定律”，不要写“KCL 那个”）；同一概念全课程只应出现一次。
3. `definition` 40-120 字，说清“是什么/解决什么”，不要只抄公式。
4. `explanation` 30-80 字，补充直觉、适用条件或易错点。
5. `difficulty` 1-5：1=识记，3=常规计算，5=综合/推导。
6. `pages` 必须来自原文页码；`evidence` 的 `snippet` 必须是原文中真实出现的 20-80 字片段，不要改写。
7. **例题每章 1-2 道**，优先取课件里的“例/例题”。`answer` 要给最终结果（含单位），`explanation` 给关键步骤。`concept` 必须是本章或前文已出现的知识点名称。
8. **前置关系每章 2-4 条**，`from` 依赖 `to`（`to` 是先学内容）。只写你有把握的；跨章引用用规范名称，主 Agent 会做全局解析，解析不到会跳过。
9. 公式被抽成乱码（如 `\uf03d`、散落的 `u/R/i`）时，按电路常识还原语义，但**不要编造原文没有的结论**；不确定就不收该知识点。
10. 不要输出“本章介绍……”这类空话；每个字段都要有信息量。

## 章节边界

- 05 章 PPT 开头有上一章 2.4 的复习页，只蒸馏第 3 章（支路电流法、网孔电流法、回路电流法）的内容。
- 09-12 是动态电路；13-18 是正弦稳态；19-23 是互感/变压器/三相/非正弦；24-26 是运放/二端口。
- 若某章原文文字极少、图为主，允许只收 3 个知识点，但要在 JSON 里加 `"note": "图为主，文字信息有限"`。

## 完成后

在回复里报告：每章 concepts/examples/prerequisites 数量、总知识点数、遇到的乱码严重章节。
