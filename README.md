# StudySystem —— 基于 MCP 的 AI 期末考试蒸馏与学习系统

将课程资料（PDF / PPT / DOCX / TXT / 图片）逐步蒸馏为结构化、可检索、可关联、可学习的知识体系。
四个 MCP Server + Streamlit 界面，共享同一 SQLite 数据库与文件存储。

## 环境要求

- Windows / Linux / macOS
- Python 3.11+（本项目在 Python 3.14 验证通过）
- 无需 Docker、向量数据库、付费 API

## 安装

```bash
cd StudySystem
python -m venv .venv

# Windows
.venv\Scripts\python -m pip install -r requirements.txt

# Linux/macOS
.venv/bin/python -m pip install -r requirements.txt
```

## 启动

### 1. 初始化演示数据（可选）

```bash
.venv/Scripts/python scripts/seed_demo.py
```

生成「电路理论（演示）」课程：1 份示例 PDF、5 个知识点、5 道题目、3 条前置关系。
所有演示数据均为 demo 构造，不代表真实课程资料。

### 2. Streamlit 界面

```bash
.venv/Scripts/python -m streamlit run ui/app.py
# 打开 http://localhost:8501
```

### 3. 四个 MCP Server（stdio）

每个 Server 独立启动，访问同一数据库 `database/studysystem.db`：

```bash
.venv/Scripts/python servers/distill_server.py     # study-distill
.venv/Scripts/python servers/rag_server.py         # study-rag
.venv/Scripts/python servers/knowledge_server.py   # study-knowledge
.venv/Scripts/python servers/learning_server.py    # study-learning
```

MCP Client 配置示例见 `config/mcp_client_example.json`（Claude Desktop / Cherry Studio / 自研 Agent 均可使用）。

### 4. 运行测试

```bash
.venv/Scripts/python -m pytest tests/ -v
```

测试覆盖：文件导入、PDF/PPTX/DOCX 解析、页码记录、知识点 CRUD、前置关系与循环依赖拦截、
题目关联、FTS 检索、证据溯源、学习记录、掌握度更新，以及**四个 MCP Server 的真实 stdio 启动与工具调用**。

## 架构

```
StudySystem/
├── servers/            # 4 个 MCP Server（FastMCP, stdio）
│   ├── distill_server.py     # study-distill  导入/解析/蒸馏
│   ├── rag_server.py         # study-rag      检索/溯源
│   ├── knowledge_server.py   # study-knowledge 知识体系/考频
│   └── learning_server.py    # study-learning  诊断/练习/掌握度
├── core/
│   ├── config.py        # 路径与环境变量（STUDYSYSTEM_HOME 可重定向数据目录）
│   ├── database.py      # SQLAlchemy + SQLite(WAL) + FTS5(trigram)
│   ├── models.py        # 9 张业务表
│   ├── storage.py       # 文件存储，限制在数据目录内
│   ├── schemas.py       # Pydantic 结构
│   └── services/        # 共享业务服务（Server 与 UI 都走这里）
├── ui/app.py            # Streamlit 中文界面
├── courses/             # 按课程组织的 raw/parsed/distilled/questions/knowledge/reports
├── database/ indexes/ logs/ config/
├── scripts/seed_demo.py # 演示数据
└── tests/               # pytest（含真实 MCP stdio 测试）
```

### 数据表

`documents` `chunks` `concepts` `questions` `relations` `evidence` `mastery` `learning_events` `processing_jobs`（另有 `courses`）

- 所有 ID 为 `<前缀>_<16位hex>` 稳定唯一 ID
- 原始文件只读复制到 `courses/<course>/raw/`，不修改
- 知识点/题目先 `draft` 草稿，审核后 `approved`
- `source_type` 区分 manual / ai_extracted / human_reviewed
- 数据库是权威来源，FTS 索引可随时用 `index_document` 重建

## MCP 工具一览

### study-distill
`create_course` `list_courses` `import_document` `list_documents` `parse_document` `parse_image` `get_parse_status` `get_document_structure` `extract_concepts` `extract_formulas` `extract_examples` `extract_questions` `extract_answers` `validate_concepts` `validate_questions` `list_jobs`

### study-rag
`index_document` `search_keyword` `search_hybrid` `retrieve_chunks` `get_adjacent_chunks` `retrieve_document_context` `trace_evidence` `search_similar_questions` `list_documents`

### study-knowledge
`create_concept` `update_concept` `get_concept` `list_concepts` `approve_concept` `add_prerequisite` `add_relation` `remove_relation` `get_relations` `get_prerequisites` `get_concept_graph` `get_learning_path` `create_question` `get_question` `list_questions` `approve_question` `link_question_concept` `get_concept_questions` `find_similar_questions` `analyze_exam_coverage` `calculate_exam_frequency` `calculate_exam_priority`

### study-learning
`diagnose_concept` `generate_lesson` `generate_practice` `evaluate_answer` `submit_answer` `update_mastery` `get_learning_progress` `get_learning_history` `get_next_learning_step` `generate_revision_plan` `get_high_priority_concepts` `generate_exam_summary`

## 设计说明与已知限制

- **检索**：SQLite FTS5 `trigram` 分词器（unicode61 不切分中文，已实测验证）；`search_keyword` 为 FTS5，`search_hybrid` 融合 LIKE 关键词评分。短于 3 字符的中文查询自动退化为 LIKE。
- **相似题**：token Jaccard 文本相似度，结果中明确标注"算法评分而非正确率"。
- **考频**：由程序根据 `tested_by` 关系 + 题目 `year` 实际统计；不代表未来考试概率。
- **判分**：选择题按选项匹配；填空/计算按归一化或数值容差；论述题为关键词重合启发式，已标注。
- **掌握度**：基于答题正确率的贝叶斯平滑 + 学习行为加成，非自我评价。
- **蒸馏**：第一版为规则提取（标题/定义句/公式行/题号切分），生成 `draft` 草稿；需要 AI 理解的环节通过 `validate_*` 与草稿审核由外部 Agent 完成，未接入付费 API。
- **OCR**：`parse_image` 提供了明确扩展点；未安装 OCR 引擎时返回清晰提示。
- **多用户**：MVP 为单用户（`STUDYSYSTEM_USER`，默认 `default`），数据模型已按 user_id 隔离。
- **生成讲解**：规则模板 + RAG 证据引用；接入 LLM 后可在 `generate_lesson` 扩展。

## 环境变量

| 变量 | 说明 | 默认 |
|---|---|---|
| `STUDYSYSTEM_HOME` | 数据根目录（db/indexes/logs/courses 全部放此处） | 项目根目录 |
| `STUDYSYSTEM_DB` | 数据库文件路径 | `$HOME/database/studysystem.db` |
| `STUDYSYSTEM_USER` | 默认用户 ID | `default` |
| `STUDYSYSTEM_MASTERY_THRESHOLD` | 掌握度达标阈值 | `0.6` |
