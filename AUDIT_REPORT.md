# StudySystem 审计报告（交付开发）

| 项 | 内容 |
|---|---|
| 审计对象 | `D:\studyallin\StudySystem`（git `ff84bdf` + 2 个未提交改动） |
| 审计日期 | 2026-12-01 |
| 交付对象 | 接手改造的开发者 |
| 需求来源 | 项目所有者口述的四层模型（见 §1） |
| 审计方式 | 全量代码阅读 + SQLite 只读检查 + 26 条可执行需求（`spec/`）+ 隔离沙箱复现 |
| 总体结论 | 方向正确，但**层边界错位、蒸馏层缺结构件、学习层过度实现**。建议 3 个 Server、26 个工具、补 2 个字段、净减约 1,200 行 |

---

## 0. 一页结论

### 必须改（P0）

1. **删除学习层**：`study-learning` 12 个工具、`learning_service.py` 462 行、UI 学习中心 243 行。它替 Agent 做诊断、讲解、判分、掌握度、复习计划，与"学习层只跟 Agent 交互"直接冲突。
2. **课件/真题不分**：`documents` 没有 `doc_type`，两类资料走同一套 import/parse/extract，无法按类型分流。
3. **相似度只算不存**：`similar_to` 只存在于类型枚举，没有任何写入方；`relations.score` 字段刚加，但接口不接收、不返回，是死字段。
4. **知识点没有金字塔**：只有前置 DAG，没有父子层级；`knowledge_service` 开头明说"只处理前置，不处理层级"。
5. **例题不是实体**：`extract_examples` 只返回 JSON，不落库、不关联知识点。
6. **两个运行阻断**：`init_db` 每次启动清空 FTS 索引；同一文档二次解析必抛 `AttributeError`。

### 目标形态

- **3 个 MCP Server**：`study-distill` / `study-rag` / `study-graph`（知识+联系合一）。交互层就是 MCP 本身，不再单独一个 Server。
- **工具 59 → 26**：删 37、加 4。
- **Schema 只加 2 个新字段**：`documents.doc_type`、`concepts.parent_id`；同时接通已有 `relations.score`（旧库需补列）。
- **净减约 1,200 行**：删除约 1,350 行，新增约 150 行算子。

### 不要做

- 不要引入向量库、付费 LLM、OCR 依赖。
- 不要在 Server 内做抽取、分类、判分、讲解、掌握度——这些是 Agent 的职责。
- 不要为"真题卷""例题"新建表：前者是 `doc_type=exam` 的 document，后者是 `qtype=example` 的 question。
- 不要把"层级"和"前置"混成一种关系：层级是树（`parent_id`），前置是 DAG（`relations`）。

---

## 1. 需求基线（所有者口述）

### 1.1 四层模型

1. **蒸馏层**：输入课件和真题，按课程分开；课件产出知识点和部分例题；真题做拆分和分类；所有真题按相似度绑定；真题与知识点关联；知识点有金字塔层级；不会某个知识点时，可以先学前置知识点，最终形成知识网络。
2. **RAG 层**：分块、检索、证据溯源。
3. **知识层 + 联系层**（算作一层）：知识点、题目、关系网络。
4. **交互层**：任意 Agent 通过 MCP 交互。

### 1.2 补充约束

- 学习层不要太复杂，只跟 Agent 交互。
- MCP 不应限制 Agent；Agent 能完美处理的事，不要用代码一层层叠。

### 1.3 本报告采用的判定原则

| 编号 | 原则 | 含义 |
|---|---|---|
| D1 | 代码保证**不变式** | 唯一 ID、外键、无环、幂等、原文只读、路径安全、draft/approved 门禁 |
| D2 | 代码提供**事实与原子操作** | 文档/分块/知识点/题目/关系/证据的读写 |
| D3 | 代码提供**确定性算子** | 分块、索引、相似度批量建边 |
| D4 | **判断与生成归 Agent** | 抽取、分类、讲解、判分、掌握度、复习计划、优先级解读 |

判定用语：**匹配** = 符合原则；**半成品** = 骨架在但不可用；**缺失** = 没有；**错位/过度** = 代码做了不该它做的事。

---

## 2. 现状盘点

### 2.1 代码规模

| 模块 | 行数 | 说明 |
|---|---:|---|
| `core/services/document_service.py` | 571 | 导入、解析、蒸馏抽取、校验 |
| `core/services/knowledge_service.py` | 506 | 知识点、题目、关系、考频、优先级 |
| `core/services/learning_service.py` | 462 | 诊断、讲解、练习、判分、掌握度、计划 |
| `core/services/rag_service.py` | 290 | 索引、检索、证据、相似题 |
| `core/models.py` | 188 | 10 张业务表 |
| `core/schemas.py` | 141 | **全项目无引用（死代码）** |
| `servers/*.py` | 711 | 4 个 FastMCP Server，59 个工具 |
| `ui/app.py` | 243 | Streamlit 界面 |
| `tests/*.py` | 328 | 13 个测试函数 |
| 其他 | 432 | config/database/storage/ids/scripts |
| **合计** | **3,872** | |

### 2.2 数据库现状

- 文件 224 KB，`PRAGMA user_version = 0`（无迁移版本）。
- 1 门课程、1 份文档、5 个知识点、5 道题、8 条关系、3 条证据、5 个分块。
- `chunks_fts = 0`、`questions_fts = 0`（seed 曾建索引，被后续 `init_db` 清空）。
- `mastery = 0`、`learning_events = 0`。
- `relations` 实际列缺 `score`，与 `models.py` 不一致。

