"""study-distill MCP Server：资料导入、解析与结构化蒸馏。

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
    """创建课程，返回课程ID。所有资料/知识点/题目都归属于某个课程。"""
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
def import_document(course_id: str, file_path: str, title: str = "") -> str:
    """导入课程资料文件(PDF/PPTX/DOCX/TXT/MD/图片)。文件会复制到课程raw目录，原始文件不被修改。
    file_path 为服务器可访问的本地路径。"""
    try:
        return _ok(ds.import_document(file_path, course_id, title))
    except Exception as e:
        return _err(e)


@mcp.tool()
def list_documents(course_id: str = "") -> str:
    """列出已导入文档及解析状态。"""
    try:
        return _ok(ds.list_documents(course_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def parse_document(document_id: str) -> str:
    """解析文档(PDF/PPTX/DOCX/TXT)，生成带页码的文本分块并写入FTS索引。"""
    try:
        return _ok(ds.parse_document(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def parse_image(image_path: str, course_id: str, title: str = "") -> str:
    """处理图片资料。若OCR依赖未安装，返回明确的扩展点提示。"""
    try:
        return _ok(ds.parse_image(image_path, course_id, title))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_parse_status(document_id: str) -> str:
    """查询文档解析状态、页数与分块数。"""
    try:
        return _ok(ds.get_parse_status(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_document_structure(document_id: str) -> str:
    """获取文档结构：分块列表、页码、标题与预览。"""
    try:
        return _ok(ds.get_document_structure(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def extract_concepts(document_id: str) -> str:
    """从文档提取知识点草稿(规则化)。生成status=draft的知识点，需人工或Agent审核后批准。"""
    try:
        return _ok(ds.extract_concepts(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def extract_formulas(document_id: str) -> str:
    """提取公式/含等式表达式行，输出到课程distilled目录并返回列表。"""
    try:
        return _ok(ds.extract_formulas(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def extract_examples(document_id: str) -> str:
    """提取例题片段(含'例/示例'标记)。"""
    try:
        return _ok(ds.extract_examples(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def extract_questions(document_id: str) -> str:
    """提取真题/习题草稿，写入题库(status=draft)。"""
    try:
        return _ok(ds.extract_questions(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def extract_answers(document_id: str) -> str:
    """提取答案/解析块，尽力关联到最近的题目草稿。"""
    try:
        return _ok(ds.extract_answers(document_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def validate_concepts(items_json: str) -> str:
    """校验知识点数据(JSON数组)。返回问题清单。"""
    try:
        return _ok(ds.validate_concepts(json.loads(items_json)))
    except Exception as e:
        return _err(e)


@mcp.tool()
def validate_questions(items_json: str) -> str:
    """校验题目数据(JSON数组)。返回问题清单。"""
    try:
        return _ok(ds.validate_questions(json.loads(items_json)))
    except Exception as e:
        return _err(e)


@mcp.tool()
def list_jobs(limit: int = 20) -> str:
    """列出最近的解析/导入任务状态。"""
    try:
        return _ok(ds.list_jobs(limit))
    except Exception as e:
        return _err(e)


if __name__ == "__main__":
    mcp.run(transport="stdio")
