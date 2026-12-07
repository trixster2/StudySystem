"""知识+联系层服务：知识点、题目、关系网络、层级、相似边。

职责边界（审计口径）：
- 负责：CRUD、层级树(parent_id)、前置DAG(relations)、相似边批量构建、审核门禁；
- 不负责：抽取、分类、判分、掌握度、考频解读——判断归 Agent。
"""
from __future__ import annotations

import json
import re
from collections import defaultdict

from sqlalchemy import select

from ..database import get_session
from ..ids import new_id
from ..models import Concept, Question, Relation

RELATION_TYPES = {
    "prerequisite_required", "prerequisite_recommended",
    "related", "tested_by", "similar_to", "derived_from", "illustrates",
}
PREREQ_TYPES = {"prerequisite_required", "prerequisite_recommended"}
DOC_TYPE_EXAM = "exam"


def _concept_dict(c: Concept, s=None, with_depth: bool = True) -> dict:
    d = {
        "id": c.id, "course_id": c.course_id, "name": c.name,
        "aliases": json.loads(c.aliases_json or "[]"),
        "definition": c.definition, "explanation": c.explanation,
        "difficulty": c.difficulty, "parent_id": c.parent_id,
        "status": c.status, "source_type": c.source_type,
        "created_at": c.created_at.isoformat(),
    }
    if with_depth:
        d["depth"] = _depth_of(s, c) if s else _depth_standalone(c)
    return d


def _depth_standalone(c: Concept) -> int:
    return 0  # 无 session 时不计算，调用方应传 session


def _depth_of(s, c: Concept, limit: int = 64) -> int:
    depth, seen, cur = 0, set(), c
    while cur.parent_id and cur.parent_id not in seen and depth < limit:
        seen.add(cur.id)
        parent = s.get(Concept, cur.parent_id)
        if not parent:
            break
        depth += 1
        cur = parent
    return depth


def _question_dict(q: Question) -> dict:
    return {
        "id": q.id, "course_id": q.course_id, "qtype": q.qtype,
        "stem": q.stem, "options": json.loads(q.options_json or "[]"),
        "answer": q.answer, "explanation": q.explanation,
        "year": q.year, "source_document_id": q.source_document_id,
        "code": q.code, "image_path": q.image_path,
        "status": q.status, "created_at": q.created_at.isoformat(),
    }


def _relation_dict(r: Relation) -> dict:
    return {
        "id": r.id, "course_id": r.course_id,
        "source_type": r.source_type, "source_id": r.source_id,
        "target_type": r.target_type, "target_id": r.target_id,
        "relation_type": r.relation_type, "score": r.score,
        "evidence": r.evidence, "source": r.source, "status": r.status,
        "created_at": r.created_at.isoformat(),
    }


# ---------------- 知识点 ----------------

MAX_CONCEPT_DEPTH = 3  # 层级最多 3 层（根=1）


def _check_parent(s, concept: Concept, parent_id: str | None) -> None:
    """parent_id 不变式：同课程、非自环、祖先链无环、层级<=3。"""
    if parent_id is None:
        return
    if parent_id == concept.id:
        raise ValueError("知识点不能以自己为父节点")
    parent = s.get(Concept, parent_id)
    if not parent:
        raise ValueError(f"父知识点不存在: {parent_id}")
    if parent.course_id != concept.course_id:
        raise ValueError("父知识点必须属于同一课程")
    # 祖先链无环：沿 parent 向上走，不得遇到 concept 自身
    seen, cur, depth = {concept.id}, parent, 0
    while cur and cur.parent_id and depth < 64:
        if cur.parent_id in seen:
            raise ValueError("设置该父节点会形成循环")
        seen.add(cur.parent_id)
        cur = s.get(Concept, cur.parent_id)
        depth += 1
    # 深度：parent 的祖先数 >= 2 说明 parent 已在第 3 层，再挂就是第 4 层
    if _depth_of(s, parent) >= MAX_CONCEPT_DEPTH - 1:
        raise ValueError(f"知识层级最多 {MAX_CONCEPT_DEPTH} 层")