### 2.3 资产现状

- `D:\studyallin\电路`：26 份、88.4 MB（25 PDF + 1 旧版 `.ppt`），**入库 0 份**。
- `05 支路电流、网孔和回路电流法.ppt` 为 OLE 复合文档（`D0CF11E0`），`python-pptx` 无法读取，`SUPPORTED_EXTENSIONS` 也不含 `.ppt`。
- 工作区 5 个课程目录，数据库只有 1 门课；4 个是测试/seed 残留（含 `_smoke.txt`）。
- git 跟踪 39 个文件，其中 `courses/` 下 9 个生成物；`database/*.db` 被 `.gitignore` 排除，克隆后无法复现课程记录。

### 2.4 测试现状

- `pytest tests/` 16 项全绿（13 个函数，参数化展开 4 项）。
- 未覆盖：`init_db` 幂等、二次解析、`document_id` 过滤、`count` 自洽、`top_k`。
- 因此 §4 中 5 个缺陷在全绿状态下长期存在。

---

## 3. 层对齐矩阵

| 层 | 要求 | 代码现状 | 判定 |
|---|---|---|---|
| 蒸馏 | 课件/真题按课程分类 | `course_id` 贯穿全链路 | 匹配 |
| 蒸馏 | 课件与真题分流 | `Document` 无 `doc_type`，同一套管道 | 缺失 |
| 蒸馏 | 课件产出知识点 | `extract_concepts` 规则抽取，`definition` 恒为空 | 半成品 |
| 蒸馏 | 课件产出例题 | `extract_examples` 只返回 JSON，不落库 | 缺失 |
| 蒸馏 | 真题拆分 | `extract_questions` 正则切分，`qtype` 恒为 choice | 半成品 |
| 蒸馏 | 真题分类 | 只有 `year` 字符串，无试卷/章节/题型分类 | 缺失 |
| 蒸馏 | 真题按相似度绑定 | 只有查询时 Jaccard，`similar_to` 无写入方 | 缺失 |
| 蒸馏 | 真题关联知识点 | `link_question_concept` + `tested_by`，人工可用 | 匹配 |
| RAG | 分块带页码 | `Chunk.page_number`，解析时记录 | 匹配 |
| RAG | 检索 | FTS5 + LIKE；启动清空、过滤/计数有 bug | 半成品 |
| RAG | 证据溯源 | `evidence` 表 + `trace_evidence` | 匹配 |
| RAG | Agent 顺序读全文 | `structure` 只给 120 字 preview，`get_chunks` 无游标 | 缺失 |
| 知识+联系 | 知识点/题目/关系 CRUD | 22 个工具，覆盖完整 | 匹配 |
| 知识+联系 | 前置学习网络 | 前置 DAG + 防环 + 学习路径 | 匹配 |
| 知识+联系 | 知识点金字塔 | 无 `parent_id`，README 明说不处理层级 | 缺失 |
| 知识+联系 | 知识网络可视化 | `get_concept_graph` 存在，但题目边悬空 | 半成品 |
| 交互 | 任意 Agent 走 MCP | 4 个 stdio Server、59 工具、统一错误契约 | 匹配 |
| 交互 | 远程 Agent | 仅本地 stdio，无 SSE/HTTP/鉴权 | 待决策 |
| 交互 | 学习层只跟 Agent 交互 | 12 个学习工具自建家教逻辑 | 过度/错位 |

---

## 4. 缺陷清单

### P0-01 学习层越位（产品结构问题）

- **现象**：服务端实现诊断、模板讲解、练习生成、启发式判分、贝叶斯掌握度、复习计划、期末总结，共 12 个工具。
- **证据**：`servers/learning_server.py:33-139`；`core/services/learning_service.py:54-462`；`ui/app.py:183-221`；`config/mcp_client_example.json:18-21`。
- **影响**：与"学习层只跟 Agent 交互"直接冲突；Agent 只能接受写死的判分阈值和掌握度公式，无法按题型/课程调整。
- **修复**：删除 Server、Service、UI 学习页；从 config/tests/README 移除；`mastery`、`learning_events` 表可保留为空表或一并删除（当前 0 行）。
- **验收**：MCP 配置只剩 3 个 Server；Agent 用 `get_concept` + `get_relations` + `search_chunks` + `get_chunks` 即可完成诊断、讲解、练习、判分。

### P0-02 课件与真题不分

- **现象**：`Document` 无类型字段；`import_document` 对两类文件走同一路径；`extract_concepts` 会在真题上跑，`extract_questions` 会在课件上跑。
- **证据**：`core/models.py:35-53`；`core/services/document_service.py:53-84`；`servers/distill_server.py:52-58`。
- **影响**：无法按类型分流流水线；检索无法只查课件或只查真题；统计口径混在一起。
- **修复**：加 `documents.doc_type`（`courseware/exam/answer/other`），导入时校验，列表/检索支持过滤。
- **验收**：分别导入课件与真题，`list_documents(doc_type=...)` 与 `search_chunks(doc_type=...)` 结果正确隔离。

### P0-03 相似度"绑定"没有实现

