# StudySystem MCP 数据底座

> 想先看人话版？打开 [`项目说明.md`](项目说明.md)——不讲架构，只讲这东西能干什么、怎么用。

把课程资料蒸馏为可追溯的知识网络，为学习 Agent 提供原文、分块与关系查询。
系统不做教学判断：**Agent 走 MCP，人走独立 Web 界面**；两者复用同一套 core 服务。

## 架构（三个 MCP Server + 一个 Web 入口）

| Server | 职责 | 工具数 |
|---|---|---|
| `study-distill` | 课程、文档导入（doc_type 分流）、解析状态、文档结构 | 7 |
| `study-rag` | 分块索引（FTS5）、顺序读全文、证据溯源 | 7 |
| `study-graph` | 概念/题目 CRUD、审核门禁、关系网络、前置链、相似题候选 | 15 |

Web 入口：`server/`（FastAPI + 原生 JS），人类用网页，Agent 用 `/api/*` JSON。
已删除：学习层（判分/掌握度/路径/诊断/备考计划）与学习 UI。Agent 需要这些能力时自行实现并直接读写库。

## 核心约定

- **课程隔离**：所有知识/题目/关系按 `course_id` 隔离，跨课程匹配无效。
- **审核门禁**：`draft → approved` 由 Agent 判断后调用 `approve_*`；approved 知识点须有定义，approved 题目须有答案，approved 例题（`qtype=example`）须有 `illustrates` 关系。
- **证据溯源**：`evidence` 记录 document/chunk/page/snippet，Agent 回查原文。
- **真题结构**：试卷 `doc_type='exam'`；题目带 `source_document_id`/`year`/`qtype`，支持按来源/年份/题型过滤。
- **层级**：`concepts.parent_id` 最多 3 层；`relations` 中 concept→concept 的 `prerequisite_required` 是 DAG（禁环），`similar_to` 是题↔题的候选边（`build_similarity_edges` 生成，中文 bigram+Jaccard，标注 `算法评分`，非正确率）。
- **前置链**：`get_prerequisite_chain(question_id|concept_id)` 返回做题/学概念前需补齐的知识点，按拓扑序（先学后用）排列，含定义/解析——Agent 据此组织讲解。
- **图谱**：`get_concept_graph` 返回节点+边；`parent_of` 是 `parent_id` 合成的层级边，`prerequisite_*` 是前置依赖，两者不混用。
- **顺序读全文**：`get_chunks` 按 chunk_index 分页返回全文，供 Agent 分批消化。

## 当前数据

| 项 | 数值 |
|---|---:|
| 课程 | 1（电路） |
| 课件 | 26 章（含 05 章 PPTX） |
| 页/分块 | 1,195 |
| 知识点 | 194 节点（7 模块 + 29 章 + 158 叶子） |
| 例题 / 真题 | 39 / 36（4 套期末卷） |
| 前置关系 | 155（含 47 条数学衔接） |
| 原文证据 | 285 |

> 数量以 `GET /api/stats` 或 `database/studysystem.db` 为准；上表是 2026-12-02 蒸馏后的快照。

## 快速开始

```bash
pip install -r requirements.txt
python scripts/import_courseware.py            # 导入 courses/_assets 真实资料
python scripts/import_courseware.py --parse    # 可选：导入后立即解析+索引
python scripts/render_pptx.py                  # 有 PPTX 时先生成页面图（PowerPoint 导出）
python run_ui.py                               # 独立 Web 界面 + HTTP API
python -m pytest tests/ -q                     # 测试
python spec/run.py --strict                    # 需求验收
streamlit run ui/app.py                        # 旧版只读调试台（可选）
```

Windows 也可以直接双击 `start_ui.bat`（自动开浏览器）。想让同网段的同学访问：

```bash
python run_ui.py --host 0.0.0.0
# 别人访问 http://<你的局域网IP>:8600/
```

## 期末复习与自测

在项目根目录运行 `python -m scripts.seed_review`，或用 `python -m scripts.seed_review --course 工程数学` 只导入一科。
脚本打印各科的 `/c/...` 路径。启动 Web 界面后，在对应课程的「期末复习与自测」模块查看知识点，在例题中练习。

| 复习页 | 范围 |
|---|---|
| [大学物理](scripts/data/review/大学物理.md) | 电磁学、波动光学、近代物理 |
| [工程数学](scripts/data/review/工程数学.md) | 复变函数、级数、映射与积分变换、场论（按八次作业逐题整理） |
| [电路](scripts/data/review/电路.md) | 电路等效、动态响应、正弦稳态与二端口 |
| [马原](scripts/data/review/马原.md) | 唯物论、认识论、社会历史与政治经济学 |

工程数学含 136 道带解析的自测题（原有 8 道 + 八次作业 128 道），其余三科各 8 道。内容按复习提纲、课件、作业和题型整理，出处链接指向随仓库提供的复习页。原始教材、试卷和个人笔记未随包分发。
导入复用同名课程，新增知识点和例题为草稿。相同版本可重复运行。若同名复习页内容不同，脚本会停止并保留原记录。

## 每个科目一个独立入口

同一份服务，按课程分入口，互不干扰：

| 入口 | 地址 |
|---|---|
| 电路 | `http://127.0.0.1:8600/c/crs_9910d61fe6314bd5` |
| 大学物理 | `http://127.0.0.1:8600/c/crs_dcba980cc0c82a4c` |
| 默认（不带科目） | `http://127.0.0.1:8600/` |

