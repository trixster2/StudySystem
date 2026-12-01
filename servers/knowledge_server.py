"""study-knowledge MCP Server：知识体系、关系、考频与优先级。

启动: python servers/knowledge_server.py  (stdio)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.fastmcp import FastMCP

from core import config
from core.database import init_db
from core.services import knowledge_service as ks

init_db()
config.ensure_dirs()

mcp = FastMCP("study-knowledge")


def _ok(data) -> str:
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False, default=str)


def _err(e: Exception) -> str:
    return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)


@mcp.tool()
def create_concept(course_id: str, name: str, aliases_json: str = "[]",
                   definition: str = "", explanation: str = "",
                   difficulty: int = 3, status: str = "draft",
                   source_type: str = "manual") -> str:
    """创建知识点。status=draft草稿，approved正式。"""
    try:
        return _ok(ks.create_concept(
            course_id, name, json.loads(aliases_json), definition,
            explanation, difficulty, status, source_type))
    except Exception as e:
        return _err(e)


@mcp.tool()
def update_concept(concept_id: str, name: str = "", definition: str = "",
                    explanation: str = "", difficulty: int = 0,
                    aliases_json: str = "") -> str:
    """更新知识点字段（空值不更新）。"""
    try:
        fields = {}
        if name:
            fields["name"] = name
        if definition:
            fields["definition"] = definition
        if explanation:
            fields["explanation"] = explanation
        if difficulty:
            fields["difficulty"] = difficulty
        if aliases_json:
            fields["aliases"] = json.loads(aliases_json)
        return _ok(ks.update_concept(concept_id, **fields))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_concept(concept_id: str) -> str:
    """获取知识点详情。"""
    try:
        data = ks.get_concept(concept_id)
        if not data:
            return _err(ValueError("知识点不存在"))
        return _ok(data)
    except Exception as e:
        return _err(e)


@mcp.tool()
def list_concepts(course_id: str = "", status: str = "", limit: int = 200) -> str:
    """列出知识点。"""
    try:
        return _ok(ks.list_concepts(course_id, status, limit))
    except Exception as e:
        return _err(e)


@mcp.tool()
def approve_concept(concept_id: str) -> str:
    """审核通过知识点(draft→approved)。"""
    try:
        return _ok(ks.approve_concept(concept_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def add_prerequisite(course_id: str, concept_id: str, prerequisite_id: str,
                     required: bool = True, evidence: str = "") -> str:
    """添加前置关系(concept依赖prerequisite)。自动检查循环依赖。"""
    try:
        return _ok(ks.add_prerequisite(course_id, concept_id, prerequisite_id,
                                       required, evidence))
    except Exception as e:
        return _err(e)


@mcp.tool()
def add_relation(course_id: str, source_type: str, source_id: str,
                 target_type: str, target_id: str, relation_type: str,
                 evidence: str = "", source: str = "manual") -> str:
    """添加通用关系。relation_type:
    prerequisite_required/prerequisite_recommended/related/tested_by/similar_to/derived_from"""
    try:
        return _ok(ks.add_relation(course_id, source_type, source_id,
                                   target_type, target_id, relation_type,
                                   evidence, source))
    except Exception as e:
        return _err(e)


@mcp.tool()
def remove_relation(relation_id: str) -> str:
    """删除关系。"""
    try:
        return _ok(ks.remove_relation(relation_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_relations(course_id: str = "", concept_id: str = "") -> str:
    """查询关系列表。"""
    try:
        return _ok(ks.get_relations(course_id, concept_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_prerequisites(concept_id: str, required_only: bool = False) -> str:
    """查询知识点的前置知识。"""
    try:
        return _ok(ks.get_prerequisites(concept_id, required_only))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_concept_graph(course_id: str) -> str:
    """获取知识关系图(节点+边)，供可视化。"""
    try:
        return _ok(ks.get_concept_graph(course_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_learning_path(course_id: str, target_concept_id: str = "") -> str:
    """学习路径(前置拓扑排序)；给定目标时返回其前置闭包路径。"""
    try:
        return _ok(ks.get_learning_path(course_id, target_concept_id or None))
    except Exception as e:
        return _err(e)


@mcp.tool()
def create_question(course_id: str, stem: str, qtype: str = "choice",
                    options_json: str = "[]", answer: str = "",
                    explanation: str = "", year: str = "",
                    source_document_id: str = "", status: str = "draft") -> str:
    """创建题目(真题/练习)。qtype: choice/fill/calc/essay"""
    try:
        return _ok(ks.create_question(
            course_id, stem, qtype, json.loads(options_json), answer,
            explanation, year, source_document_id, status))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_question(question_id: str) -> str:
    """获取题目详情。"""
    try:
        data = ks.get_question(question_id)
        if not data:
            return _err(ValueError("题目不存在"))
        return _ok(data)
    except Exception as e:
        return _err(e)


@mcp.tool()
def list_questions(course_id: str = "", status: str = "", limit: int = 200) -> str:
    """列出题目。"""
    try:
        return _ok(ks.list_questions(course_id, status, limit))
    except Exception as e:
        return _err(e)


@mcp.tool()
def approve_question(question_id: str) -> str:
    """审核通过题目。"""
    try:
        return _ok(ks.approve_question(question_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def link_question_concept(question_id: str, concept_id: str,
                          relation_type: str = "tested_by") -> str:
    """建立题目-知识点关联(默认tested_by: 该题考查此知识点)。"""
    try:
        return _ok(ks.link_question_concept(question_id, concept_id, relation_type))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_concept_questions(concept_id: str, top_k: int = 20) -> str:
    """获取考查某知识点的题目列表。"""
    try:
        return _ok(ks.get_concept_questions(concept_id, top_k))
    except Exception as e:
        return _err(e)


@mcp.tool()
def find_similar_questions(question_id: str = "", stem: str = "",
                           course_id: str = "", top_k: int = 10) -> str:
    """相似题检索(算法相似度，非正确率)。"""
    try:
        return _ok(ks.find_similar_questions(question_id, stem, course_id, top_k))
    except Exception as e:
        return _err(e)


@mcp.tool()
def analyze_exam_coverage(course_id: str) -> str:
    """考点覆盖分析：哪些知识点有题关联、哪些没有。"""
    try:
        return _ok(ks.analyze_exam_coverage(course_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def calculate_exam_frequency(course_id: str) -> str:
    """按年份计算各知识点考频(基于实际题库，非未来概率)。"""
    try:
        return _ok(ks.calculate_exam_frequency(course_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def calculate_exam_priority(course_id: str) -> str:
    """计算复习优先级(考频+难度+被依赖数的启发式评分)。"""
    try:
        return _ok(ks.calculate_exam_priority(course_id))
    except Exception as e:
        return _err(e)


if __name__ == "__main__":
    mcp.run(transport="stdio")