- **现象**：`search_similar_questions` 每次查询时算 Jaccard，不写库；`similar_to` 只在枚举里；`relations.score` 刚加到模型，但 `add_relation` 不收、`_relation_dict` 不返回。
- **证据**：`core/services/rag_service.py:260-290`；`core/services/knowledge_service.py:47-55, 201-240`；`core/models.py:124`；`git diff core/models.py core/database.py`。
- **影响**：真题之间没有持久关系，Agent 每次都要全量重算；无法按"相似真题"导航。
- **修复**：实现 `build_similarity_edges(course_id, threshold, top_k)`；`add_relation` 增加 `score` 参数并写入/返回；相似边按 `(min_id, max_id)` 规范化方向，保证幂等。
- **验收**：同一课程连续建边两次，边数不变；`score` 在 `[0,1]`；跨课程不产生边；`get_relations(relation_type="similar_to")` 可查。

### P0-04 知识点没有金字塔层级

- **现象**：`Concept` 只有 `difficulty`，没有父子关系；前置关系是 DAG，不是树。
- **证据**：`core/models.py:70-85`；`core/services/knowledge_service.py:1-6`。
- **影响**：无法表达"章 → 节 → 知识点"的金字塔；Agent 只能看到扁平的 concept 列表。
- **修复**：加 `concepts.parent_id`（同课程、非自环、无环）；深度按需计算，**不落库**，避免两级真相。
- **验收**：三层树可创建；`get_concept`/`list_concepts` 返回 `depth`；设置成环父子被拒绝；`get_concept_graph` 含 `parent_of` 合成边。

### P0-05 例题不是一等实体

- **现象**：`extract_examples` 只返回内存列表，不写库、不关联知识点、无证据。
- **证据**：`core/services/document_service.py:422-431`；全项目无 `examples` 表或 `qtype=example`。
- **影响**：课件蒸馏出的例题无法被 Agent 检索、复用、关联。
- **修复**：复用 `questions`，`qtype='example'`；新增关系类型 `illustrates`（concept → question）或复用 `related`，建议前者。
- **验收**：创建例题并按知识点查询；例题不进入真题相似度建边。

### P0-06 检索索引每次启动被清空

- **现象**：`init_db()` 先 `DROP TABLE chunks_fts/questions_fts` 再重建；四个 Server 启动即调用。
- **证据**：`core/database.py:55-56`；`servers/*.py:19`。
- **影响**：重启后检索全空；`generate_lesson` 误报"未检索到资料"；seed 建好的索引也会丢。
- **修复**：改为 `CREATE VIRTUAL TABLE IF NOT EXISTS`，启动绝不清索引；分词器变更时走显式 `rebuild_fts()` 管理操作。
- **验收**：`index_document` 后连续调用 `init_db` 两次，`chunks_fts` 行数不变；重启 Server 后检索仍命中。

### P0-07 同一文档二次解析必然崩溃

- **现象**：`select(Chunk.id)` 的标量结果被当成 `Chunk` 对象取 `.id`。
- **证据**：`core/services/document_service.py:141-144`；沙箱复现 `AttributeError: 'str' object has no attribute 'id'`。
- **影响**：UI/Agent 重新解析即失败，文档停留在旧分块。
- **修复**：`s.scalars(select(Chunk)).all()` 或 `s.execute(select(Chunk.id)).scalars().all()`；删除旧分块后再建，保持幂等。
- **验收**：同一文档连续解析两次，`chunks`/`pages` 一致，无重复分块。

### P1 级问题

| 编号 | 问题 | 证据 | 修复 |
|---|---|---|---|
| P1-01 | `search_hybrid` 忽略 `document_id` | `rag_service.py:131` 调 `_like_search` 未传该参数 | 传参；或随工具收敛删除 hybrid |
| P1-02 | 短查询 `count=0` 但 `results` 非空 | `rag_service.py:76-77` | `count=len(results)` |
| P1-03 | Agent 无法顺序读全文 | `document_service.py:311-328` 只给 120 字；`rag_service.py:150-159` 只有 `top_k` | 加 `get_chunks(offset, limit)`；`structure` 支持 `full_text` |
| P1-04 | 蒸馏产物不可用 | `definition=""`（`document_service.py:391-395`）；`qtype="choice"`（`478-482`）；答案错贴（`495-506`） | 删除 `extract_*`，由 Agent 写 draft；服务端在 `approve` 时校验必填 |
| P1-05 | 结论型接口写死权重 | 优先级 0.5/0.2/0.3（`knowledge_service.py:480`）；hybrid 0.5（`rag_service.py:142-145`）；掌握度（`learning_service.py:66-74`）；论述 0.5（`235-239`） | 删除或只返回原始计数，让 Agent 解释 |
| P1-06 | 知识图谱有悬空边 | `knowledge_service.py:311-321`：nodes 只有 concept，edges 含 `tested_by` 指向 question | 默认只返回 concept-concept 边；`include_questions=True` 时补 question 节点 |
| P1-07 | 关系写入不校验同课程、不返回 score | `knowledge_service.py:201-240` | 校验两端 `course_id` 一致；补 score 读写 |
| P1-08 | schema 漂移无迁移版本 | `database.py:66-70`；`user_version=0` | 建 `migrations` 列表 + `user_version`；迁移前备份 |
| P1-09 | 真实资产 0 入库、`.ppt` 不支持 | 26 份资料 / 1 条 demo 文档；OLE 头 | 批量导入脚本；`.ppt` 转 `.pptx` 或明确拒绝并提示 |
| P1-10 | 仓库跟踪生成物、数据不可复现 | 39 跟踪文件中 9 个 `courses/` 生成物；DB 被忽略；4 个孤儿课程目录 | `git rm --cached courses/`；`courses/` 整目录忽略；seed 改为写 `STUDYSYSTEM_HOME` |
| P1-11 | 测试盲区 | 13 个测试函数，未覆盖 5 个已复现缺陷 | 增加 §10 的回归用例 |

