# StudySystem 复审报告（改造后）

- 审计时间：2026-12-02
- 基线提交：`04870c5 重构为三服务器架构并接入真实电路课件`
- 审计范围：`core/`、`servers/`、`scripts/`、`ui/`、`tests/`、`spec/`、SQLite 实库、`D:\studyallin\电路` 课件
- 对照文档：`AUDIT_REPORT.md`（改造前基线，已被本报告取代）

---

## 0. 一页结论

**改造完成度约 85%。上一版的 3 个 P0 全部关闭，架构从“4 Server / 59 工具 / 3,872 行”收敛到“3 Server / 29 工具 / 2,040 行”。但仍有 6 个 P1，集中在“写入路径不校验”和“数据落位不一致”，不是架构问题，是收尾问题。**

| 维度 | 评分 | 依据 |
|---|---:|---|
| 架构与分层 | 9/10 | 3 Server 职责清晰，core 纯库，UI 只读 |
| 正确性与不变式 | 6.5/10 | 门禁可绕过、无外键、相似边不进图 |
| 数据卫生 | 5/10 | 11/25 文档路径错位，18 个课程目录只有 3 门课 |
| 测试有效性 | 8/10 | 25 项全绿，R1-R10 覆盖上版缺陷；新缺口未覆盖 |
| UI（作为产品） | 4/10 | 143 行 Streamlit 调试台，原始 JSON |
| **综合** | **7.3/10** | 可交付开发者继续用，不宜直接给最终用户 |

**三个硬事实：**

1. 真实课件 **25/26 入库**，第 5 章 `.ppt` 未入库；1120 页 → 1133 块，**知识点/题目/证据均为 0**。
2. `pytest` **25 passed**；`spec/run.py` **22/22 PASS**，封存哈希 `51af6ed4ac422792eb201c722961ec469c82f10497f6566d64aca44ecaf3fb6b`。
3. UI 是 `ui/app.py`（143 行）的 Streamlit 只读调试台，不是独立前端工程。

---

## 1. 改造验收（对照上一版报告）

| 上一版要求 | 现状 | 结论 |
|---|---|---|
| 3 个 Server：distill / rag / graph | 7 + 7 + 15 = 29 工具 | ✅ |
| 删除学习层 | `learning_server.py`、`learning_service.py`、`schemas.py` 已删 | ✅ |
| 工具 59 → 约 26 | 29（graph 多 3 个） | ✅ 基本达标 |
| 代码净减约 1,200 行 | 3,872 → 2,040（-47%） | ✅ |
| `init_db` 不清空 FTS | `CREATE ... IF NOT EXISTS`，`test_r1` 覆盖 | ✅ |
| 解析幂等 | `test_r2` 覆盖，二次解析不崩 | ✅ |
| `documents.doc_type` | 已加列、迁移、导入参数、过滤 | ✅ |
| `concepts.parent_id` | 已加列、防环、深度计算 | ✅ 但硬编码 3 层 |
| `relations.score` | 写入/返回/相似边使用 | ✅ |
| 相似边批量构建 | `build_similarity_edges` 幂等 | ✅ 但图谱不返回 |
| 顺序读全文 | `get_chunks` + `get_document_structure(full_text=True)` | ✅ |
| 迁移版本 | `user_version=1` | ✅ |
| 真实资料入库 | 25/26 | ⚠️ 缺 05 章 |
| UI 降级为调试台 | 143 行，只读 | ✅ 定位一致 |

---

## 2. P1 缺陷（6 项）

### P1-1 审核门禁可被创建接口绕过

`create_concept` / `create_question` 直接接受 `status="approved"`，不执行 `approve_*` 的校验。

- 位置：`core/services/graph_service.py:107-124`、`182-198`
- 复现（沙箱）：

```python
g.create_concept(course_id, "门禁绕过测试", definition="", status="approved")
# -> ACCEPTED, status=approved, definition=""

g.create_question(course_id, "绕过门禁的选择题", qtype="choice", status="approved")
# -> ACCEPTED, options=[], answer=""
```

- 影响：`approved` 是“可被信任”的信号，现在可由调用方自行声明；后续按 `status='approved'` 出题/组卷会拿到空定义、无选项的数据。
- 修复：`create_*` 只允许 `draft`；需要直接发布时显式调用 `approve_*`。或在 `create_*` 内复用同一套校验函数。
- 验收：`create_concept(..., status="approved", definition="")` 抛错；`create_question(..., qtype="choice", status="approved", options=[], answer="")` 抛错。

