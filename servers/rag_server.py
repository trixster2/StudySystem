"""study-rag MCP Server：资料索引、检索与来源溯源。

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
from core.services import rag_service, document_service

init_db()
config.ensure_dirs()

mcp = FastMCP("study-rag")


def _ok(data) -> str:
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False, default=str)


def _err(e: Exception) -> str:
    return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)


@mcp.tool()
def index_document(document_id: str) -> str:
    """把文档全部分块写入FTS5索引（幂等重建）。"""
    try:
        return _ok(rag_service.index_document(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def search_keyword(query: str, course_id: str = "", top_k: int = 10,
                   document_id: str = "") -> str:
    """FTS5全文检索，返回文件名/页码/内容片段/chunk_id。"""
    try:
        return _ok(rag_service.search_keyword(query, course_id, top_k, document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def search_hybrid(query: str, course_id: str = "", top_k: int = 10,
                  document_id: str = "") -> str:
    """混合检索(FTS5+关键词LIKE融合)。"""
    try:
        return _ok(rag_service.search_hybrid(query, course_id, top_k, document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def retrieve_chunks(document_id: str, top_k: int = 20) -> str:
    """取文档全部/前N个分块。"""
    try:
        return _ok(rag_service.retrieve_chunks(document_id, top_k))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_adjacent_chunks(document_id: str, chunk_index: int, window: int = 1) -> str:
    """取指定分块前后window个分块的上下文。"""
    try:
        return _ok(rag_service.get_adjacent_chunks(document_id, chunk_index, window))
    except Exception as e:
        return _err(e)


@mcp.tool()
def retrieve_document_context(document_id: str, query: str = "",
                              window: int = 1, top_k: int = 5) -> str:
    """文档内检索：返回与query最相关分块及其前后文。"""
    try:
        return _ok(rag_service.retrieve_document_context(document_id, query, window, top_k))
    except Exception as e:
        return _err(e)


@mcp.tool()
def trace_evidence(subject_type: str, subject_id: str) -> str:
    """来源溯源：查询知识点/题目关联的原始资料证据(文件、页码、片段)。"""
    try:
        return _ok(rag_service.trace_evidence(subject_type, subject_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def search_similar_questions(question_id: str = "", stem: str = "",
                             course_id: str = "", top_k: int = 10) -> str:
    """相似题检索(文本Jaccard相似度，算法评分非正确率)。"""
    try:
        return _ok(rag_service.search_similar_questions(question_id, stem, course_id, top_k))
    except Exception as e:
        return _err(e)


@mcp.tool()
def list_documents(course_id: str = "") -> str:
    """列出文档(供检索前定位document_id)。"""
    try:
        return _ok(document_service.list_documents(course_id))
    except Exception as e:
        return _err(e)


if __name__ == "__main__":
    mcp.run(transport="stdio")