### P2 级问题

- **P2-01**：UI 上传落盘到 `indexes/_upload_tmp` 且不清理（`ui/app.py:67-70`）。
- **P2-02**：`core/schemas.py` 141 行全项目无引用，死代码。
- **P2-03**：README 称"9 张业务表"，实际 10 张；工具清单未含 `add_evidence`。
- **P2-04**：`update_concept` 以空字符串表示"不更新"，无法清空字段（`knowledge_server.py:48-64`）。
- **P2-05**：无数据库备份/恢复流程。

---

## 5. 目标架构

### 5.1 分层与职责

```
Agent（Claude Desktop / Cherry Studio / 自研）
        │  MCP（stdio）
        ├── study-distill   课程 / 文档类型 / 解析 / 顺序读全文
        ├── study-rag       索引 / 检索 / 证据
        └── study-graph     知识点 / 题目 / 关系 / 层级 / 相似边
                │
             core/（纯 Python 库：存储、事务、索引、算子、不变式）
                │
        SQLite + courses/{raw,parsed}
```

| 层 | 负责 | 不负责 |
|---|---|---|
| 蒸馏 | 课程、`doc_type`、导入、解析、分块、顺序读全文 | 抽取知识点/题目（Agent） |
| RAG | 索引、检索、证据写入/溯源 | 生成答案、融合排序权重 |
| 知识+联系 | 知识点、题目、关系、层级、相似边、审核门禁 | 判分、掌握度、学习计划 |
| 交互 | MCP 工具契约与错误格式 | 业务判断 |
| core | 不变式、事务、存储、算子 | 产品决策 |

### 5.2 目录调整

```
servers/
  distill_server.py      # 7 工具
  rag_server.py          # 5 工具
  graph_server.py        # 14 工具（由 knowledge_server.py 改名，MCP 名 study-graph）
core/
  config.py  database.py  models.py  storage.py  ids.py
  migrations.py          # 新增：user_version 迁移
  services/
    document_service.py
    rag_service.py
    graph_service.py     # 由 knowledge_service.py 改名（可选，减少概念混用）
ui/                      # 默认删除；若保留，仅作调试台，不承载学习逻辑
```

---

## 6. 工具面收敛：59 → 26

### 6.1 study-distill（16 → 7）

| 工具 | 动作 | 关键变化 |
|---|---|---|
| `create_course(name, description="")` | 保留 | — |
| `list_courses()` | 保留 | — |
| `import_document(course_id, file_path, doc_type, title="")` | 修改 | `doc_type` 必填，避免默认误标；`.ppt` 明确拒绝并提示转换 |
| `list_documents(course_id="", doc_type="")` | 修改 | 新增类型过滤 |
| `parse_document(document_id)` | 保留 | 必须幂等，二次解析不崩 |
| `get_document_structure(document_id, offset=0, limit=50, full_text=True)` | 修改 | 支持分页与全文，不再只给 120 字 preview |
| `get_parse_status(document_id)` | 保留 | — |

删除（9）：`parse_image`、`extract_concepts`、`extract_formulas`、`extract_examples`、`extract_questions`、`extract_answers`、`validate_concepts`、`validate_questions`、`list_jobs`。

> 抽取交给 Agent：`list_documents(doc_type=exam)` → `get_chunks` → `create_question(status="draft")`。校验前移到写入/审核时。
>
> 图片：既然删除 `parse_image`，`storage.ALLOWED_SUFFIXES` 也要移除图片后缀，或在 `import_document` 明确拒绝；否则会出现"能导入、不能解析"的死路。

### 6.2 study-rag（9 → 5）

| 工具 | 动作 | 关键变化 |
|---|---|---|
| `search_chunks(query, course_id="", doc_type="", document_id="", top_k=10)` | 新增 | 合并 `search_keyword` + `search_hybrid`；返回原始分数，不做 0.5 融合 |
| `get_chunks(document_id, offset=0, limit=20)` | 新增 | 顺序读全文，替代 `retrieve_chunks`/`get_adjacent_chunks`/`retrieve_document_context` |
| `index_document(document_id)` | 保留 | 幂等重建 |
| `add_evidence(course_id, subject_type, subject_id, document_id, page_number, snippet, chunk_id="")` | 新增 | 服务已存在，但从未暴露为 MCP 工具 |
| `trace_evidence(subject_type, subject_id)` | 保留 | — |

删除（7）：`search_keyword`、`search_hybrid`、`retrieve_chunks`、`get_adjacent_chunks`、`retrieve_document_context`、`search_similar_questions`、`list_documents`（与 distill 重复）。

### 6.3 study-graph（22 → 14）

