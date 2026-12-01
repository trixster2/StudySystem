"""知识层服务：知识点、关系、前置依赖、考频与优先级。

注意：
- 考频由程序根据实际入库题目计算，不等于未来考试概率。
- 知识抽象层级与前置依赖是不同概念，本服务只处理后者。
"""
from __future__ import annotations

import json
from collections import defaultdict

from sqlalchemy import select

from ..database import get_session
from ..ids import new_id
from ..models import Concept, Question, Relation
from . import rag_service

RELATION_TYPES = {
    "prerequisite_required", "prerequisite_recommended",
    "related", "tested_by", "similar_to", "derived_from",
}
PREREQ_TYPES = {"prerequisite_required", "prerequisite_recommended"}


def _concept_dict(c: Concept, s=None) -> dict:
    return {
        "id": c.id, "course_id": c.course_id, "name": c.name,
        "aliases": json.loads(c.aliases_json or "[]"),
        "definition": c.definition, "explanation": c.explanation,
        "difficulty": c.difficulty, "status": c.status,
        "source_type": c.source_type,
        "created_at": c.created_at.isoformat(),
    }


def _question_dict(q: Question) -> dict:
    return {
        "id": q.id, "course_id": q.course_id, "qtype": q.qtype,
        "stem": q.stem, "options": json.loads(q.options_json or "[]"),
        "answer": q.answer, "explanation": q.explanation,
        "year": q.year, "source_document_id": q.source_document_id,
        "status": q.status, "created_at": q.created_at.isoformat(),
    }


def _relation_dict(r: Relation) -> dict:
    return {
        "id": r.id, "course_id": r.course_id,
        "source_type": r.source_type, "source_id": r.source_id,
        "target_type": r.target_type, "target_id": r.target_id,
        "relation_type": r.relation_type, "evidence": r.evidence,
        "source": r.source, "status": r.status,
        "created_at": r.created_at.isoformat(),
    }


# ---------------- 知识点 ----------------

def create_concept(course_id: str, name: str, aliases: list[str] | None = None,
                   definition: str = "", explanation: str = "",
                   difficulty: int = 3, status: str = "draft",
                   source_type: str = "manual") -> dict:
    s = get_session()
    c = Concept(
        id=new_id("concept"), course_id=course_id, name=name,
        aliases_json=json.dumps(aliases or [], ensure_ascii=False),
        definition=definition, explanation=explanation,
        difficulty=max(1, min(5, difficulty)), status=status,
        source_type=source_type,
    )
    s.add(c)
    s.commit()
    return _concept_dict(c)


def update_concept(concept_id: str, **fields) -> dict:
    s = get_session()
    c = s.get(Concept, concept_id)
    if not c:
        raise ValueError(f"知识点不存在: {concept_id}")
    for k in ("name", "definition", "explanation"):
        if fields.get(k) is not None:
            setattr(c, k, fields[k])
    if fields.get("aliases") is not None:
        c.aliases_json = json.dumps(fields["aliases"], ensure_ascii=False)
    if fields.get("difficulty") is not None:
        c.difficulty = max(1, min(5, int(fields["difficulty"])))
    s.commit()
    return _concept_dict(c)


def get_concept(concept_id: str) -> dict | None:
    s = get_session()
    c = s.get(Concept, concept_id)
    return _concept_dict(c) if c else None


def list_concepts(course_id: str = "", status: str = "", limit: int = 200) -> dict:
    s = get_session()
    q = select(Concept).order_by(Concept.created_at)
    if course_id:
        q = q.where(Concept.course_id == course_id)
    if status:
        q = q.where(Concept.status == status)
    items = [_concept_dict(c) for c in s.scalars(q.limit(limit)).all()]
    return {"count": len(items), "concepts": items}


def approve_concept(concept_id: str) -> dict:
    s = get_session()
    c = s.get(Concept, concept_id)
    if not c:
        raise ValueError(f"知识点不存在: {concept_id}")
    c.status = "approved"
    c.source_type = "human_reviewed" if c.source_type == "ai_extracted" else c.source_type
    s.commit()
    return _concept_dict(c)


# ---------------- 题目 ----------------

def create_question(course_id: str, stem: str, qtype: str = "choice",
                    options: list[str] | None = None, answer: str = "",
                    explanation: str = "", year: str = "",
                    source_document_id: str = "", status: str = "draft") -> dict:
    s = get_session()
    q = Question(
        id=new_id("question"), course_id=course_id, qtype=qtype, stem=stem,
        options_json=json.dumps(options or [], ensure_ascii=False),
        answer=answer, explanation=explanation, year=year,
        source_document_id=source_document_id, status=status,
    )
    s.add(q)
    s.commit()
    from ..database import fts_exec_write
    fts_exec_write(
        "INSERT INTO questions_fts(question_id, stem) VALUES (?, ?)", (q.id, q.stem))
    return _question_dict(q)


