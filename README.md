# StudySystem MCP 数据底座

把课程资料蒸馏为可追溯的知识网络，为学习 Agent 提供原文、分块与关系查询。
**系统本身不做教学、不做 UI 交互**——交互层就是 MCP，判断与讲解由调用它的 Agent 完成。

## 架构（三个 MCP Server，共 29 个工具）

| Server | 职责 | 工具数 |
|---|---|---|
| `study-distill` | 课程、文档导入（doc_type 分流）、解析状态、文档结构 | 7 |
| `study-rag` | 分块索引（FTS5）、顺序读全文、证据溯源 | 7 |
| `study-graph` | 概念/题目 CRUD、审核门禁、关系网络、前置链、相似题候选 | 15 |

已删除：学习层（判分/掌握度/路径/诊断/备考计划）与学习 UI。Agent 需要这些能力时自行实现并直接读写库。

## 核心约定

- **课程隔离**：所有知识/题目/关系按 `course_id` 隔离，跨课程匹配无效。
- **审核门禁**：`draft → approved` 由 Agent 判断后调用 `approve_*`；approved 知识点须有定义，approved 题目须有答案，approved 例题（`qtype=example`）须有 `illustrates` 关系。
- **证据溯源**：`evidence` 记录 document/chunk/page/snippet，Agent 回查原文。
- **真题结构**：试卷 `doc_type='exam'`；题目带 `source_document_id`/`year`/`qtype`，支持按来源/年份/题型过滤。
- **层级**：`concepts.parent_id` 最多 3 层；`relations` 中 concept→concept 的 `prerequisite_required` 是 DAG（禁环），`similar_to` 是题↔题的候选边（`build_similarity_edges` 生成，中文 bigram+Jaccard，标注 `算法评分`，非正确率）。
- **前置链**：`get_prerequisite_chain(question_id|concept_id)` 返回做题/学概念前需补齐的知识点，按拓扑序（先学后用）排列，含定义/解析——Agent 据此组织讲解。
- **图谱**：`get_concept_graph` 返回节点+边，供图形化展示（UI 调试台用 Graphviz 渲染）。
- **顺序读全文**：`get_chunks` 按 chunk_index 分页返回全文，供 Agent 分批消化。

## 快速开始

```bash
pip install -r requirements.txt
python scripts/import_courseware.py            # 导入 courses/_assets 真实资料
python scripts/import_courseware.py --parse    # 可选：导入后立即解析+索引
python scripts/seed_demo.py                    # 写入演示数据
python -m pytest tests/ -q                     # 测试
python spec/run.py --strict                    # 需求验收
streamlit run ui/app.py                        # 只读调试台（可选）
```

MCP 客户端配置见 `config/mcp_client_example.json`。

## 数据目录

```
StudySystem/
├── database/studysystem.db   # SQLite + FTS5(trigram)
├── courses/<course>/raw/     # 原始文件副本
├── indexes/                  # 预留
├── config/                   # MCP 客户端配置示例
└── logs/
```

## 目录

- `servers/` — distill / rag / graph 三个 MCP Server
- `core/` — config、models、database、migrations、storage、ids、services
- `spec/` — 可执行需求清单（A/B/C/D/E/N 类）
- `ui/app.py` — 只读调试台
- `scripts/` — import_courseware（真实资料）、seed_demo、mcp_client_demo