| 工具 | 动作 | 关键变化 |
|---|---|---|
| `create_concept(course_id, name, parent_id="", aliases_json="[]", definition="", explanation="", difficulty=3, status="draft", source_type="manual")` | 修改 | 新增 `parent_id`；校验同课程/无环 |
| `update_concept(concept_id, ...)` | 修改 | 支持显式清空；支持改父节点并校验环 |
| `get_concept(concept_id)` | 修改 | 返回 `depth`、`parent_id` |
| `list_concepts(course_id="", status="", parent_id="", roots_only=False, limit=200)` | 修改 | 支持按父节点/根节点查询 |
| `approve_concept(concept_id)` | 保留 | 审核时校验 `definition` 非空 |
| `create_question(course_id, stem, qtype="choice", options_json="[]", answer="", explanation="", year="", source_document_id="", status="draft")` | 修改 | `qtype` 增加 `example` |
| `get_question(question_id)` | 保留 | — |
| `list_questions(course_id="", status="", qtype="", source_document_id="", year="", limit=200)` | 修改 | 支持按题型/真题卷/年份过滤 |
| `approve_question(question_id)` | 修改 | 审核时校验选项/答案/知识点关联 |
| `add_relation(course_id, source_type, source_id, target_type, target_id, relation_type, score=0.0, evidence="", source="manual")` | 修改 | 新增 `score`；校验两端同课程 |
| `remove_relation(relation_id)` | 保留 | — |
| `get_relations(course_id="", subject_type="", subject_id="", relation_type="")` | 修改 | 通用端点过滤，替代 `concept_id` 专用参数 |
| `get_concept_graph(course_id, include_questions=False)` | 修改 | 默认不返回悬空的题目边；节点带 `depth`/`parent_id` |
| `build_similarity_edges(course_id, threshold=0.5, top_k=5, rebuild=True)` | 新增 | 批量写 `similar_to` + `score`，幂等 |

删除（9）：`add_prerequisite`、`get_prerequisites`、`get_learning_path`、`link_question_concept`、`get_concept_questions`、`find_similar_questions`、`analyze_exam_coverage`、`calculate_exam_frequency`、`calculate_exam_priority`。

> 前置关系仍用 `add_relation(relation_type="prerequisite_required")`；查询用 `get_relations(subject_id=...)`；防环逻辑留在 `add_relation` 内部，这是不变式，不是判断。

### 6.4 study-learning（12 → 0）

整层删除：`diagnose_concept`、`generate_lesson`、`generate_practice`、`evaluate_answer`、`submit_answer`、`update_mastery`、`get_learning_progress`、`get_learning_history`、`get_next_learning_step`、`generate_revision_plan`、`get_high_priority_concepts`、`generate_exam_summary`。

### 6.5 汇总

| Server | 现在 | 目标 | 删除 | 新增 |
|---|---:|---:|---:|---:|
| study-distill | 16 | 7 | 9 | 0 |
| study-rag | 9 | 5 | 7 | 3 |
| study-graph | 22 | 14 | 9 | 1 |
| study-learning | 12 | 0 | 12 | 0 |
| **合计** | **59** | **26** | **37** | **4** |

---

## 7. 数据模型与迁移

### 7.1 Schema 变更（最小集）

```sql
-- v1
ALTER TABLE documents ADD COLUMN doc_type VARCHAR(20) NOT NULL DEFAULT 'other';
CREATE INDEX IF NOT EXISTS ix_documents_course_type ON documents(course_id, doc_type);

ALTER TABLE concepts ADD COLUMN parent_id VARCHAR(40);
CREATE INDEX IF NOT EXISTS ix_concepts_parent ON concepts(parent_id);

-- 旧库补齐（models.py 已有，库中缺失）
ALTER TABLE relations ADD COLUMN score FLOAT DEFAULT 0.0;

PRAGMA user_version = 1;
```

`doc_type` 取值：`courseware` / `exam` / `answer` / `other`。

**不新增 `concepts.level` 列**：深度用递归 CTE 或父链遍历计算。理由：避免"parent_id 改了、level 没改"的两级真相；知识点规模在千级以内，计算成本可忽略。

**不新增表**：
- 真题卷 = `doc_type='exam'` 的 document；题目用 `source_document_id` 归属。
- 例题 = `qtype='example'` 的 question；用 `illustrates` 关系连到知识点。

**金字塔按单亲树建模**：每个知识点最多一个 `parent_id`。若未来需要"一个知识点属于多个上层"，再改为 `relations` 的 `parent_of` 边，不要现在预留。

### 7.2 数据回填

| 字段 | 规则 |
|---|---|
| `documents.doc_type` | 现有 demo 文档 → `courseware`；无法判断 → `other`，不猜 |
| `concepts.parent_id` | 全部 `NULL`（初始为森林，由 Agent/人工建树） |
| `relations.score` | 默认 `0.0`；只有 `similar_to` 有意义 |

### 7.3 必须由代码保证的不变式

| 不变式 | 规则 |
|---|---|
| `doc_type` 枚举 | 只接受四个值，导入时校验 |
| 层级树 | `parent_id` 必须同课程、非自环、祖先链无环；深度 ≤ 64 防御 |
| 前置 DAG | 沿用现有 `_would_cycle`，仅对 `prerequisite_*` 生效 |
| 关系端点 | 两端必须存在，且 `course_id` 一致（当前缺失） |
| 相似边 | 同一课程内；`(min_id, max_id)` 规范方向；`score ∈ [0,1]` |
| 审核门禁 | concept 需 `definition`；choice 需 options+answer；fill/calc/essay 需 answer；真题需至少一条 `tested_by`；例题需至少一条 `illustrates` |
| 证据 | `subject` 存在；`document` 存在；带 `chunk_id` 时属于同一文档且页码一致 |
| 索引 | 启动不 DROP；`index_document` 幂等；重建走显式 `rebuild_fts()` |
| 文件 | 原文只读、副本可校验、路径限制在 `DATA_HOME` |
| ID | `<前缀>_<16位hex>` 稳定唯一 |