def create_concept(course_id: str, name: str, aliases: list[str] | None = None,
                   definition: str = "", explanation: str = "",
                   difficulty: int = 3, status: str = "draft",
                   source_type: str = "manual",
                   parent_id: str | None = None) -> dict:
    with get_session() as s:
        c = Concept(
            id=new_id("concept"), course_id=course_id, name=name,
            aliases_json=json.dumps(aliases or [], ensure_ascii=False),
            definition=definition, explanation=explanation,
            difficulty=max(1, min(5, difficulty)), status=status,
            source_type=source_type, parent_id=parent_id,
        )
        if parent_id:
            _check_parent(s, c, parent_id)
        s.add(c)
        s.commit()
        return _concept_dict(c, s)


def update_concept(concept_id: str, **fields) -> dict:
    with get_session() as s:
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
        if "parent_id" in fields:
            _check_parent(s, c, fields["parent_id"])
            c.parent_id = fields["parent_id"]
        s.commit()
        return _concept_dict(c, s)


def get_concept(concept_id: str) -> dict | None:
    with get_session() as s:
        c = s.get(Concept, concept_id)
        return _concept_dict(c, s) if c else None


def list_concepts(course_id: str = "", status: str = "",
                  parent_id: str | None = None, limit: int = 500) -> dict:
    with get_session() as s:
        q = select(Concept).order_by(Concept.created_at)
        if course_id:
            q = q.where(Concept.course_id == course_id)
        if status:
            q = q.where(Concept.status == status)
        if parent_id is not None:
            q = q.where(Concept.parent_id == (parent_id or None))
        items = [_concept_dict(c, s) for c in s.scalars(q.limit(limit)).all()]
        return {"count": len(items), "concepts": items}


def approve_concept(concept_id: str) -> dict:
    """审核门禁：definition 必须非空。"""
    with get_session() as s:
        c = s.get(Concept, concept_id)
        if not c:
            raise ValueError(f"知识点不存在: {concept_id}")
        if not (c.definition or "").strip():
            raise ValueError("审核失败：definition 为空，知识点缺少定义")
        c.status = "approved"
        c.source_type = "human_reviewed" if c.source_type == "ai_extracted" else c.source_type
        s.commit()
        return _concept_dict(c, s)


# ---------------- 题目 ----------------

def create_question(course_id: str, stem: str, qtype: str = "choice",
                    options: list[str] | None = None, answer: str = "",
                    explanation: str = "", year: str = "",
                    source_document_id: str = "", status: str = "draft",
                    code: str = "", image_path: str = "") -> dict:
    with get_session() as s:
        q = Question(
            id=new_id("question"), course_id=course_id, qtype=qtype, stem=stem,
            options_json=json.dumps(options or [], ensure_ascii=False),
            answer=answer, explanation=explanation, year=year,
            source_document_id=source_document_id, status=status,
            code=code, image_path=image_path,
        )
        s.add(q)
        s.commit()
        from ..database import fts_exec_write
        fts_exec_write(
            "INSERT INTO questions_fts(question_id, stem) VALUES (?, ?)", (q.id, q.stem))
        return _question_dict(q)


def get_question(question_id: str) -> dict | None:
    with get_session() as s:
        q = s.get(Question, question_id)
        return _question_dict(q) if q else None


def list_questions(course_id: str = "", status: str = "", qtype: str = "",
                   year: str = "", source_document_id: str = "",
                   limit: int = 500) -> dict:
    with get_session() as s:
        q = select(Question).order_by(Question.created_at)
        if course_id:
            q = q.where(Question.course_id == course_id)
        if status:
            q = q.where(Question.status == status)
        if qtype:
            q = q.where(Question.qtype == qtype)
        if year:
            q = q.where(Question.year == year)
        if source_document_id:
            q = q.where(Question.source_document_id == source_document_id)
        items = [_question_dict(x) for x in s.scalars(q.limit(limit)).all()]
        return {"count": len(items), "questions": items}


