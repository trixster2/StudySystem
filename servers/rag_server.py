"""study-rag MCP Server：索引、检索、顺序读全文、证据溯源。

启动: python servers/rag_server.py  (stdio)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.fastmcp import FastMCP

from core import config
from core.database import init_db
from core.services import document_service as ds
from core.services import rag_service as rs

init_db()
config.ensure_dirs()

mcp = FastMCP("study-rag")


def _ok(data) -> str:
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False, default=str)


def _err(e: Exception) -> str:
    return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)


@mcp.tool()
def index_document(document_id: str) -> str:
    """把文档全部分块写入 FTS5 索引（幂等重建）。"""
    try:
        return _ok(rs.index_document(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def rebuild_fts() -> str:
    """显式重建全部 FTS 索引（分词器变更等场景）。正常启动不会清索引。"""
    try:
        return _ok(rs.rebuild_fts())
    except Exception as e:
        return _err(e)


@mcp.tool()
def search_chunks(query: str, course_id: str = "", doc_type: str = "",
                  document_id: str = "", top_k: int = 10) -> str:
    """检索分块。返回 chunk_id/document_id/filename/doc_type/page_number/
    heading/content/score。course_id/doc_type/document_id 过滤全部生效。
    score 语义见 mode 字段（fts5_trigram=-bm25 / like_fallback=命中次数）。"""
    try:
        return _ok(rs.search_chunks(query, course_id, doc_type, document_id, top_k))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_chunks(document_id: str, offset: int = 0, limit: int = 50) -> str:
    """按 chunk_index 升序分页读取文档全文分块（Agent 蒸馏主读接口）。"""
    try:
        return _ok(rs.get_chunks(document_id, offset, limit))
    except Exception as e:
        return _err(e)


@mcp.tool()
def trace_evidence(subject_type: str, subject_id: str) -> str:
    """来源溯源：查询知识点/题目/例题关联的原始证据（文件、页码、片段）。"""
    try:
        return _ok(rs.trace_evidence(subject_type, subject_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def add_evidence(course_id: str, subject_type: str, subject_id: str,
                 document_id: str, page_number: int, snippet: str,
                 chunk_id: str = "") -> str:
    """写入来源证据。subject/document 必须存在；chunk_id 须属于该文档。"""
    try:
        return _ok(rs.add_evidence(course_id, subject_type, subject_id,
                                   document_id, page_number, snippet, chunk_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def list_documents(course_id: str = "", doc_type: str = "") -> str:
    """列出文档（供检索前定位 document_id）。"""
    try:
        return _ok(ds.list_documents(course_id, doc_type))
    except Exception as e:
        return _err(e)


if __name__ == "__main__":
    mcp.run(transport="stdio")