### 7.4 迁移流程

1. 备份：复制 `database/studysystem.db`（含 `-wal`/`-shm`）到 `database/backup/`。
2. 新增 `core/migrations.py`：`MIGRATIONS = [(1, migrate_v1)]`，事务内执行并写 `PRAGMA user_version`。
3. `init_db()` 顺序：`create_all` → `migrate` → `ensure_fts`（`IF NOT EXISTS`）。
4. 在数据库副本上先跑一遍迁移，再跑 `pytest` 与 `spec/run.py`。
5. 旧库升级失败时保留备份，禁止原地重试。

---

## 8. 关键算子规格

### 8.1 `build_similarity_edges`

- **范围**：同课程、`qtype != 'example'`、`stem` 非空。
- **分词**：`re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+")`，长度 ≥ 2，转小写。
- **相似度**：Jaccard = `|A∩B| / |A∪B|`。
- **建边**：每题取 `score >= threshold` 的前 `top_k` 个邻居。
- **方向**：规范为 `min(id) → max(id)`，避免双向重复。
- **幂等**：`rebuild=True` 时先删除该课程全部 `similar_to` 边，再写入；重复执行边数不变。
- **字段**：`relation_type='similar_to'`，`score=round(jaccard, 4)`，`evidence='jaccard=0.62'`，`source='algorithm'`（新增取值，`String` 列无需迁移；若不想扩枚举可暂用 `ai_extracted`）。
- **返回**：`{course_id, threshold, top_k, created, removed, duration_ms}`。
- **声明**：这是词面相似度，不是语义相似度；`score` 供 Agent 再排序，不得当作正确率。

### 8.2 层级

- 创建/改父：校验父存在、同课程、非自身、祖先链无环。
- `depth`：根为 0，子为父 + 1；`get_concept`/`list_concepts` 返回计算值。
- `get_concept_graph`：节点含 `depth`/`parent_id`；合成 `parent_of` 边；默认不输出指向 question 的边，`include_questions=True` 时才补 question 节点。
- 不提供级联删除；当前无删除知识点接口，若后续新增，需先处理子节点。

### 8.3 `search_chunks`

- 查询词元 ≥ 3 字符走 FTS5 `trigram`；否则走 `LIKE` 兜底。
- 过滤：`course_id`、`doc_type`、`document_id` 三者都必须生效（当前 hybrid 漏 `document_id`）。
- 返回：`{query, mode, count, results[]}`，`count == len(results)`。
- 每条结果：`chunk_id, document_id, filename, doc_type, page_number, heading, content, score`。
- 不做多路分数融合；`score` 为 bm25 取负或 LIKE 命中次数，语义在 `mode` 中说明。

### 8.4 `get_chunks`

- 按 `chunk_index` 升序；`offset`/`limit` 分页；返回 `total`。
- 每条含完整 `content`、`page_number`、`heading`。
- 这是 Agent 蒸馏的主读接口，必须能读到全文，不截断。

### 8.5 索引与解析

- `parse_document`：删除旧 chunks → 写新 chunks → 提交 → `index_document`。
- `index_document`：先删该文档旧 FTS 行，再插入；重复调用行数稳定。
- `init_db`：只 `CREATE ... IF NOT EXISTS`；分词器升级时由 `rebuild_fts()` 显式重建。
- 所有 FTS 写操作失败不得静默吞掉（当前 `except: pass` 会掩盖索引缺失）。

### 8.6 审核门禁

- `approve_concept`：`definition` 非空。
- `approve_question`：`stem` 非空；`choice` 需非空 options + answer；`fill/calc/essay` 需 answer；真题需至少一条 `tested_by`，例题需至少一条 `illustrates`。
- `create_*` 默认 `draft`；Agent 产出不直接进正式库。

### 8.7 真题分类口径

不新增 `category` 字段，分类由四个现有维度组合：

| 维度 | 字段 | 说明 |
|---|---|---|
| 试卷 | `questions.source_document_id` | 指向 `doc_type='exam'` 的 document |
| 年份 | `questions.year` | 字符串，允许空 |
| 题型 | `questions.qtype` | `choice/fill/calc/essay/example` |
| 知识点 | `relations(tested_by)` | concept → question，可多对多 |

Agent 用 `list_questions(source_document_id=..., qtype=..., year=...)` 做分类浏览；服务端不实现"分类器"。

---

## 9. 实施阶段

> 原则：先补地基与不变式，再删代码；每一步都可独立回滚。不要在一个提交里同时改 schema 和删层。

### Phase 1 — 地基（schema + 不变式 + 两个运行阻断）