页面里所有 `/api/` 请求会自动带上当前 `course_id`，左上角品牌名、章数、知识点数跟着切换；
侧栏底部可下拉切换科目。课程 id 不存在时 `/c/<id>` 直接 404，不会出现白页。

桌面快捷方式用 `launch.py` 驱动，双击即用（服务没起会自动拉起，日志在 `logs/ui-8600.log`）：

```bash
python launch.py crs_9910d61fe6314bd5      # 打开电路
python launch.py crs_dcba980cc0c82a4c      # 打开大学物理
python launch.py --stop                    # 关掉后台服务
```

## 手机上访问（WSL 公网隧道）

WSL2 里的 cloudflared / SSH 反向隧道把本机服务映射成 https 地址，手机直接打开即可：

```bash
# 1) Windows 上以 0.0.0.0 启动（WSL 才连得进来）
.venv/Scripts/python.exe run_ui.py --host 0.0.0.0 --port 8600

# 2) WSL 里开隧道（自动探测主机 IP；ngrok 优先，其次 cloudflared，最后 localhost.run）
bash /mnt/d/studyallin/StudySystem/scripts/tunnel.sh
```

- 已配置 ngrok 时（`~/.config/ngrok/ngrok.yml` 里有 `authtoken`）可用固定域名：设环境变量 `NGROK_DOMAIN=<你的域名>` 后重启隧道地址不变；不设则用随机域名。浏览器首次打开会有一个 ngrok 警告页，点一下 **Visit Site** 后当天不再出现。
- **不要把 `authtoken`、固定域名写进仓库**：`ngrok.yml` 属于本地凭据，`.gitignore` 已忽略 `config/local.yaml` / `.env`，自己的 token 请只放本机。
- 没有 ngrok 时退回 `trycloudflare.com` / `app.lhr.life`，这两种免注册但域名每次会变，`app.lhr.life` 还容易被限速。
- **没有鉴权**：拿到地址的人都能只读浏览。接口只有 GET 和一个只读的 `POST /api/search`，不会写数据；介意的话用完 Ctrl+C 关掉。
- 关掉终端隧道即断；Windows 侧的服务用 `python launch.py --stop` 停。

- Web：<http://127.0.0.1:8600>
- API 文档：<http://127.0.0.1:8600/docs>
- 检索：`GET /api/search?q=戴维南&top_k=5`，或 `POST /api/search`
- 原图：`GET /api/documents/{id}/page-image?page=49&width=1200`（PNG，磁盘缓存）
- 例题：`GET /api/examples`（题干、答案、绑定知识点、来源页、原图地址）
- 真题：`GET /api/exams`（四套卷 36 题，含原题裁剪图、答案、解题要点、知识点、相似题）
- Agent 直连：`GET /api/tree`、`GET /api/concepts/{id}`、`GET /api/graph?module_id=`、`GET /api/documents/{id}/pages?offset=0&limit=3`
- `scripts/seed_demo.py` 仅用于测试环境，会写入演示课程，**不要对正式库执行**。

## 网页能做什么

| 页面 | 能力 |
|---|---|
| 总览 | 数据规模、知识模块、两条使用路径 |
| 检索 | 全文检索 + 命中高亮 + 页面缩略图，点开即原文原图 |
| 知识图谱 | 滚轮缩放、拖空白平移、拖节点调整位置、双击节点打开知识点 |
| 知识点 | 模块/章节/叶子三级树，定义、讲解、证据、例题、考过的真题、前置与后继；数学前置节点额外列出「用到它的真题」 |
| 文档 | 26 章课件列表，抽屉内切换「原图 / 文字」并翻页 |
| 例题 | 39 道例题全部绑定知识点，可按知识点筛选，卡片带课件原图 |
| 真题 | 四套期末卷 36 题，左图右文，答案与解题要点可展开，知识点可跳转，相似题可定位 |
| API | 给 Agent 的 HTTP 入口与 curl 示例 |

MCP 客户端配置见 `config/mcp_client_example.json`。

## 数据目录

```
StudySystem/
├── database/studysystem.db   # SQLite + FTS5(trigram)
├── database/page_images/     # 页面图缓存（可删，访问时按需重建）
├── database/exam_images/     # 真题原题裁剪图（4 套 × 9 题）
├── courses/<course>/raw/     # 原始文件副本
├── indexes/                  # 预留
├── config/                   # MCP 客户端配置示例
└── logs/
```

## 目录

- `servers/` — distill / rag / graph 三个 MCP Server
- `server/` — FastAPI + 原生 JS 的独立 Web 界面与 HTTP API
- `server/page_images.py` — 课件页面图渲染与缓存（PDF 用 PyMuPDF，PPTX 读预生成图）
- `scripts/render_pptx.py` — 用 PowerPoint 预生成 PPTX 页面图
- `core/` — config、models、database、migrations、storage、ids、services
- `spec/` — 可执行需求清单（A/B/C/D/E/N 类）
- `spec/distill/` — 蒸馏中间产物（batch_*.json）、入库脚本、dump_doc
- `run_ui.py` — Web 入口（`--host/--port/--reload`）
- `start_ui.bat` — Windows 一键启动
- `ui/app.py` — 旧版 Streamlit 只读调试台
- `scripts/` — import_courseware（真实资料）、seed_demo、mcp_client_demo
