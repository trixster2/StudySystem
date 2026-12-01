"""study-graph MCP Server：知识点、题目、关系网络、层级、相似边。

启动: python servers/graph_server.py  (stdio)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.fastmcp import FastMCP

from core import config
from core.database import init_db
from core.services import graph_service as gs

init_db()
config.ensure_dirs()

mcp = FastMCP("study-graph")


def _ok(data) -> str:
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False, default=str)


def _err(e: Exception) -> str:
    return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)


@mcp.tool()
def create_concept(course_id: str, name: str, aliases_json: str = "[]",
                   definition: str = "", explanation: str = "",
                   difficulty: int = 3, status: str = "draft",
                   source_type: str = "manual", parent_id: str = "") -> str:
    """创建知识点（默认 draft 草稿）。parent_id 建立金字塔层级（单亲树，
    与前置依赖 relations 是两个不同概念）。"""
    try:
        return _ok(gs.create_concept(
            course_id, name, json.loads(aliases_json), definition,
            explanation, difficulty, status, source_type, parent_id or None))
    except Exception as e:
        return _err(e)


@mcp.tool()
def update_concept(concept_id: str, name: str = "", definition: str = "",
                    explanation: str = "", difficulty: int = 0,
                    aliases_json: str = "", parent_id: str = "",
                    clear_parent: bool = False) -> str:
    """更新知识点。clear_parent=true 清除父节点；parent_id 调整层级。"""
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
        if clear_parent:
            fields["parent_id"] = None
        elif parent_id:
            fields["parent_id"] = parent_id
        return _ok(gs.update_concept(concept_id, **fields))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_concept(concept_id: str) -> str:
    """获取知识点详情（含 depth 层级深度）。"""
    try:
        data = gs.get_concept(concept_id)
        if not data:
            return _err(ValueError("知识点不存在"))
        return _ok(data)
    except Exception as e:
        return _err(e)


@mcp.tool()
def list_concepts(course_id: str = "", status: str = "",
                 parent_id: str = "", limit: int = 500) -> str:
    """列出知识点。parent_id 传 "" 列全部，传 "root" 列根节点。"""
    try:
        pid = None if parent_id == "" else (None if parent_id == "root" else parent_id)
        if parent_id == "root":
            pid = ""
        return _ok(gs.list_concepts(course_id, status, pid, limit))
    except Exception as e:
        return _err(e)


@mcp.tool()
def approve_concept(concept_id: str) -> str:
    """审核通过知识点。门禁：definition 必须非空。"""
    try:
        return _ok(gs.approve_concept(concept_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def create_question(course_id: str, stem: str, qtype: str = "choice",
                    options_json: str = "[]", answer: str = "",
                    explanation: str = "", year: str = "",
                    source_document_id: str = "", status: str = "draft") -> str:
    """创建题目/例题。qtype: choice/fill/calc/essay/example。
    example=课件例题（不参与真题相似度建边）。"""
    try:
        return _ok(gs.create_question(
            course_id, stem, qtype, json.loads(options_json), answer,
            explanation, year, source_document_id, status))
    except Exception as e:
        return _err(e)


@mcp.tool()
def list_questions(course_id: str = "", status: str = "", qtype: str = "",
                   year: str = "", source_document_id: str = "",
                   limit: int = 500) -> str:
    """列出题目，可按 status/qtype/year/来源文档过滤（真题分类浏览）。"""
    try:
        return _ok(gs.list_questions(course_id, status, qtype, year,
                                     source_document_id, limit))
    except Exception as e:
        return _err(e)


@mcp.tool()
def approve_question(question_id: str) -> str:
    """审核通过题目。门禁：stem 非空；choice 需 options+answer；
    其他题型需 answer；真题需≥1条 tested_by，例题需≥1条 illustrates。"""
    try:
        return _ok(gs.approve_question(question_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def link_question_concept(question_id: str, concept_id: str,
                          relation_type: str = "tested_by",
                          score: float = 1.0) -> str:
    """建立题目-知识点关联。relation_type: tested_by(真题考查)/illustrates(例题说明)。"""
    try:
        return _ok(gs.link_question_concept(question_id, concept_id,
                                           relation_type, score))
    except Exception as e:
        return _err(e)


@mcp.tool()
def add_relation(course_id: str, source_type: str, source_id: str,
                 target_type: str, target_id: str, relation_type: str,
                 evidence: str = "", source: str = "manual",
                 score: float = 0.0) -> str:
    """添加通用关系。relation_type:
    prerequisite_required/prerequisite_recommended/related/tested_by/
    similar_to/derived_from/illustrates。
    不变式：两端同课程（跨科目无效）、前置无环、score∈[0,1]。"""
    try:
        return _ok(gs.add_relation(course_id, source_type, source_id,
                                   target_type, target_id, relation_type,
                                   evidence, source, score))
    except Exception as e:
        return _err(e)


@mcp.tool()
def remove_relation(relation_id: str) -> str:
    """删除关系。"""
    try:
        return _ok(gs.remove_relation(relation_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_relations(course_id: str = "", concept_id: str = "",
                  relation_type: str = "", status: str = "",
                  limit: int = 1000) -> str:
    """查询关系列表（可按类型/状态过滤）。"""
    try:
        return _ok(gs.get_relations(course_id, concept_id, relation_type,
                                    status, limit))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_concept_graph(course_id: str, include_questions: bool = False) -> str:
    """知识关系图（节点+边）。默认只含知识点；include_questions=true 时
    补题目节点与 tested_by/illustrates/similar_to 边。"""
    try:
        return _ok(gs.get_concept_graph(course_id, include_questions))
    except Exception as e:
        return _err(e)


@mcp.tool()
def get_prerequisite_chain(entity_type: str, entity_id: str,
                           max_depth: int = 8) -> str:
    """前置链：做某题/学某概念前需要补齐的知识点，按拓扑序（先学后用）返回。
    entity_type: 'question'（经 tested_by/illustrates 找概念）或 'concept'。
    返回的 prerequisites 含定义/解析，供 Agent 组织讲解。"""
    try:
        return _ok(gs.get_prerequisite_chain(entity_type, entity_id, max_depth))
    except Exception as e:
        return _err(e)


@mcp.tool()
def build_similarity_edges(course_id: str, threshold: float = 0.3,
                           top_k: int = 5, rebuild: bool = True) -> str:
    """批量构建真题相似边（similar_to，question↔question，幂等）。
    词面 Jaccard 相似度——非语义相似、非正确率；score 供 Agent 复核。"""
    try:
        return _ok(gs.build_similarity_edges(course_id, threshold, top_k, rebuild))
    except Exception as e:
        return _err(e)


if __name__ == "__main__":
    mcp.run(transport="stdio")