**改动文件**
- `core/models.py`：`documents.doc_type`、`concepts.parent_id`；确认 `relations.score`。
- `core/database.py`：去掉 `DROP TABLE ..._fts`；`IF NOT EXISTS`；调用迁移。
- `core/migrations.py`（新增）：`user_version` + v1 迁移。
- `core/services/document_service.py`：`import_document` 接收 `doc_type`；修二次解析；`get_document_structure` 支持分页/全文。
- `core/services/rag_service.py`：新增 `search_chunks`、`get_chunks`；修 `count`、`document_id` 过滤；FTS 写失败不静默。
- `core/services/knowledge_service.py`：`parent_id` 校验与 `depth`；`add_relation` 收 `score`、校验同课程；`get_concept_graph` 去悬空边。
- `tests/`：补 §10 回归用例。

**验收**
```bash
.venv/Scripts/python -m pytest tests/ -q
.venv/Scripts/python spec/run.py --only B1,C1,C2,E3 --strict
```
预期：B1/C1/C2/E3 转绿；新增 N1/N4/N5/N6 检查通过。

**回滚**：恢复 `database/backup/` 下的 DB 副本；`git revert` 本阶段提交。

### Phase 2 — 瘦身（删学习层、抽取与分析）

**改动文件**
- 删除 `servers/learning_server.py`、`core/services/learning_service.py`、`core/schemas.py`。
- `ui/app.py`：删除，或仅保留"资料/知识浏览"调试页（不含学习逻辑）。
- `document_service.py`：删除 `extract_*`、`parse_image`、`validate_*`、`list_jobs`。
- `rag_service.py`：删除 `search_keyword`、`search_hybrid`、`retrieve_chunks`、`get_adjacent_chunks`、`retrieve_document_context`、`search_similar_questions`。
- `knowledge_service.py`：删除 `get_learning_path`、`analyze_exam_coverage`、`calculate_exam_frequency`、`calculate_exam_priority`、`add_prerequisite`、`get_prerequisites`、`get_concept_questions`。
- `servers/distill_server.py`、`rag_server.py`、`knowledge_server.py`：按 §6 收敛；`knowledge_server.py` 改名 `graph_server.py`，MCP 名 `study-graph`。
- `config/mcp_client_example.json`：只留 3 个 Server。
- `requirements.txt`：删除 `streamlit`（若 UI 删除）。
- `tests/`：删除学习层用例；MCP 启动测试改为 3 个 Server。
- `README.md`、`spec/`：同步更新。

**验收**
```bash
grep -rn "study-learning\|learning_service" --include=*.py --include=*.json .
.venv/Scripts/python spec/run.py --list      # 应为 26 条工具契约对应的需求
.venv/Scripts/python spec/run.py --strict
```
预期：无残留引用；3 个 Server 可启动；工具数 26；`--strict` 退出码 0。

**回滚**：`git revert`；本阶段不动数据。

### Phase 3 — 资产与仓库

**改动文件**
- `scripts/import_courseware.py`（新增）：扫描 `D:/studyallin/电路`，按 `doc_type=courseware` 批量导入 + 解析 + 索引；输出成功/失败清单。
- `scripts/seed_demo.py`：改为写入 `STUDYSYSTEM_HOME`，不再用相对 `courses/demo_course`；demo 文档 `doc_type=courseware`；补一棵 2 层知识点树；证据检索从 `search_keyword` 改为 `search_chunks`。
- `.gitignore`：加入 `courses/`；`git rm --cached` 已跟踪的 9 个生成物。
- `README.md`：表数量 9→10、工具清单、层级/类型说明。

**验收**
- 26 份资料：25 份入库成功，1 份 `.ppt` 明确报"需转换为 .pptx"。
- 随机抽 3 章检索，能命中并带页码。
- 全新克隆后执行 `seed_demo.py`，课程/文档/题目可复现。

**回滚**：恢复 DB 备份；删除 `courses/` 重新生成。

### Phase 4 — 可选：远程 MCP

仅在"任意 Agent"包含云端/远程 Agent 时做：加 SSE/HTTP 传输与 token 鉴权。本地 Claude Desktop / Cherry Studio 不需要，保持 stdio。

---

## 10. 验收与回归

### 10.1 现有 spec 的处置

| 处置 | 需求 ID | 原因 |
|---|---|---|
| 保留 16 条 | A1-A6、B1-B3、C1、C2、C4、D3、E1-E3 | 资产完整性、解析幂等、检索、防环、接口契约仍适用 |
| 作废 10 条 | B4、B5、C3、D1、D2、D4、D5、D6、D7、E4 | 依赖 `extract_*`、相似题查询或学习层，随层删除 |
| 新增 6 条 | N1 `doc_type` 分流、N2 例题实体、N3 真题卷/分类、N4 相似边持久化、N5 层级、N6 顺序读全文 | 所有者模型中的结构件，原清单未覆盖 |

> `spec/` 更新后哈希会变化，这是预期行为；更新完重新封存并记录新哈希。

### 10.2 必须新增的回归用例

| 编号 | 用例 | 断言 |
|---|---|---|
| R1 | `init_db` 连续两次 | `chunks_fts` 行数不变 |
| R2 | 同一文档解析两次 | `chunks`/`pages` 一致，无重复 |
| R3 | 2 字中文检索 | `count == len(results)` |
| R4 | 不存在的 `document_id` 检索 | 结果为空（keyword 与 hybrid/合并后接口） |
| R5 | `get_concept_graph` | 每条边的两端都在 `nodes` 中 |
| R6 | 跨课程 `add_relation` | 被拒绝 |
| R7 | `build_similarity_edges` 连续两次 | 边数稳定，`score` 在 `[0,1]` |
| R8 | 三层父子成环 | 被拒绝 |
| R9 | `doc_type` 过滤 | 课件/真题结果隔离 |
| R10 | 审核门禁 | 缺定义/缺选项/无关联的记录不能 approved |