def approve_question(question_id: str) -> dict:
    """审核门禁：按题型校验必填项与关联。"""
    with get_session() as s:
        q = s.get(Question, question_id)
        if not q:
            raise ValueError(f"题目不存在: {question_id}")
        if not (q.stem or "").strip():
            raise ValueError("审核失败：stem 为空")
        if q.qtype == "choice":
            opts = json.loads(q.options_json or "[]")
            if not opts or not (q.answer or "").strip():
                raise ValueError("审核失败：choice 题需要非空 options 和 answer")
        elif q.qtype in ("fill", "calc", "essay", "example"):
            if not (q.answer or "").strip():
                raise ValueError(f"审核失败：{q.qtype} 题需要 answer")
        # 关联门禁：真题至少一条 tested_by，例题至少一条 illustrates
        if q.qtype == "example":
            rel = s.scalars(select(Relation).where(
                Relation.target_type == "question", Relation.target_id == q.id,
                Relation.relation_type == "illustrates")).first()
            if not rel:
                raise ValueError("审核失败：例题需要至少一条 illustrates 关系")
        else:
            rel = s.scalars(select(Relation).where(
                Relation.target_type == "question", Relation.target_id == q.id,
                Relation.relation_type == "tested_by")).first()
            if not rel:
                raise ValueError("审核失败：题目需要至少一条 tested_by 关系")
        q.status = "approved"
        s.commit()
        return _question_dict(q)


# ---------------- 关系 ----------------

def _would_cycle_prereq(s, course_id: str, source_id: str, target_id: str,
                        relation_type: str) -> bool:
    if relation_type not in PREREQ_TYPES:
        return False
    adj: dict[str, list[str]] = defaultdict(list)
    for r in s.scalars(select(Relation).where(
        Relation.course_id == course_id,
        Relation.relation_type.in_(list(PREREQ_TYPES)),
        Relation.source_type == "concept", Relation.target_type == "concept",
    )).all():
        adj[r.source_id].append(r.target_id)
    adj[source_id].append(target_id)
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


def _endpoint_course(s, typ: str, oid: str) -> str:
    if typ == "concept":
        o = s.get(Concept, oid)
    elif typ == "question":
        o = s.get(Question, oid)
    else:
        raise ValueError(f"未知端点类型: {typ}")
    if not o:
        raise ValueError(f"端点不存在: {typ}:{oid}")
    return o.course_id


def add_relation(course_id: str, source_type: str, source_id: str,
                 target_type: str, target_id: str, relation_type: str,
                 evidence: str = "", source: str = "manual",
                 score: float = 0.0) -> dict:
    """添加关系。不变式：两端存在、同课程、前置无环、score∈[0,1]。"""
    if relation_type not in RELATION_TYPES:
        raise ValueError(f"未知关系类型: {relation_type}，可选 {sorted(RELATION_TYPES)}")
    if not (0.0 <= float(score) <= 1.0):
        raise ValueError("score 必须在 [0,1]")
    with get_session() as s:
        sc = _endpoint_course(s, source_type, source_id)
        tc = _endpoint_course(s, target_type, target_id)
        if sc != course_id or tc != course_id:
            raise ValueError("关系两端必须属于指定 course_id")
        if sc != tc:
            raise ValueError("关系两端必须属于同一课程（跨科目匹配无效）")
        if _would_cycle_prereq(s, course_id, source_id, target_id, relation_type):
            raise ValueError("添加该前置关系会形成循环依赖")

        existing = s.scalars(select(Relation).where(
            Relation.course_id == course_id,
            Relation.source_type == source_type, Relation.source_id == source_id,
            Relation.target_type == target_type, Relation.target_id == target_id,
            Relation.relation_type == relation_type,
        )).first()
        if existing:
            if score and abs(existing.score - score) > 1e-6:
                existing.score = score
                s.commit()
            return _relation_dict(existing) | {"deduplicated": True}
        r = Relation(
            id=new_id("relation"), course_id=course_id,
            source_type=source_type, source_id=source_id,
            target_type=target_type, target_id=target_id,
            relation_type=relation_type, score=float(score),
            evidence=evidence, source=source,
            status="approved" if source == "human_reviewed" else "draft",
        )
        s.add(r)
        s.commit()
        return _relation_dict(r)