### P1-2 课程/端点无外键，幽灵数据可写入

`Concept.course_id`、`Question.course_id`、`Relation` 两端、`Evidence.document_id` 均无 `ForeignKey`；`create_*` 不校验课程存在。

- 位置：`core/models.py:75`、`95`、`121-124`、`142`
- 复现：

```python
g.create_concept("crs_不存在", "幽灵知识点")   # ACCEPTED
g.create_question("crs_不存在", "幽灵题目")    # ACCEPTED
r.add_evidence("crs_9910...", "concept", "con_不存在", doc_id, 1, "x")  # ACCEPTED
```

- 影响：跨课程隔离依赖调用方自觉；`list_concepts(course_id=...)` 永远查不到这些行，但全库统计会虚高。
- 修复：`create_concept/create_question` 先 `_require_course`；`add_evidence` 校验 subject 存在且同课程；`relations` 已校验端点，补齐 `Concept/Question` 的 FK 或写入校验。
- 验收：上述三行全部抛错。

### P1-3 `similar_to` 边不进入图谱

`get_concept_graph` 只处理两类边：`concept→concept`，以及 `target=question` 且 `source` 在 concept 集合内。`question↔question` 的 `similar_to` 两端都不在 concept 集合，整条边被丢弃。

- 位置：`core/services/graph_service.py:408-425`
- 复现：建 2 道相似题 → `build_similarity_edges` 写入 1 条 → `get_concept_graph(include_questions=True)` 返回 `edges=[]`。
- 影响：UI 图例里的橙色 `similar_to` 永远不会出现；“真题按相似度绑定”在图上不可见。
- 修复：`include_questions=True` 时，先把所有 `question` 端点补成节点，再统一加边；或单独返回 `similar_edges`。
- 验收：R13（见 §6）。

### P1-4 `doc_type` 枚举三处不一致

`DOC_TYPES` 只有 4 个值，但导入脚本和 UI 提供 8 个值。

- 位置：`core/services/document_service.py:19`；`scripts/import_courseware.py:56-58`；`ui/app.py:73-75`
- 复现：`import_document(..., doc_type="homework")` → `doc_type 必须是 ['answer','courseware','exam','other'] 之一`。
- 影响：`python scripts/import_courseware.py --doc-type homework` 会对每个文件失败；UI 选 `homework/textbook/lecture/note/formula` 检索恒为 0。
- 修复：统一枚举来源（从 `document_service.DOC_TYPES` 生成 choices），或把 8 类正式纳入模型。
- 验收：脚本 `--help` 的 choices 与 `DOC_TYPES` 完全一致。

### P1-5 11/25 文档的 `storage_path` 与 `course_id` 错位

- 现状：`documents` 中 11 条记录（16-26 章）的 `course_id=crs_9910...`，但 `storage_path=courses/crs_{另一ID}/raw/...`。
- 磁盘：18 个课程目录，DB 只有 3 门课；15 个目录在 DB 中无对应课程，其中 11 个仍被上述文档引用，4 个完全无引用（`crs_21ff...`、`crs_56f6...`、`crs_7f77...`、`demo_course`），属导入失败残留。
- 影响：
  - `parse_document` 把解析产物写到 `courses/{course_id}/parsed/`，raw 却在另一个目录，同一文档两份归属；
  - 备份/迁移按课程目录打包时会漏文件；
  - 删除课程时无法按目录级联清理。
- 修复：一次性数据修复脚本，把 raw 移入 `courses/{course_id}/raw/` 并更新 `storage_path`；清理无主目录；之后在 `import_document` 内断言 `storage_path` 前缀等于 `courses/{course_id}/`。
- 验收：R16。

### P1-6 第 5 章 `.ppt` 未入库，且友好报错不可达

- 文件：`D:\studyallin\电路\05 支路电流、网孔和回路电流法.ppt`（1,802,240 B，OLE 旧格式）。
- 现状：`ALLOWED_SUFFIXES` 不含 `.ppt`，`document_service.py:73-74` 先抛“不支持的文件类型: .ppt”；`:75-76` 的“请另存为 .pptx”永远不触发。
- 影响：26 章缺 1 章，且是“支路电流/网孔/回路电流法”这类后续章节的前置方法章。
- 修复：把 `.ppt` 加入可识别后缀但在 `import_document` 内单独拦截；或用 PowerPoint COM / LibreOffice 转 `.pptx` 后导入。
- 现状补充：本机未装 LibreOffice，但检测到 `C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE`，可离线转换。