def get_question(question_id: str) -> dict | None:
    s = get_session()
    q = s.get(Question, question_id)
    return _question_dict(q) if q else None


def list_questions(course_id: str = "", status: str = "", limit: int = 200) -> dict:
    s = get_session()
    q = select(Question).order_by(Question.created_at)
    if course_id:
        q = q.where(Question.course_id == course_id)
    if status:
        q = q.where(Question.status == status)
    items = [_question_dict(x) for x in s.scalars(q.limit(limit)).all()]
    return {"count": len(items), "questions": items}


def approve_question(question_id: str) -> dict:
    s = get_session()
    q = s.get(Question, question_id)
    if not q:
        raise ValueError(f"题目不存在: {question_id}")
    q.status = "approved"
    s.commit()
    return _question_dict(q)


# ---------------- 关系 ----------------

def _would_cycle(s, course_id: str, source_id: str, target_id: str,
                 relation_type: str) -> bool:
    """检查添加 source→target 前置关系是否成环（仅 concept 间的前置边）。"""
    if relation_type not in PREREQ_TYPES:
        return False
    # target 若能沿前置边到达 source，则成环
    adj: dict[str, list[str]] = defaultdict(list)
    for r in s.scalars(
        select(Relation).where(
            Relation.course_id == course_id,
            Relation.relation_type.in_(list(PREREQ_TYPES)),
            Relation.source_type == "concept",
            Relation.target_type == "concept",
        )
    ).all():
        adj[r.source_id].append(r.target_id)
    adj[source_id].append(target_id)
    # DFS 从 target 出发看能否到 source
    stack, seen = [target_id], set()
    while stack:
        node = stack.pop()
        if node == source_id:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(adj.get(node, []))
    return False


def add_relation(course_id: str, source_type: str, source_id: str,
                 target_type: str, target_id: str, relation_type: str,
                 evidence: str = "", source: str = "manual") -> dict:
    if relation_type not in RELATION_TYPES:
        raise ValueError(f"未知关系类型: {relation_type}")
    s = get_session()
    if source_type == "concept":
        if not s.get(Concept, source_id):
            raise ValueError(f"知识点不存在: {source_id}")
    if target_type == "concept":
        if not s.get(Concept, target_id):
            raise ValueError(f"知识点不存在: {target_id}")
    if target_type == "question" and not s.get(Question, target_id):
        raise ValueError(f"题目不存在: {target_id}")
    if source_type == "question" and not s.get(Question, source_id):
        raise ValueError(f"题目不存在: {source_id}")

    if _would_cycle(s, course_id, source_id, target_id, relation_type):
        raise ValueError("添加该前置关系会形成循环依赖")

    existing = s.scalars(
        select(Relation).where(
            Relation.course_id == course_id,
            Relation.source_type == source_type, Relation.source_id == source_id,
            Relation.target_type == target_type, Relation.target_id == target_id,
            Relation.relation_type == relation_type,
        )
    ).first()
    if existing:
        return _relation_dict(existing) | {"deduplicated": True}
    r = Relation(
        id=new_id("relation"), course_id=course_id,
        source_type=source_type, source_id=source_id,
        target_type=target_type, target_id=target_id,
        relation_type=relation_type, evidence=evidence, source=source,
        status="approved" if source == "human_reviewed" else "draft",
    )
    s.add(r)
    s.commit()
    return _relation_dict(r)


def add_prerequisite(course_id: str, concept_id: str, prerequisite_id: str,
                     required: bool = True, evidence: str = "") -> dict:
    return add_relation(
        course_id=course_id, source_type="concept", source_id=concept_id,
        target_type="concept", target_id=prerequisite_id,
        relation_type="prerequisite_required" if required else "prerequisite_recommended",
        evidence=evidence,
    )


def remove_relation(relation_id: str) -> dict:
    s = get_session()
    r = s.get(Relation, relation_id)
    if not r:
        raise ValueError(f"关系不存在: {relation_id}")
    s.delete(r)
    s.commit()
    return {"removed": relation_id}


def get_relations(course_id: str = "", concept_id: str = "") -> dict:
    s = get_session()
    q = select(Relation)
    if course_id:
        q = q.where(Relation.course_id == course_id)
    if concept_id:
        q = q.where(
            (Relation.source_id == concept_id) | (Relation.target_id == concept_id)
        )
    items = [_relation_dict(r) for r in s.scalars(q).all()]
    return {"count": len(items), "relations": items}


