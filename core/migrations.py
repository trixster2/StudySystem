"""数据库迁移：基于 PRAGMA user_version 的幂等迁移。

每个迁移函数接收 sqlite3.Connection，在事务中执行并推进 user_version。
新增迁移时追加到 MIGRATIONS 列表，版本号递增。
"""
from __future__ import annotations

import sqlite3


def _migrate_v1(conn: sqlite3.Connection) -> None:
    """v1: doc_type / parent_id / relations.score / 删除学习层两表。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(documents)").fetchall()}
    if "doc_type" not in cols:
        conn.execute(
            "ALTER TABLE documents ADD COLUMN doc_type VARCHAR(20) NOT NULL DEFAULT 'other'")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_documents_course_type "
            "ON documents(course_id, doc_type)")
    ccols = {r[1] for r in conn.execute("PRAGMA table_info(concepts)").fetchall()}
    if "parent_id" not in ccols:
        conn.execute("ALTER TABLE concepts ADD COLUMN parent_id VARCHAR(40)")
        conn.execute("CREATE INDEX IF NOT EXISTS ix_concepts_parent ON concepts(parent_id)")
    rcols = {r[1] for r in conn.execute("PRAGMA table_info(relations)").fetchall()}
    if rcols and "score" not in rcols:
        conn.execute("ALTER TABLE relations ADD COLUMN score FLOAT DEFAULT 0.0")
    # 学习层已删除：清掉遗留表（若存在）
    conn.execute("DROP TABLE IF EXISTS learning_events")
    conn.execute("DROP TABLE IF EXISTS mastery")


def _migrate_v2(conn: sqlite3.Connection) -> None:
    """v2: 真题需要卷内题号与原题裁剪图。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(questions)").fetchall()}
    if "code" not in cols:
        conn.execute("ALTER TABLE questions ADD COLUMN code VARCHAR(40) NOT NULL DEFAULT ''")
    if "image_path" not in cols:
        conn.execute("ALTER TABLE questions ADD COLUMN image_path VARCHAR(500) NOT NULL DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_questions_code ON questions(code)")


MIGRATIONS = [
    (1, _migrate_v1),
    (2, _migrate_v2),
]


def run_migrations(conn: sqlite3.Connection) -> int:
    """执行所有高于当前 user_version 的迁移，返回最终版本号。"""
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for version, fn in MIGRATIONS:
        if version > current:
            conn.execute("BEGIN")
            try:
                fn(conn)
                conn.execute(f"PRAGMA user_version = {version}")
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            current = version
    return current