---

## 3. P2 缺陷（8 项）

| 编号 | 问题 | 位置 | 影响 / 修复 |
|---|---|---|---|
| P2-1 | FTS 先 `LIMIT 500` 再按课程过滤 | `rag_service.py:105-122` | 多课程时前 500 条可能被其他课程占满，导致本课程“查不到”；应把 `course_id/doc_type/document_id` 下推到 SQL |
| P2-2 | `add_evidence` 不校验 subject 存在 | `rag_service.py:209-231` | 与 docstring 不符；证据可指向不存在的知识点/题目 |
| P2-3 | `index_document` 每块 2 次独立连接 | `rag_service.py:18-30` | 1120 块 ≈ 2240 次连接；应单事务批量写 |
| P2-4 | 解析先提交 chunks 再写 FTS | `document_service.py:163-171` | FTS 失败留下“已解析未索引”半状态；应同事务或失败回滚状态 |
| P2-5 | 层级上限硬编码 3 层 | `graph_service.py:80` | `MAX_CONCEPT_DEPTH = 3` 是产品判断，不是不变式；应由配置/Agent 决定 |
| P2-6 | `get_relations` 只能按 concept 过滤 | `graph_service.py:376-391` | 无法直接查“这道题关联了哪些知识点”，只能绕图谱/前置链 |
| P2-7 | `questions_fts` 是死索引 | `graph_service.py:195-197` | 无任何查询接口使用，仍在写入；删表或补检索接口 |
| P2-8 | 死结构：`processing_jobs`、`meta_json`、`MASTERY_THRESHOLD` | `models.py:51,149-161`；`config.py:24` | 无读写；删除或明确保留理由 |

---

## 4. 数据现状：导入了什么、结构是什么

### 4.1 导入链路

```
课程「电路」crs_9910d61fe6314bd5
  └─ 25 documents（doc_type=courseware）
       └─ 1120 pages
            └─ 1133 chunks（约 1 页 = 1 块）
                 └─ chunks_fts 1128 行（缺 5 行，来自 demo 文档）
```

| 指标 | 数值 |
|---|---:|
| 真实课件文件 | 26（25 PDF + 1 PPT） |
| 已入库 | 25（全部 PDF） |
| 未入库 | 1（05 章 `.ppt`） |
| 总页数 | 1,120 |
| 总块数 | 1,133（含 3 份 demo 的 13 块） |
| 真实课件总字数 | 189,387 |
| 页均字数 | 169 |
| `heading` 非空 | 5 / 1,133 |
| 含公式私用区乱码的块 | 736 |
| 知识点 / 题目 / 证据（真实课程） | 0 / 0 / 0 |

### 4.2 单文档结构

```json
{
  "document_id": "doc_4f26058e4327d761",
  "doc_type": "courseware",
  "title": "26 二端口网络函数及等效电路",
  "page_count": 52,
  "chunks": [
    {
      "chunk_index": 0,
      "page_number": 1,
      "heading": "",
      "content": "南京理工大学电光学院\n电路\n..."
    }
  ]
}
```

**结论：结构是“文档 → 页级分块”，没有章/节层级。** 原因：

- PDF 解析器 `_parse_pdf` 把 `heading` 固定为空串（`document_service.py:186-192`）；
- 每页文本 169 字，远低于 `_split_page` 的 1200 字阈值，所以一页恰好一块；
- 公式被 PyMuPDF 抽成私用区字符（如 `\uf03d` 代表“＝”），736 块受影响；
- 图表、电路图、波形图不在文本层，检索不到。

这对蒸馏的含义：Agent 能按页读全文、能定位页码，但**看不到图、读不准公式、没有小节边界**。知识点抽取只能依赖文字叙述，例题/电路图需要人工或视觉模型补。

### 4.3 知识层现状

| 课程 | 文档 | 页数 | 知识点 | 题目 |
|---|---:|---:|---:|---:|
| 电路（真实） | 25 | 1,120 | 0 | 0 |
| 电路理论（演示） | 1 | 5 | 5 | 5 |
| 演示课程：电路基础 | 2 | 8 | 4 | 1 |

真实课程的知识层是空的。系统已经具备“读全文 → 写 draft → 审核”的工具链，但还没有跑过一轮蒸馏。