def get_prerequisites(concept_id: str, required_only: bool = False) -> dict:
    """返回某知识点的前置知识（它依赖谁）。"""
    s = get_session()
    rel_type = "prerequisite_required" if required_only else None
    q = select(Relation).where(
        Relation.source_type == "concept", Relation.source_id == concept_id,
        Relation.target_type == "concept",
        Relation.relation_type.in_(list(PREREQ_TYPES)),
    )
    if rel_type:
        q = q.where(Relation.relation_type == rel_type)
    prereqs = []
    for r in s.scalars(q).all():
        c = s.get(Concept, r.target_id)
        prereqs.append({
            "relation_id": r.id, "relation_type": r.relation_type,
            "concept": _concept_dict(c) if c else {"id": r.target_id},
        })
    return {"concept_id": concept_id, "prerequisites": prereqs}


def get_dependents(concept_id: str) -> dict:
    """哪些知识点依赖它。"""
    s = get_session()
    deps = []
    for r in s.scalars(select(Relation).where(
        Relation.target_type == "concept", Relation.target_id == concept_id,
        Relation.relation_type.in_(list(PREREQ_TYPES)),
    )).all():
        c = s.get(Concept, r.source_id)
        deps.append({"relation_id": r.id, "relation_type": r.relation_type,
                     "concept": _concept_dict(c) if c else {"id": r.source_id}})
    return {"concept_id": concept_id, "dependents": deps}


def get_concept_graph(course_id: str) -> dict:
    """返回节点+边，供前端可视化。"""
    s = get_session()
    concepts = s.scalars(select(Concept).where(Concept.course_id == course_id)).all()
    rels = s.scalars(select(Relation).where(Relation.course_id == course_id)).all()
    nodes = [{"id": c.id, "label": c.name, "status": c.status} for c in concepts]
    edges = [{
        "id": r.id, "source": r.source_id, "target": r.target_id,
        "relation_type": r.relation_type, "label": r.relation_type,
    } for r in rels]
    return {"course_id": course_id, "nodes": nodes, "edges": edges}


def _topo_order(s, course_id: str, concept_ids: set[str]) -> list[str]:
    """前置依赖拓扑排序：前置在前。"""
    adj: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = {cid: 0 for cid in concept_ids}
    for r in s.scalars(select(Relation).where(
        Relation.course_id == course_id,
        Relation.relation_type.in_(list(PREREQ_TYPES)),
        Relation.source_type == "concept", Relation.target_type == "concept",
    )).all():
        if r.source_id in concept_ids and r.target_id in concept_ids:
            adj[r.target_id].append(r.source_id)  # target 是前置
            indeg[r.source_id] = indeg.get(r.source_id, 0) + 1
    queue = [cid for cid, d in indeg.items() if d == 0]
    order = []
    while queue:
        node = queue.pop(0)
        order.append(node)
        for nxt in adj.get(node, []):
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    # 有环时把剩余节点附在末尾
    rest = [cid for cid in concept_ids if cid not in order]
    return order + rest


def get_learning_path(course_id: str, target_concept_id: str | None = None) -> dict:
    """学习路径 = 所有知识点按前置依赖拓扑排序；给定目标时只保留其祖先闭包。"""
    s = get_session()
    q = select(Concept).where(Concept.course_id == course_id)
    if target_concept_id:
        # 收集目标的全部前置祖先
        ancestors: set[str] = set()
        stack = [target_concept_id]
        while stack:
            node = stack.pop()
            for r in s.scalars(select(Relation).where(
                Relation.source_type == "concept", Relation.source_id == node,
                Relation.target_type == "concept",
                Relation.relation_type.in_(list(PREREQ_TYPES)),
            )).all():
                if r.target_id not in ancestors:
                    ancestors.add(r.target_id)
                    stack.append(r.target_id)
        q = q.where(Concept.id.in_(list(ancestors | {target_concept_id})))
    concepts = s.scalars(q).all()
    ids = {c.id for c in concepts}
    order = _topo_order(s, course_id, ids)
    by_id = {c.id: _concept_dict(c) for c in concepts}
    return {
        "course_id": course_id,
        "target_concept_id": target_concept_id,
        "path": [by_id[cid] for cid in order if cid in by_id],
    }


# ---------------- 题目-知识点关联 ----------------

def link_question_concept(question_id: str, concept_id: str,
                          relation_type: str = "tested_by") -> dict:
    s = get_session()
    q = s.get(Question, question_id)
    c = s.get(Concept, concept_id)
    if not q or not c:
        raise ValueError("题目或知识点不存在")
    if relation_type == "tested_by":
        # 语义：question --tested_by--> concept 表示 concept 被该题考查
        # 统一存储为 concept -> question 的 tested_by 边，查询时注意方向
        return add_relation(
            course_id=q.course_id, source_type="concept", source_id=concept_id,
            target_type="question", target_id=question_id,
            relation_type="tested_by",
        )
    return add_relation(
        course_id=q.course_id, source_type="question", source_id=question_id,
        target_type="concept", target_id=concept_id,
        relation_type=relation_type,
    )