### 10.3 完成定义（DoD）

- 3 个 Server 启动，工具总数 26，README 清单一致。
- `pytest` 全绿；`spec/run.py --strict` 退出码 0。
- 真实资料 25/26 入库，检索有页码、有证据。
- 数据库中不存在悬空关系/证据；`user_version=1`。
- 无 `study-learning`、`extract_*`、`schemas.py` 残留引用。

---

## 11. 风险与约束

| 风险 | 处理 |
|---|---|
| 迁移损坏真实库 | 迁移前复制 DB（含 wal/shm）；先在副本跑；失败即回滚 |
| 删除工具破坏现有 Agent 配置 | 一次性切换到 3 Server；本项目单用户，不做兼容别名 |
| 删除 UI 影响 `requirements.txt` | 同步移除 `streamlit`；保留纯 CLI/MCP 运行 |
| 相似度被误当语义相似 | 返回 `score` 与 `mode`，文档明确"词面 Jaccard，非正确率" |
| `doc_type` 回填猜错 | 只把 demo 标为 `courseware`，其余 `other`，由使用者重标 |
| 层级与前置混淆 | 层级只走 `parent_id`；前置只走 `relations`；两者不共用字段 |
| 删除 `extract_*` 后无离线批处理 | 如确需批处理，放 `scripts/` 调 core 函数，不暴露 MCP |
| spec 哈希变化 | 更新后重新封存；旧哈希仅用于历史对照 |

**硬约束**
- 不引入向量库、付费 API、OCR 依赖。
- 不改原始课件文件；所有副本在 `courses/<course>/raw/`。
- 不删除 `database/`、`courses/` 之外的用户数据。
- 所有 schema 变更必须可重复执行（幂等迁移）。

---

## 12. 待决策

1. **UI 去留**：删除，还是保留为只读调试台（不含学习逻辑）？
2. **远程 MCP**：只服务本地 Agent（stdio），还是要 SSE/HTTP + 鉴权？
3. **`mastery` / `learning_events` 表**：随学习层删除，还是保留空表以备将来？
4. **例题关系类型**：新增 `illustrates`，还是复用 `related`？（建议前者）
5. **`.ppt` 处理**：离线转 `.pptx` 后导入，还是直接拒绝并提示？
6. **文件改名**：`knowledge_server.py` → `graph_server.py` 是否接受（会影响 MCP 配置与文档）？

---

## 13. 附录

### 13.1 文件变更清单

| 文件 | 动作 |
|---|---|
| `core/models.py` | 修改：`doc_type`、`parent_id` |
| `core/database.py` | 修改：去 DROP、接迁移 |
| `core/migrations.py` | 新增 |
| `core/services/document_service.py` | 修改 + 删除抽取/校验/图片/任务列表 |
| `core/services/rag_service.py` | 修改 + 删除冗余检索 |
| `core/services/knowledge_service.py` | 修改 + 删除学习路径/考频/优先级 |
| `core/services/learning_service.py` | 删除 |
| `core/schemas.py` | 删除（死代码） |
| `servers/distill_server.py` | 修改：7 工具 |
| `servers/rag_server.py` | 修改：5 工具 |
| `servers/knowledge_server.py` | 改名 `graph_server.py`，14 工具 |
| `servers/learning_server.py` | 删除 |
| `ui/app.py` | 删除或降级 |
| `tests/` | 重写学习层用例，补 R1-R10 |
| `scripts/seed_demo.py` | 修改：`DATA_HOME`、`doc_type`、层级示例 |
| `scripts/import_courseware.py` | 新增 |
| `scripts/mcp_client_demo.py` | 修改：指向 `graph_server.py`，示例工具改为 `list_concepts` |
| `config/mcp_client_example.json` | 修改：3 Server |
| `README.md` | 修改：架构、工具、表数量、层级说明 |
| `requirements.txt` | 修改：移除 streamlit |
| `spec/` | 修改：16 保留 + 6 新增，重新封存 |
| `.gitignore` | 修改：忽略 `courses/` |

### 13.2 复现命令

```bash
cd D:/studyallin/StudySystem

# 备份
cp database/studysystem.db database/studysystem.db.bak

# 现状回归（改造前基线）
.venv/Scripts/python -m pytest tests/ -q
.venv/Scripts/python spec/run.py

# 单条复现
.venv/Scripts/python spec/run.py --only B1,C1,C2,E3

# 改造后门禁
.venv/Scripts/python spec/run.py --strict
```

### 13.3 审计证据摘要

- 26 条需求：21 PASS / 5 FAIL（B1、C1、C2、D7、E3）。
- 14 条缺陷：P0×3、P1×6、P2×4、P3×1（旧口径）；本报告按新模型重排为 P0×7、P1×11、P2×5。
- 沙箱复现值：二次解析 `AttributeError`；`init_db` 后 FTS 5→0；`search_keyword("电路")` `count=0/results=4`；`search_hybrid` 传不存在 `document_id` 仍返回 3 条；`top_k=1` 返回 5 条。
- 资产：26 份 / 88.4 MB / 0 入库；1 份 OLE `.ppt` 不支持。
