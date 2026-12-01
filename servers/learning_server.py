"""study-learning MCP Server：诊断、讲解、练习、判分、掌握度与复习计划。

启动: python servers/learning_server.py  (stdio)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.fastmcp import FastMCP

from core import config
from core.database import init_db
from core.services import learning_service as ls

init_db()
config.ensure_dirs()

mcp = FastMCP("study-learning")


def _ok(data) -> str:
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False, default=str)


def _err(e: Exception) -> str:
    return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)


@mcp.tool()
def diagnose_concept(concept_id: str, user_id: str = "") -> str:
    """诊断知识点：信息+前置+掌握度+推荐练习题。"""
    try:
        return _ok(ls.diagnose_concept(concept_id, user_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def generate_lesson(concept_id: str, user_id: str = "") -> str:
    """生成讲解(模板+RAG证据)。返回markdown讲解与证据数。"""
    try:
        return _ok(ls.generate_lesson(concept_id, user_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def generate_practice(concept_id: str, count: int = 5, user_id: str = "") -> str:
    """生成练习题(不含答案)。"""
    try:
        return _ok(ls.generate_practice(concept_id, count, user_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def evaluate_answer(question_id: str, answer: str) -> str:
    """判分(规则/启发式)，不写学习记录。"""
    try:
        return _ok(ls.evaluate_answer(question_id, answer))
    except Exception as e:
        return _err(e)


@mcp.tool()
def submit_answer(question_id: str, answer: str, user_id: str = "",
                  concept_id: str = "") -> str:
    """提交答案：判分+记录学习事件+更新掌握度。"""
    try:
        return _ok(ls.submit_answer(question_id, answer, user_id, concept_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def update_mastery(user_id: str, concept_id: str) -> str:
    """根据答题记录重算掌握度。"""
    try:
        return _ok(ls.update_mastery(user_id, concept_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_learning_progress(user_id: str = "", course_id: str = "") -> str:
    """获取各知识点掌握度进度。"""
    try:
        return _ok(ls.get_learning_progress(user_id, course_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_learning_history(user_id: str = "", limit: int = 50) -> str:
    """获取学习/答题记录。"""
    try:
        return _ok(ls.get_learning_history(user_id, limit))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_next_learning_step(target_concept_id: str, user_id: str = "") -> str:
    """核心功能：分析前置依赖+掌握度，推荐下一步有资料依据的学习任务。"""
    try:
        return _ok(ls.get_next_learning_step(target_concept_id, user_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def generate_revision_plan(user_id: str = "", course_id: str = "") -> str:
    """生成复习计划(按掌握度+考频优先级)。"""
    try:
        return _ok(ls.generate_revision_plan(user_id, course_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_high_priority_concepts(course_id: str, top_k: int = 10) -> str:
    """高优先级知识点(考频+难度+被依赖)。"""
    try:
        return _ok(ls.get_high_priority_concepts(course_id, top_k))
    except Exception as e:
        return _err(e)


@mcp.tool()
def generate_exam_summary(course_id: str, user_id: str = "") -> str:
    """期末总结：覆盖+考频+优先级+个人薄弱点。"""
    try:
        return _ok(ls.generate_exam_summary(course_id, user_id))
    except Exception as e:
        return _err(e)


if __name__ == "__main__":
    mcp.run(transport="stdio")