def get_concept_questions(concept_id: str, top_k: int = 20) -> dict:
    """返回考查该知识点的题目。"""
    s = get_session()
    qids = [r.target_id for r in s.scalars(select(Relation).where(
        Relation.source_type == "concept", Relation.source_id == concept_id,
        Relation.target_type == "question", Relation.relation_type == "tested_by",
    )).all()]
    questions = []
    for qid in qids[:top_k]:
        q = s.get(Question, qid)
        if q:
            questions.append(_question_dict(q))
    return {"concept_id": concept_id, "count": len(questions), "questions": questions}


def find_similar_questions(question_id: str = "", stem: str = "",
                           course_id: str = "", top_k: int = 10) -> dict:
    return rag_service.search_similar_questions(
        question_id=question_id, stem=stem, course_id=course_id, top_k=top_k)


# ---------------- 考频与优先级 ----------------

def calculate_exam_frequency(course_id: str) -> dict:
    """按年份统计每个知识点被考查的题数。数据来源：tested_by 关系 + 题目 year 字段。

    注意：这是历史题库统计，不代表未来考试概率。
    """
    s = get_session()
    rels = s.scalars(select(Relation).where(
        Relation.course_id == course_id,
        Relation.source_type == "concept", Relation.target_type == "question",
        Relation.relation_type == "tested_by",
    )).all()
    freq: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rels:
        q = s.get(Question, r.target_id)
        year = (q.year if q else "") or "未知年份"
        freq[r.source_id][year] += 1
    result = []
    for cid, years in freq.items():
        c = s.get(Concept, cid)
        total = sum(years.values())
        result.append({
            "concept_id": cid,
            "concept_name": c.name if c else cid,
            "total_count": total,
            "by_year": dict(years),
            "note": "基于当前题库统计，非未来考试概率",
        })
    result.sort(key=lambda x: -x["total_count"])
    return {"course_id": course_id, "exam_frequency": result}


def calculate_exam_priority(course_id: str) -> dict:
    """综合考频、难度、前置被依赖数计算复习优先级（0-1，越高越优先）。"""
    freq_data = calculate_exam_frequency(course_id)["exam_frequency"]
    s = get_session()
    concepts = {c.id: c for c in s.scalars(
        select(Concept).where(Concept.course_id == course_id)).all()}
    # 被依赖计数（多少知识点把它当必要前置）
    dep_count: dict[str, int] = defaultdict(int)
    for r in s.scalars(select(Relation).where(
        Relation.course_id == course_id,
        Relation.relation_type == "prerequisite_required",
        Relation.target_type == "concept",
    )).all():
        dep_count[r.target_id] += 1
    max_freq = max((f["total_count"] for f in freq_data), default=1) or 1
    priorities = []
    freq_map = {f["concept_id"]: f for f in freq_data}
    for cid, c in concepts.items():
        f = freq_map.get(cid, {"total_count": 0})
        freq_score = f["total_count"] / max_freq
        diff_score = (c.difficulty or 3) / 5
        dep_score = min(dep_count.get(cid, 0) / 3, 1.0)
        score = round(0.5 * freq_score + 0.2 * diff_score + 0.3 * dep_score, 4)
        priorities.append({
            "concept_id": cid, "concept_name": c.name,
            "priority_score": score,
            "exam_count": f["total_count"],
            "difficulty": c.difficulty,
            "dependent_count": dep_count.get(cid, 0),
        })
    priorities.sort(key=lambda x: -x["priority_score"])
    return {"course_id": course_id, "priorities": priorities,
            "note": "优先级为启发式评分，考频基于现有题库统计"}


def analyze_exam_coverage(course_id: str) -> dict:
    """考点覆盖分析：哪些知识点有题、哪些没有。"""
    freq = calculate_exam_frequency(course_id)["exam_frequency"]
    covered = {f["concept_id"] for f in freq}
    s = get_session()
    all_cons = s.scalars(select(Concept).where(Concept.course_id == course_id)).all()
    uncovered = [{"concept_id": c.id, "name": c.name} for c in all_cons if c.id not in covered]
    return {
        "course_id": course_id,
        "total_concepts": len(all_cons),
        "covered_concepts": len(covered),
        "uncovered_concepts": uncovered,
        "coverage_ratio": round(len(covered) / len(all_cons), 4) if all_cons else 0,
    }
