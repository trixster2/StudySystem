"""数据库连接与初始化。SQLite + SQLAlchemy，WAL 模式，多进程共享。"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from . import config
from .models import Base

_engine = None
_SessionLocal: sessionmaker | None = None


def get_engine():
    global _engine
    if _engine is None:
        config.ensure_dirs()
        url = f"sqlite:///{config.DB_PATH.as_posix()}"
        _engine = create_engine(url, connect_args={"timeout": 30, "check_same_thread": False})

        @event.listens_for(_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    return _engine


def get_session() -> Session:
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _SessionLocal()


def _raw_connection() -> sqlite3.Connection:
    config.ensure_dirs()
    conn = sqlite3.connect(str(config.DB_PATH), timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_db() -> None:
    """建表 + 迁移 + FTS5 虚拟表。幂等；绝不清空已有索引。"""
    from .migrations import run_migrations
    engine = get_engine()
    Base.metadata.create_all(engine)
    conn = _raw_connection()
    try:
        run_migrations(conn)
        # trigram 分词器：对中文按三元组索引，支持子串检索（unicode61 不切分中文）
        # 只建不删：分词器变更需显式调用 rag_service.rebuild_fts()
        conn.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts
               USING fts5(chunk_id UNINDEXED, content, tokenize='trigram')"""
        )
        conn.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS questions_fts
               USING fts5(question_id UNINDEXED, stem, tokenize='trigram')"""
        )
        conn.commit()
    finally:
        conn.close()


def fts_query(sql: str, params: tuple = ()) -> tuple[sqlite3.Connection, list]:
    """执行 FTS 查询，返回 (connection, rows)。调用方负责 conn.close()。"""
    conn = _raw_connection()
    try:
        cur = conn.execute(sql, params)
        rows = cur.fetchall()
        return conn, rows
    except Exception:
        conn.close()
        raise


def fts_exec_write(sql: str, params: tuple = ()) -> None:
    conn = _raw_connection()
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()