def link_question_concept(question_id: str, concept_id: str,
                          relation_type: str = "tested_by",
                          score: float = 1.0) -> dict:
    """题目-知识点关联。默认 tested_by：concept --tested_by--> question。"""
    with get_session() as s:
        q = s.get(Question, question_id)
        c = s.get(Concept, concept_id)
        if not q or not c:
            raise ValueError("题目或知识点不存在")
        if relation_type == "tested_by":
            return add_relation(
                course_id=q.course_id, source_type="concept", source_id=concept_id,
                target_type="question", target_id=question_id,
                relation_type="tested_by", score=score)
        if relation_type == "illustrates":
            # 例题：concept --illustrates--> question
            return add_relation(
                course_id=q.course_id, source_type="concept", source_id=concept_id,
                target_type="question", target_id=question_id,
                relation_type="illustrates", score=score)
        return add_relation(
            course_id=q.course_id, source_type="question", source_id=question_id,
            target_type="concept", target_id=concept_id,
            relation_type=relation_type, score=score)


def remove_relation(relation_id: str) -> dict:
    with get_session() as s:
        r = s.get(Relation, relation_id)
        if not r:
            raise ValueError(f"关系不存在: {relation_id}")
        s.delete(r)
        s.commit()
        return {"removed": relation_id}


def get_relations(course_id: str = "", concept_id: str = "",
                  relation_type: str = "", status: str = "",
                  limit: int = 1000) -> dict:
    with get_session() as s:
        q = select(Relation)
        if course_id:
            q = q.where(Relation.course_id == course_id)
        if concept_id:
            q = q.where((Relation.source_id == concept_id) |
                        (Relation.target_id == concept_id))
        if relation_type:
            q = q.where(Relation.relation_type == relation_type)
        if status:
            q = q.where(Relation.status == status)
        items = [_relation_dict(r) for r in s.scalars(q.limit(limit)).all()]
        return {"count": len(items), "relations": items}


# ---------------- 图谱 ----------------

def get_concept_graph(course_id: str, include_questions: bool = False) -> dict:
    """知识关系图。默认只含 concept 节点与 concept 间边；
    include_questions=True 时补 question 节点与 tested_by/illustrates/similar_to 边。"""
    with get_session() as s:
        concepts = s.scalars(select(Concept).where(Concept.course_id == course_id)).all()
        node_ids = {c.id for c in concepts}
        rels = s.scalars(select(Relation).where(Relation.course_id == course_id)).all()
        nodes = [{"id": c.id, "label": c.name, "type": "concept",
                  "status": c.status, "depth": _depth_of(s, c),
                  "parent_id": c.parent_id} for c in concepts]
        edges = []
        qnodes_added = set()
        for r in rels:
            if r.source_type == "concept" and r.target_type == "concept":
                if r.source_id in node_ids and r.target_id in node_ids:
                    edges.append({"id": r.id, "source": r.source_id,
                                  "target": r.target_id,
                                  "relation_type": r.relation_type,
                                  "score": r.score})
            elif include_questions and r.target_type == "question":
                q = s.get(Question, r.target_id)
                if q and q.id not in qnodes_added:
                    qnodes_added.add(q.id)
                    nodes.append({"id": q.id, "label": q.stem[:40], "type": "question",
                                  "status": q.status, "qtype": q.qtype})
                if r.source_id in node_ids:
                    edges.append({"id": r.id, "source": r.source_id,
                                  "target": r.target_id,
                                  "relation_type": r.relation_type,
                                  "score": r.score})
        # 层级边：parent_id 不是 relations 表里的边，但图需要它才能成树
        for c in concepts:
            if c.parent_id and c.parent_id in node_ids:
                edges.append({"id": f"parent_{c.id}", "source": c.parent_id,
                              "target": c.id, "relation_type": "parent_of",
                              "score": 0.0})
        return {"course_id": course_id, "nodes": nodes, "edges": edges,
                "note": "parent_of 是层级(parent_id)，prerequisite_* 是前置依赖，两者不同"}