### 4.4 第 5 章 PPT

- 文件格式：OLE 复合文档（`.ppt`），不是 `.pptx`；
- 当前导入器直接拒绝；
- 本机有 PowerPoint，可转 `.pptx` 后导入；
- 转换前该章在库中完全缺失，`06 节点电压法` 的前置链会断。

---

## 5. UI 现状

- 文件：`ui/app.py`，143 行，Streamlit 1.67；
- 启动：`.venv/Scripts/python -m streamlit run ui/app.py`；
- 定位：只读调试台，5 个页面（总览 / 文档 / 检索 / 知识图谱 / 题目）；
- 没有独立前端工程，没有构建步骤，没有路由。

| 页面 | 能看到什么 | 问题 |
|---|---|---|
| 总览 | 4 个指标卡 | 默认选第一门课（demo），首屏是 1 文档/5 知识点，不是真实 25 份 |
| 文档 | 文档列表 + 展开 JSON + 解析/索引按钮 | JSON 直接铺开，无分页；无导入入口 |
| 检索 | 查询 + doc_type + 原始 JSON | doc_type 下拉 8 值中 4 个非法；结果无高亮 |
| 知识图谱 | Graphviz 图 + 前置链 + 知识点表 | 真实课程 0 节点；相似边不显示 |
| 题目 | 题目列表 + 构建相似边 | 真实课程 0 题 |

截图见 `spec/ui_real_overview.png`、`spec/ui_docs.png`、`spec/ui_search.png`、`spec/ui_graph.png`。

---

## 6. 建议修复顺序

| 顺序 | 事项 | 预计 | 验收 |
|---|---|---|---|
| 1 | 门禁收口：`create_*` 只允许 draft，复用 `approve_*` 校验 | 0.5d | R11 |
| 2 | 课程/端点校验：`_require_course` + evidence subject 校验 | 0.5d | R12、R15 |
| 3 | 图谱补 `similar_to`；`get_relations` 支持 `subject_type/subject_id` | 0.5d | R13 |
| 4 | 统一 `doc_type` 枚举（脚本/UI/服务） | 0.2d | R14 |
| 5 | 数据修复：重挂 11 条 `storage_path`、清 4 个无主目录、`rebuild_fts()` | 0.5d | R16 |
| 6 | 05 章 `.ppt` 转 `.pptx` 并导入、解析、索引 | 0.2d | 26/26 |
| 7 | 检索过滤下推 + 批量索引事务 | 1d | 压测 |
| 8 | UI：默认选真实课程、结果分页/折叠、枚举同步 | 0.5d | 手测 |

### 新增回归用例

| 编号 | 断言 |
|---|---|
| R11 | `create_concept(status="approved", definition="")` 抛错；`create_question(status="approved", qtype="choice", options=[], answer="")` 抛错 |
| R12 | 不存在的 `course_id` 建知识点/题目抛错 |
| R13 | `get_concept_graph(include_questions=True)` 包含 `similar_to` 边，且两端都在 `nodes` |
| R14 | `import_document(doc_type="homework")` 与脚本 choices 行为一致（要么都支持，要么都拒绝） |
| R15 | `add_evidence` 指向不存在的 subject 抛错 |
| R16 | 所有 `documents.storage_path` 以 `courses/{course_id}/` 开头 |

### 完成定义（DoD）

- 26/26 课件入库，05 章可检索；
- 真实课程至少完成一轮蒸馏：知识点 > 0、题目 > 0、每条有 evidence；
- `pytest` ≥ 31 项全绿；`spec/run.py --strict` 退出码 0；
- 图谱能显示 `prerequisite_*`、`tested_by`、`similar_to` 三类边；
- `documents` 无路径错位，课程目录数 = DB 课程数。

---

## 7. 附：本轮审计复现命令

```bash
cd D:/studyallin/StudySystem

# 现状基线
.venv/Scripts/python -m pytest tests/ -q
.venv/Scripts/python spec/run.py

# 数据现状
.venv/Scripts/python - <<'PY'
import sqlite3
c = sqlite3.connect("database/studysystem.db")
print(c.execute("select count(*) from documents").fetchone())
print(c.execute("select count(*) from chunks").fetchone())
print(c.execute("select count(*) from chunks_fts").fetchone())
print(c.execute("select count(*) from concepts").fetchone())
PY

# UI
.venv/Scripts/python -m streamlit run ui/app.py --server.port 8501
```
