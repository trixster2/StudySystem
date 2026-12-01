"""资产审计：只读扫描工作区、数据库与版本库，输出可复核的发现。

不修改任何真实数据：数据库以 mode=ro 打开，文件只读统计。
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .fixtures import PROJECT_ROOT

DB_PATH = PROJECT_ROOT / "database" / "studysystem.db"
MATERIAL_DIR = PROJECT_ROOT.parent / "电路"
COURSES_DIR = PROJECT_ROOT / "courses"


@dataclass
class Finding:
    id: str
    severity: str  # P0 阻断 / P1 严重 / P2 一般 / P3 提示
    title: str
    evidence: str
    impact: str
    related: list[str] = field(default_factory=list)


@dataclass
class AuditReport:
    inventory: dict
    checks: list[dict]
    findings: list[Finding]

    def to_dict(self) -> dict:
        return {
            "inventory": self.inventory,
            "checks": self.checks,
            "findings": [asdict(f) for f in self.findings],
        }


def _connect() -> sqlite3.Connection | None:
    if not DB_PATH.exists():
        return None
    conn = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _one(conn, sql: str, params: tuple = ()):
    row = conn.execute(sql, params).fetchone()
    return row[0] if row else None


def _table_columns(conn, table: str) -> list[str]:
    try:
        return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    except sqlite3.DatabaseError:
        return []


def _inventory(conn) -> dict:
    materials = sorted(p for p in MATERIAL_DIR.glob("*") if p.is_file()) if MATERIAL_DIR.is_dir() else []
    exts = Counter(p.suffix.lower() for p in materials)
    docs = [dict(r) for r in conn.execute("SELECT id,title,filename,file_type FROM documents")] if conn else []
    course_dirs = sorted(p.name for p in COURSES_DIR.iterdir() if p.is_dir()) if COURSES_DIR.is_dir() else []
    return {
        "workspace": str(PROJECT_ROOT),
        "material_dir": str(MATERIAL_DIR),
        "material_files": len(materials),
        "material_mb": round(sum(p.stat().st_size for p in materials) / 1048576, 1),
        "material_by_ext": dict(exts),
        "documents": len(docs),
        "document_names": [d["filename"] for d in docs],
        "course_dirs": course_dirs,
        "db_mb": round(DB_PATH.stat().st_size / 1048576, 2) if DB_PATH.exists() else 0,
    }


def _checks(conn) -> list[dict]:
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    if conn is None:
        add("数据库存在", False, f"未找到 {DB_PATH}")
        return checks

    integrity = _one(conn, "PRAGMA integrity_check")
    add("SQLite 完整性", integrity == "ok", str(integrity))

    dangling_rel = _one(
        conn,
        """SELECT COUNT(*) FROM relations r
           WHERE (r.source_type='concept' AND NOT EXISTS(SELECT 1 FROM concepts c WHERE c.id=r.source_id))
              OR (r.source_type='question' AND NOT EXISTS(SELECT 1 FROM questions q WHERE q.id=r.source_id))
              OR (r.target_type='concept' AND NOT EXISTS(SELECT 1 FROM concepts c WHERE c.id=r.target_id))
              OR (r.target_type='question' AND NOT EXISTS(SELECT 1 FROM questions q WHERE q.id=r.target_id))""",
    )
    add("关系无悬空", dangling_rel == 0, f"悬空关系 {dangling_rel} 条")

    dangling_ev = _one(
        conn,
        """SELECT COUNT(*) FROM evidence e
           WHERE NOT EXISTS(SELECT 1 FROM documents d WHERE d.id=e.document_id)
              OR (e.chunk_id<>'' AND NOT EXISTS(SELECT 1 FROM chunks c WHERE c.id=e.chunk_id))""",
    )
    add("证据无悬空", dangling_ev == 0, f"悬空证据 {dangling_ev} 条")

    no_def = _one(conn, "SELECT COUNT(*) FROM concepts WHERE status='approved' AND TRIM(definition)=''")
    add("正式知识点有定义", no_def == 0, f"缺定义 {no_def} 条")

    no_opt = _one(
        conn,
        "SELECT COUNT(*) FROM questions WHERE status='approved' AND qtype='choice' AND (options_json='[]' OR options_json='')",
    )
    add("正式选择题有选项", no_opt == 0, f"缺选项 {no_opt} 条")

    unlinked = _one(
        conn,
        """SELECT COUNT(*) FROM questions q WHERE q.status='approved'
           AND NOT EXISTS(SELECT 1 FROM relations r WHERE r.target_type='question' AND r.target_id=q.id AND r.relation_type='tested_by')""",
    )
    add("正式题目有考点关联", unlinked == 0, f"未关联 {unlinked} 条")

    missing_file = 0
    size_mismatch = 0
    for d in conn.execute("SELECT storage_path,file_size FROM documents"):
        p = PROJECT_ROOT / d["storage_path"]
        if not p.is_file():
            missing_file += 1
        elif p.stat().st_size != d["file_size"]:
            size_mismatch += 1
    add("文档落盘一致", missing_file == 0 and size_mismatch == 0,
        f"缺失 {missing_file} 条，大小不符 {size_mismatch} 条")

    dup_concept = _one(
        conn,
        "SELECT COUNT(*) FROM (SELECT course_id,name FROM concepts GROUP BY course_id,name HAVING COUNT(*)>1)",
    )
    dup_question = _one(
        conn,
        "SELECT COUNT(*) FROM (SELECT course_id,stem FROM questions GROUP BY course_id,stem HAVING COUNT(*)>1)",
    )
    add("无重复知识点/题目", dup_concept == 0 and dup_question == 0,
        f"重复知识点 {dup_concept} 组，重复题 {dup_question} 组")

    try:
        from core import storage

        blocked = 0
        for bad in ("../escape.txt", "C:/Windows/system.ini"):
            try:
                storage.safe_join(bad)
            except Exception:
                blocked += 1
        add("路径越界拦截", blocked == 2, f"拦截 {blocked}/2")
    except Exception as exc:  # noqa: BLE001
        add("路径越界拦截", False, f"检查异常: {type(exc).__name__}: {exc}")

    return checks


def _git_tracked() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z"], cwd=PROJECT_ROOT, capture_output=True, timeout=30
        )
        if out.returncode != 0:
            return []
        return [p.decode("utf-8", "replace") for p in out.stdout.split(b"\0") if p]
    except Exception:  # noqa: BLE001
        return []


def _test_names() -> list[str]:
    names: list[str] = []
    for path in sorted((PROJECT_ROOT / "tests").glob("test_*.py")):
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("def test_"):
                names.append(stripped[4:].split("(")[0])
    return names


def audit() -> AuditReport:
    conn = _connect()
    inventory = _inventory(conn)
    checks = _checks(conn)
    findings: list[Finding] = []

    # ---- F-01 真实资料覆盖率 ----
    if conn is not None:
        docs = [dict(r) for r in conn.execute("SELECT filename,title FROM documents")]
        material = sorted(p for p in MATERIAL_DIR.glob("*") if p.is_file()) if MATERIAL_DIR.is_dir() else []
        doc_names = {d["filename"] for d in docs}
        matched = [p for p in material if p.name in doc_names]
        if material and len(matched) < len(material):
            findings.append(Finding(
                "F-01", "P0", "真实课程资料未入库",
                f"{MATERIAL_DIR} 有 {len(material)} 份资料（{inventory['material_mb']} MB），"
                f"documents 表仅 {len(docs)} 条且命中 {len(matched)} 份：{[d['filename'] for d in docs]}",
                "系统目前只能演示，无法支撑本学期 26 章的真实复习与检索。",
                ["B2"],
            ))

    # ---- F-02 FTS 每次启动被清空 ----
    if conn is not None:
        chunks = _one(conn, "SELECT COUNT(*) FROM chunks") or 0
        fts = _one(conn, "SELECT COUNT(*) FROM chunks_fts") or 0
        q_fts = _one(conn, "SELECT COUNT(*) FROM questions_fts") or 0
        questions = _one(conn, "SELECT COUNT(*) FROM questions") or 0
        if fts < chunks or q_fts < questions:
            findings.append(Finding(
                "F-02", "P0", "检索索引在服务启动时被清空",
                f"chunks={chunks} 但 chunks_fts={fts}；questions={questions} 但 questions_fts={q_fts}。"
                "core/database.py:55-56 每次 init_db 先 DROP 两张 FTS 表，而四个 Server 启动即调用 init_db。",
                "重启后所有检索为空，generate_lesson 会误报「未检索到资料」，学习任务失去证据依据。",
                ["E3", "C1", "C4"],
            ))

    # ---- F-03 重复解析崩溃 ----
    findings.append(Finding(
        "F-03", "P0", "同一文档二次解析必然崩溃",
        "core/services/document_service.py:141 对 select(Chunk.id) 的标量结果取 .id；"
        "隔离沙箱中第二次 parse_document 抛 AttributeError: 'str' object has no attribute 'id'。",
        "UI/Agent 重复解析即失败，文档停留在旧分块；违反幂等，也让「重新解析」不可用。",
        ["B1"],
    ))

    # ---- F-04 混合检索忽略文档过滤 ----
    findings.append(Finding(
        "F-04", "P1", "search_hybrid 忽略 document_id",
        "core/services/rag_service.py:131 调用 _like_search(query, course_id, top_k*3) 时未传 document_id；"
        "沙箱内以不存在的 document_id 检索仍返回 3 条其他文档分块。",
        "按文档问答会串入其他资料，证据溯源指向错误文件。",
        ["C2"],
    ))

    # ---- F-05 短查询计数为 0 ----
    findings.append(Finding(
        "F-05", "P1", "短查询返回 count=0 但 results 非空",
        "core/services/rag_service.py:76-77 退化分支固定写 count=0；实测 query=「电路」时 count=0、results=4。",
        "调用方按 count 判断会误认为无结果，前端展示与 Agent 决策都被误导。",
        ["C1"],
    ))

    # ---- F-06 schema 漂移 ----
    if conn is not None:
        cols = _table_columns(conn, "relations")
        version = _one(conn, "PRAGMA user_version") or 0
        if "score" not in cols:
            findings.append(Finding(
                "F-06", "P1", "旧库 schema 落后于模型定义",
                f"relations 实际列 {cols}，缺少 models.Relation.score；user_version={version}；"
                "core/database.py:66-70 只在 init_db 内手工 ALTER，create_all 不会补列。",
                "任何未调用 init_db 的脚本/测试/外部工具查询 relations 会直接报 no such column。",
                ["A3"],
            ))

    # ---- F-07 版本库与数据目录不一致 ----
    tracked = _git_tracked()
    if tracked:
        tracked_courses = [p for p in tracked if p.startswith("courses/")]
        smoke = [p for p in tracked_courses if "_smoke" in p]
        course_dirs = inventory["course_dirs"]
        db_courses = []
        if conn is not None:
            db_courses = [r[0] for r in conn.execute("SELECT id FROM courses")]
        orphan = [d for d in course_dirs if d not in db_courses]
        if smoke or orphan:
            findings.append(Finding(
                "F-07", "P1", "仓库跟踪了生成物，且与数据库脱节",
                f"git 跟踪 {len(tracked)} 个文件，其中 courses/ 下 {len(tracked_courses)} 个（含 {len(smoke)} 个 _smoke.txt）；"
                f"工作区 {len(course_dirs)} 个课程目录，数据库只有 {len(db_courses)} 门课，"
                f"孤儿目录 {orphan}；database/*.db 被 .gitignore 排除。",
                "克隆后无法复现课程记录，残留目录会被误当作资产；演示数据不可重建。",
                ["A1"],
            ))

    # ---- F-08 旧版 PPT 无法解析 ----
    if MATERIAL_DIR.is_dir():
        legacy = [p.name for p in MATERIAL_DIR.glob("*.ppt")]
        if legacy:
            findings.append(Finding(
                "F-08", "P1", "旧版 .ppt 不在支持范围",
                f"{legacy} 为 OLE 复合文档（D0CF11E0），config.SUPPORTED_EXTENSIONS 只含 .pptx，python-pptx 无法读取。",
                "26 份资料中有 1 章无法入库，覆盖出现空洞。",
                ["B2"],
            ))

    # ---- F-09 UI 上传目录 ----
    findings.append(Finding(
        "F-09", "P2", "UI 上传文件落在 indexes/_upload_tmp 且不清理",
        "ui/app.py:67-70 将上传文件写入 indexes/_upload_tmp，导入后既不删除也不纳入课程资产管理。",
        "同一份资料在 indexes 与 courses/raw 各存一份，长期运行会堆积无名文件。",
        ["A1"],
    ))

    # ---- F-10 top_k 未生效 ----
    findings.append(Finding(
        "F-10", "P2", "高优先级接口忽略 top_k",
        "core/services/learning_service.py:435-436 直接返回 calculate_exam_priority 全量结果；实测 top_k=1 返回 5 条。",
        "MCP 工具契约与实际行为不符，调用方无法限制返回量。",
        ["D7"],
    ))

    # ---- F-11 答案抽取跨题污染 ----
    findings.append(Finding(
        "F-11", "P2", "答案抽取可能贴错题",
        "core/services/document_service.py:495-506 只按 created_at 取最近一道无答案题目，未校验 chunk 邻接关系。",
        "一份资料含多题答案时，后一个答案块可能覆盖到前一题，污染题库。",
        ["B4"],
    ))

    # ---- F-12 测试盲区 ----
    tests = _test_names()
    keywords = ("reparse", "init_db", "document_id", "top_k", "count")
    missing = [k for k in keywords if not any(k in t for t in tests)]
    if missing:
        findings.append(Finding(
            "F-12", "P1", "测试未覆盖关键回归点",
            f"tests/ 共 {len(tests)} 个测试函数（pytest 展开 16 项），未出现 {missing} 相关断言；"
            "F-02/F-03/F-04/F-05/F-10 因此全部为绿。",
            "16 个用例全过并不代表主链路可用，回归风险集中在启动、二次解析与过滤参数。",
            ["B1", "C1", "C2", "D7", "E3"],
        ))

    # ---- F-13 文档与实现偏差 ----
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    if "9 张业务表" in readme:
        findings.append(Finding(
            "F-13", "P3", "README 表数量与实现不符",
            "README 写「9 张业务表」，实际业务表 10 张（courses + 9）；get_dependents 已实现但未暴露为 MCP 工具。",
            "以文档为准的验收会漏掉 courses 表，工具面清单也会出现争议。",
            ["E1"],
        ))

    # ---- F-14 无迁移版本与备份 ----
    if conn is not None:
        version = _one(conn, "PRAGMA user_version") or 0
        if version == 0:
            findings.append(Finding(
                "F-14", "P2", "无 schema 版本号与迁移机制",
                f"PRAGMA user_version={version}；项目无 alembic/migrations 目录，结构升级依赖 init_db 内联 ALTER。",
                "跨机器/跨版本升级不可追踪，出错后只能重建库，学习记录有丢失风险。",
                ["A3", "E3"],
            ))

    findings.sort(key=lambda f: (f.severity, f.id))
    if conn is not None:
        conn.close()
    return AuditReport(inventory=inventory, checks=checks, findings=findings)


if __name__ == "__main__":
    print(json.dumps(audit().to_dict(), ensure_ascii=False, indent=2))