def get_prerequisite_chain(entity_type: str, entity_id: str,
                           max_depth: int = 8) -> dict:
    """前置链：做某题/学某概念前需要补齐的知识点，按「先学后用」拓扑序返回。

    - entity_type='question'：先经 tested_by / illustrates 找到关联概念，再收集其前置；
    - entity_type='concept'：直接以该概念为目标；
    - 前置边方向：source 依赖 target（source 的前置是 target），收集 target 侧祖先；
    - 返回 concepts 按拓扑序（前置在前），每项含定义/解析，供 Agent 组织讲解。
    """
    with get_session() as s:
        targets: list[Concept] = []
        if entity_type == "question":
            q = s.get(Question, entity_id)
            if not q:
                raise ValueError(f"题目不存在: {entity_id}")
            rels = s.scalars(select(Relation).where(
                Relation.course_id == q.course_id,
                Relation.target_type == "question", Relation.target_id == q.id,
                Relation.relation_type.in_(["tested_by", "illustrates"]))).all()
            for r in rels:
                if r.source_type == "concept":
                    c = s.get(Concept, r.source_id)
                    if c:
                        targets.append(c)
            if not targets:
                return {"entity_type": entity_type, "entity_id": entity_id,
                        "targets": [], "prerequisites": [], "count": 0,
                        "note": "该题未关联任何知识点"}
        elif entity_type == "concept":
            c = s.get(Concept, entity_id)
            if not c:
                raise ValueError(f"知识点不存在: {entity_id}")
            targets = [c]
        else:
            raise ValueError(f"entity_type 必须是 question 或 concept: {entity_type}")

        course_id = targets[0].course_id
        # 收集所有前置祖先（concept→concept 的 prerequisite_* 边，source 依赖 target）
        prereq_ids: set[str] = set()
        stack = [t.id for t in targets]
        seen = set(stack)
        while stack and len(prereq_ids) < 500:
            cur = stack.pop()
            for r in s.scalars(select(Relation).where(
                Relation.course_id == course_id,
                Relation.source_type == "concept", Relation.source_id == cur,
                Relation.target_type == "concept",
                Relation.relation_type.in_(list(PREREQ_TYPES)))).all():
                if r.target_id not in seen:
                    seen.add(r.target_id)
                    prereq_ids.add(r.target_id)
                    stack.append(r.target_id)
        # 拓扑排序：前置在前（Kahn，按 created_at 稳定）
        nodes = {t.id for t in targets} | prereq_ids
        indeg = {n: 0 for n in nodes}
        adj: dict[str, list[str]] = defaultdict(list)
        for r in s.scalars(select(Relation).where(
            Relation.course_id == course_id,
            Relation.source_type == "concept", Relation.source_id.in_(list(nodes)),
            Relation.target_type == "concept", Relation.target_id.in_(list(nodes)),
            Relation.relation_type.in_(list(PREREQ_TYPES)))).all():
            adj[r.target_id].append(r.source_id)  # target → source（先学 target）
            indeg[r.source_id] += 1
        ready = sorted([n for n in nodes if indeg[n] == 0],
                       key=lambda n: s.get(Concept, n).created_at)
        order: list[str] = []
        while ready:
            n = ready.pop(0)
            order.append(n)
            for m in sorted(adj.get(n, [])):
                indeg[m] -= 1
                if indeg[m] == 0:
                    ready.append(m)
            ready.sort(key=lambda x: s.get(Concept, x).created_at)
        concepts = []
        for cid_ in order:
            c = s.get(Concept, cid_)
            if c:
                concepts.append(_concept_dict(c, s))
        return {
            "entity_type": entity_type, "entity_id": entity_id,
            "targets": [{"id": t.id, "name": t.name} for t in targets],
            "prerequisites": concepts, "count": len(concepts),
            "note": "拓扑序：前置在前；讲解与组卷由调用方 Agent 完成",
        }


