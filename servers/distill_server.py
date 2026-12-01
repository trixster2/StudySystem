"""study-distill MCP Server：课程、文档类型、导入、解析、顺序读全文。

启动: python servers/distill_server.py  (stdio)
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

init_db()
config.ensure_dirs()

mcp = FastMCP("study-distill")


def _ok(data) -> str:
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False, default=str)


def _err(e: Exception) -> str:
    return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)


@mcp.tool()
def create_course(name: str, description: str = "") -> str:
    """创建课程。所有文档/知识点/题目都归属于某门课程（科目隔离的边界）。"""
    try:
        return _ok(ds.create_course(name, description))
    except Exception as e:
        return _err(e)


@mcp.tool()
def list_courses() -> str:
    """列出所有课程。"""
    try:
        return _ok(ds.list_courses())
    except Exception as e:
        return _err(e)


@mcp.tool()
def import_document(file_path: str, course_id: str, title: str = "",
                    doc_type: str = "other") -> str:
    """导入资料文件。doc_type 必须是 courseware(课件)/exam(真题)/answer(答案)/other。
    课件与真题必须分开导入——跨科目/跨类型匹配无效。原始文件只读复制，不修改。"""
    try:
        return _ok(ds.import_document(file_path, course_id, title, doc_type))
    except Exception as e:
        return _err(e)


@mcp.tool()
def list_documents(course_id: str = "", doc_type: str = "") -> str:
    """列出文档，可按 course_id / doc_type 过滤。"""
    try:
        return _ok(ds.list_documents(course_id, doc_type))
    except Exception as e:
        return _err(e)


@mcp.tool()
def parse_document(document_id: str) -> str:
    """解析文档(PDF/PPTX/DOCX/TXT/MD)为带页码分块。幂等，可重复调用。
    旧版 .ppt (OLE) 不支持，需先转 .pptx。"""
    try:
        return _ok(ds.parse_document(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_parse_status(document_id: str) -> str:
    """查询文档解析状态、页数、分块数。"""
    try:
        return _ok(ds.get_parse_status(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_document_structure(document_id: str, full_text: bool = False) -> str:
    """获取文档结构（分块索引/页码/标题）。full_text=true 返回全部分块全文，
    供 Agent 顺序通读原文。"""
    try:
        return _ok(ds.get_document_structure(document_id, full_text))
    except Exception as e:
        return _err(e)


if __name__ == "__main__":
    mcp.run(transport="stdio")