# ---------------- 相似边（真题↔真题） ----------------

def _tokens(text: str) -> set[str]:
    """ASCII 词 + 中文 bigram（连续汉字串切相邻二字组）。"""
    tokens: set[str] = set()
    for m in re.finditer(r"[A-Za-z0-9_]+", (text or "").lower()):
        if len(m.group()) >= 2:
            tokens.add(m.group())
    for m in re.finditer(r"[一-鿿]+", text or ""):
        run = m.group()
        if len(run) < 2:
            tokens.add(run)
        else:
            tokens.update(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def build_similarity_edges(course_id: str, threshold: float = 0.3,
                           top_k: int = 5, rebuild: bool = True) -> dict:
    """批量构建真题相似边（similar_to，question↔question）。

    - 范围：同课程、qtype != 'example'、stem 非空；跨科目不产生边。
    - 相似度：题干 token Jaccard（词面相似，非语义相似，非正确率）。
    - 方向规范：(min_id, max_id)；幂等：rebuild=True 先删该课程全部
      similar_to 边再写入；重复执行边数不变。
    """
    import time
    with get_session() as s:
        questions = [q for q in s.scalars(
            select(Question).where(Question.course_id == course_id,
                                   Question.qtype != "example",
                                   Question.stem != "")).all()]
        t0 = time.time()
        token_map = {q.id: _tokens(q.stem) for q in questions}
        # 每题的 top_k 邻居
        edges: list[tuple[str, str, float]] = []
        for i, a in enumerate(questions):
            scored = []
            for b in questions:
                if a.id == b.id:
                    continue
                sim = _jaccard(token_map[a.id], token_map[b.id])
                if sim >= threshold:
                    scored.append((sim, b.id))
            scored.sort(key=lambda x: -x[0])
            for sim, bid in scored[:top_k]:
                lo, hi = sorted([a.id, bid])
                edges.append((lo, hi, sim))
        # 去重（无向边只保留一条，取最高分）
        best: dict[tuple[str, str], float] = {}
        for lo, hi, sim in edges:
            key = (lo, hi)
            if key not in best or sim > best[key]:
                best[key] = sim

        removed = 0
        if rebuild:
            old = s.scalars(select(Relation).where(
                Relation.course_id == course_id,
                Relation.relation_type == "similar_to")).all()
            removed = len(old)
            for r in old:
                s.delete(r)
            s.flush()

        created = 0
        existing_pairs = {(r.source_id, r.target_id) for r in s.scalars(
            select(Relation).where(
                Relation.course_id == course_id,
                Relation.relation_type == "similar_to")).all()}
        for (lo, hi), sim in best.items():
            if (lo, hi) in existing_pairs:
                continue
            s.add(Relation(
                id=new_id("relation"), course_id=course_id,
                source_type="question", source_id=lo,
                target_type="question", target_id=hi,
                relation_type="similar_to", score=round(sim, 4),
                evidence=f"jaccard={sim:.4f}", source="algorithm",
                status="approved",
            ))
            created += 1
        s.commit()
        return {
            "course_id": course_id, "threshold": threshold, "top_k": top_k,
            "questions_scanned": len(questions),
            "edges_written": created, "edges_removed": removed,
            "duration_ms": round((time.time() - t0) * 1000, 1),
            "note": "词面 Jaccard 相似度，非语义相似、非正确率；score 供 Agent 复核",
        }
