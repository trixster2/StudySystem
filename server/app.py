"""StudySystem 独立 Web 界面 + HTTP API。

- 人类：浏览器打开 http://127.0.0.1:8600
- AI：GET/POST /api/search，或直接看 /docs 的 OpenAPI
- 数据：复用 core.services，不复制业务逻辑；MCP 仍保留给工具型 Agent
"""
from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from core.database import get_session, init_db
from core.models import Chunk, Concept, Course, Document, Evidence, Question, Relation
from core.services import document_service as ds
from core.services import graph_service as gs
from core.services import rag_service as rs
from server import page_images as pi

COURSE = "crs_9910d61fe6314bd5"
STATIC = Path(__file__).resolve().parent / "static"
EXAM_IMG = Path(__file__).resolve().parents[1] / "database" / "exam_images"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="StudySystem API",
    description="电路课程知识库：检索、知识点、图谱、文档。人类用网页，Agent 用 HTTP。",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


# ---------------- 基础 ----------------

@app.get("/api/health", tags=["system"])
def health():
    with get_session() as s:
        return {
            "ok": True,
            "course_id": COURSE,
            "documents": s.scalar(select(func.count(Document.id))) or 0,
            "chunks": s.scalar(select(func.count(Chunk.id))) or 0,
            "concepts": s.scalar(select(func.count(Concept.id))) or 0,
        }


@app.get("/api/courses", tags=["system"])
def courses():
    return {"courses": ds.list_courses()}


@app.get("/api/stats", tags=["system"])
def stats(course_id: str = COURSE):
    with get_session() as s:
        docs = s.scalar(select(func.count(Document.id)).where(Document.course_id == course_id)) or 0
        chunks = s.scalar(
            select(func.count(Chunk.id)).join(Document, Chunk.document_id == Document.id)
            .where(Document.course_id == course_id)) or 0
        concepts = s.scalar(select(func.count(Concept.id)).where(Concept.course_id == course_id)) or 0
        modules = s.scalar(select(func.count(Concept.id)).where(
            Concept.course_id == course_id, Concept.parent_id.is_(None))) or 0
        module_ids = select(Concept.id).where(
            Concept.course_id == course_id, Concept.parent_id.is_(None))
        # 只有「自己还有子节点」的才算章节；两级结构（模块→叶子）下章节数为 0
        parent_ids = select(Concept.parent_id).where(
            Concept.course_id == course_id, Concept.parent_id.is_not(None))
        chapters = s.scalar(select(func.count(Concept.id)).where(
            Concept.course_id == course_id,
            Concept.parent_id.in_(module_ids),
            Concept.id.in_(parent_ids))) or 0
        examples = s.scalar(select(func.count(Question.id)).where(
            Question.course_id == course_id, Question.qtype == "example")) or 0
        prereq = s.scalar(select(func.count(Relation.id)).where(
            Relation.course_id == course_id,
            Relation.relation_type == "prerequisite_required")) or 0
        evidence = s.scalar(select(func.count(Evidence.id)).where(
            Evidence.course_id == course_id)) or 0
        exam_doc_ids = [d.id for d in s.scalars(select(Document).where(
            Document.course_id == course_id, Document.doc_type == "exam")).all()]
        exams = s.scalar(select(func.count(Question.id)).where(
            Question.course_id == course_id,
            Question.source_document_id.in_(exam_doc_ids))) or 0
        # 套卷数按 (文档, 年份) 去重：一份 PDF 可能装多套卷
        exam_papers = len(s.execute(
            select(Question.source_document_id, Question.year).where(
                Question.course_id == course_id,
                Question.source_document_id.in_(exam_doc_ids)).distinct()).all())
        by_type = s.execute(
            select(Document.doc_type, func.count(Document.id))
            .where(Document.course_id == course_id).group_by(Document.doc_type)
        ).all()
        return {
            "course_id": course_id,
            "documents": docs,
            "pages": chunks,
            "concepts": concepts - modules - chapters,
            "concept_nodes": concepts,
            "modules": modules,
            "chapters": chapters,
            "examples": examples,
            "exams": exams,
            "exam_papers": exam_papers,
            "prerequisites": prereq,
            "evidence": evidence,
            "doc_types": {k: v for k, v in by_type},
        }


# ---------------- 文档 ----------------

@app.get("/api/documents", tags=["documents"])
def documents(course_id: str = COURSE, doc_type: str = ""):
    items = ds.list_documents(course_id, doc_type)
    with get_session() as s:
        counts = dict(s.execute(
            select(Chunk.document_id, func.count(Chunk.id)).group_by(Chunk.document_id)
        ).all())
    for d in items:
        d["chunk_count"] = counts.get(d["id"], 0)
    return {"count": len(items), "documents": items}


@app.get("/api/documents/{document_id}", tags=["documents"])
def document_detail(document_id: str):
    d = ds.get_document(document_id)
    if not d:
        raise HTTPException(404, "文档不存在")
    st = ds.get_parse_status(document_id)
    return {**d, **st}


@app.get("/api/documents/{document_id}/pages", tags=["documents"])
def document_pages(document_id: str, offset: int = 0, limit: int = 20):
    try:
        return rs.get_chunks(document_id, offset=offset, limit=limit)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/documents/{document_id}/page-image", tags=["documents"],
         responses={200: {"content": {"image/png": {}}}})
def document_page_image(
    document_id: str,
    page: int = Query(..., ge=1, description="页码，从 1 开始"),
    width: int = Query(1200, ge=320, le=2000, description="渲染宽度（像素）"),
):
    """课件原始页面图（PDF 逐页渲染，PPTX 经 PowerPoint 导出）。"""
    try:
        path = pi.get_page_image(document_id, page, width)
    except pi.PageImageError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, media_type="image/png",
                        headers={"Cache-Control": "public, max-age=604800"})


# ---------------- 检索 ----------------

def _enrich_hits(r: dict) -> dict:
    for item in r["results"]:
        item["chapter"] = item.get("title", "")
        item["snippet"] = item["content"][:360]
        item["image_url"] = pi.page_image_url(
            item.get("document_id", ""), item.get("page_number", 0), 360)
    return r


@app.get("/api/search", tags=["search"])
def search(
    q: str = Query(..., min_length=1, description="查询词，中文 2 字以上"),
    course_id: str = COURSE,
    doc_type: str = "",
    document_id: str = "",
    top_k: int = Query(12, ge=1, le=50),
):
    return _enrich_hits(rs.search_chunks(q, course_id=course_id, doc_type=doc_type,
                                         document_id=document_id, top_k=top_k))


class SearchBody(BaseModel):
    query: str = Field(..., min_length=1)
    course_id: str = COURSE
    doc_type: str = ""
    document_id: str = ""
    top_k: int = Field(12, ge=1, le=50)


@app.post("/api/search", tags=["search"])
def search_post(body: SearchBody):
    return _enrich_hits(rs.search_chunks(body.query, course_id=body.course_id,
                                         doc_type=body.doc_type,
                                         document_id=body.document_id, top_k=body.top_k))


# ---------------- 知识点 ----------------

def _brief(c: Concept, child_count: int = 0) -> dict:
    return {
        "id": c.id, "name": c.name, "definition": c.definition,
        "difficulty": c.difficulty, "parent_id": c.parent_id,
        "status": c.status, "child_count": child_count,
    }


@app.get("/api/tree", tags=["concepts"])
def tree(course_id: str = COURSE):
    with get_session() as s:
        rows = s.scalars(select(Concept).where(Concept.course_id == course_id)
                         .order_by(Concept.created_at)).all()
        counts = dict(s.execute(
            select(Concept.parent_id, func.count(Concept.id))
            .where(Concept.course_id == course_id).group_by(Concept.parent_id)
        ).all())
        by_parent: dict[str | None, list[Concept]] = {}
        for c in rows:
            by_parent.setdefault(c.parent_id, []).append(c)

        def build(parent_id: str | None):
            out = []
            for c in by_parent.get(parent_id, []):
                kids = build(c.id)
                out.append({**_brief(c, counts.get(c.id, 0)), "children": kids})
            return out

        return {"course_id": course_id, "modules": build(None)}


@app.get("/api/concepts", tags=["concepts"])
def concepts(
    course_id: str = COURSE,
    parent_id: str | None = None,
    q: str = "",
    limit: int = Query(500, ge=1, le=2000),
):
    with get_session() as s:
        stmt = select(Concept).where(Concept.course_id == course_id)
        if parent_id is not None:
            stmt = stmt.where(Concept.parent_id == (parent_id or None))
        if q:
            stmt = stmt.where(Concept.name.contains(q))
        rows = s.scalars(stmt.order_by(Concept.created_at).limit(limit)).all()
        return {"count": len(rows), "concepts": [_brief(c) for c in rows]}


def _root_concept_name(s, concept_id: str) -> str:
    """沿 parent 链走到顶层，返回顶层节点名（用于判断属于哪个模块）。"""
    cur = s.get(Concept, concept_id)
    for _ in range(8):
        if not cur or not cur.parent_id:
            break
        cur = s.get(Concept, cur.parent_id)
    return cur.name if cur else ""


@app.get("/api/concepts/{concept_id}", tags=["concepts"])
def concept_detail(concept_id: str):
    c = gs.get_concept(concept_id)
    if not c:
        raise HTTPException(404, "知识点不存在")
    with get_session() as s:
        children = s.scalars(select(Concept).where(Concept.parent_id == concept_id)
                             .order_by(Concept.created_at)).all()
        parent = s.get(Concept, c["parent_id"]) if c.get("parent_id") else None
        rels = s.scalars(select(Relation).where(
            Relation.course_id == c["course_id"],
            (Relation.source_id == concept_id) | (Relation.target_id == concept_id),
        )).all()

        def other(r: Relation) -> Concept | None:
            oid = r.target_id if r.source_id == concept_id else r.source_id
            return s.get(Concept, oid) if oid != concept_id else None

        prereqs, dependents, examples, exams = [], [], [], []
        exam_doc_ids = {d.id for d in s.scalars(select(Document).where(
            Document.course_id == c["course_id"], Document.doc_type == "exam")).all()}
        for r in rels:
            if r.relation_type.startswith("prerequisite"):
                if r.source_id == concept_id:
                    o = other(r)
                    if o:
                        prereqs.append({"id": o.id, "name": o.name, "score": r.score})
                else:
                    o = other(r)
                    if o:
                        dependents.append({"id": o.id, "name": o.name, "score": r.score})
            elif r.relation_type == "tested_by" and r.target_type == "question":
                q = s.get(Question, r.target_id)
                if q and q.source_document_id in exam_doc_ids:
                    if q.image_path:
                        img = (f"/exam-images/{Path(q.image_path).parent.name}"
                               f"/{Path(q.image_path).name}")
                    else:
                        ev = s.scalars(select(Evidence).where(
                            Evidence.subject_type == "question",
                            Evidence.subject_id == q.id)).first()
                        pg = ev.page_number if ev else 0
                        img = (f"/api/documents/{q.source_document_id}/page-image"
                               f"?page={pg}&width=640" if pg else "")
                    exams.append({
                        "id": q.id, "code": q.code, "stem": q.stem,
                        "answer": q.answer, "explanation": q.explanation,
                        "image_url": img,
                    })
            elif r.relation_type == "illustrates" and r.target_type == "question":
                q = s.get(Question, r.target_id)
                if q:
                    ev = s.scalars(select(Evidence).where(
                        Evidence.subject_type == "question",
                        Evidence.subject_id == q.id)).first()
                    page = ev.page_number if ev else 0
                    examples.append({
                        "id": q.id, "stem": q.stem, "answer": q.answer,
                        "explanation": q.explanation, "page": page,
                        "image_url": pi.page_image_url(q.source_document_id or "", page, 360),
                        "image_full_url": pi.page_image_url(q.source_document_id or "", page, 1600),
                    })

        evidence = rs.trace_evidence("concept", concept_id)["evidence"]
        for ev in evidence:
            ev["image_url"] = pi.page_image_url(
                ev.get("document_id", ""), ev.get("page_number", 0), 320)

        # 数学前置节点：把「依赖它的电路考点」考过的真题一并列出来，
        # 让「这个数学工具到底在哪道真题里用到」可以直接看到。
        related_exams = []
        if _root_concept_name(s, concept_id) == "数学前置":
            ids = [concept_id] + [d["id"] for d in dependents]
            hit = s.scalars(select(Relation).where(
                Relation.course_id == c["course_id"],
                Relation.relation_type == "tested_by",
                Relation.source_id.in_(ids))).all()
            seen = set()
            for r in hit:
                q = s.get(Question, r.target_id)
                if not q or q.id in seen or q.qtype != "exam":
                    continue
                seen.add(q.id)
                doc = s.get(Document, q.source_document_id)
                related_exams.append({
                    "id": q.id, "code": q.code, "stem": q.stem,
                    "paper": doc.title if doc else "",
                })
            related_exams.sort(key=lambda x: (x["paper"], x["code"]))
            related_exams = related_exams[:12]

        return {
            **c,
            "parent": ({"id": parent.id, "name": parent.name} if parent else None),
            "children": [{"id": x.id, "name": x.name, "difficulty": x.difficulty,
                          "child_count": 0} for x in children],
            "evidence": evidence,
            "examples": examples,
            "exams": exams,
            "related_exams": related_exams,
            "prerequisites": prereqs,
            "dependents": dependents,
        }


# ---------------- 图谱 ----------------

@app.get("/api/graph", tags=["graph"])
def graph(course_id: str = COURSE, include_questions: bool = False):
    g = gs.get_concept_graph(course_id, include_questions=include_questions)
    with get_session() as s:
        rows = s.scalars(select(Concept).where(Concept.course_id == course_id)).all()
        parent = {c.id: c.parent_id for c in rows}
        name = {c.id: c.name for c in rows}
        degree: dict[str, int] = {}
        for e in g["edges"]:
            degree[e["source"]] = degree.get(e["source"], 0) + 1
            degree[e["target"]] = degree.get(e["target"], 0) + 1
        for n in g["nodes"]:
            cur, seen = n["id"], set()
            while parent.get(cur) and cur not in seen:
                seen.add(cur)
                cur = parent[cur]
            n["module_id"] = cur
            n["module"] = name.get(cur, "")
            n["degree"] = degree.get(n["id"], 0)
            n["is_leaf"] = not any(p == n["id"] for p in parent.values())
        return g


# ---------------- 例题 ----------------

@app.get("/api/examples", tags=["examples"])
def examples(course_id: str = COURSE, limit: int = 100):
    with get_session() as s:
        qs = s.scalars(select(Question).where(
            Question.course_id == course_id, Question.qtype == "example")
            .order_by(Question.created_at).limit(limit)).all()
        rels = s.scalars(select(Relation).where(
            Relation.course_id == course_id, Relation.relation_type == "illustrates")).all()
        cmap = {}
        for r in rels:
            c = s.get(Concept, r.source_id)
            if c:
                cmap[r.target_id] = {"id": c.id, "name": c.name}
        out = []
        for q in qs:
            doc = s.get(Document, q.source_document_id) if q.source_document_id else None
            ev = s.scalars(select(Evidence).where(
                Evidence.subject_type == "question", Evidence.subject_id == q.id)).first()
            page = ev.page_number if ev else 0
            out.append({
                "id": q.id, "stem": q.stem, "answer": q.answer,
                "explanation": q.explanation,
                "concept": cmap.get(q.id),
                "document_id": q.source_document_id,
                "chapter": doc.title if doc else "",
                "page": page,
                "image_url": pi.page_image_url(q.source_document_id or "", page, 480),
                "image_full_url": pi.page_image_url(q.source_document_id or "", page, 1600),
            })
        return {"count": len(out), "examples": out}


# ---------------- 真题 ----------------

@app.get("/api/exams", tags=["exams"])
def exams(course_id: str = COURSE, year: str = ""):
    """按套卷分组的真题列表，含原题图、答案、知识点与相似题。

    套卷按 (来源文档, 年份) 分组：一份 PDF 可能装多套卷（如大学物理扫描件含 3 套）。
    题目不再限定 qtype == "exam"，只要挂在 exam 文档下就算真题；
    没有裁剪图时回退到该题所在原卷整页图。
    """
    with get_session() as s:
        docs = s.scalars(select(Document).where(
            Document.course_id == course_id, Document.doc_type == "exam")
            .order_by(Document.title.desc())).all()
        if year:
            docs = [d for d in docs if year in d.title]
        doc_ids = [d.id for d in docs]
        qs = s.scalars(select(Question).where(
            Question.source_document_id.in_(doc_ids))
            .order_by(Question.created_at)).all()

        # 每题的原卷页码，用于没有裁剪图时回退整页图
        evs = s.scalars(select(Evidence).where(
            Evidence.course_id == course_id,
            Evidence.subject_type == "question",
            Evidence.subject_id.in_([q.id for q in qs]))).all()
        page_of: dict[str, int] = {}
        for e in evs:
            page_of.setdefault(e.subject_id, e.page_number or 0)

        rels = s.scalars(select(Relation).where(
            Relation.course_id == course_id,
            Relation.relation_type.in_(["tested_by", "similar_to", "derived_from"]))).all()
        tested: dict[str, list[dict]] = {}
        similar: dict[str, list[tuple[str, float]]] = {}
        derived: dict[str, list[str]] = {}      # 真题 id -> 同题例题 id
        for r in rels:
            if r.relation_type == "tested_by" and r.target_type == "question":
                c = s.get(Concept, r.source_id)
                if c:
                    tested.setdefault(r.target_id, []).append({"id": c.id, "name": c.name})
            elif r.relation_type == "similar_to":
                similar.setdefault(r.source_id, []).append((r.target_id, r.score))
                similar.setdefault(r.target_id, []).append((r.source_id, r.score))
            elif (r.relation_type == "derived_from" and r.source_type == "question"
                  and r.target_type == "question"):
                derived.setdefault(r.target_id, []).append(r.source_id)

        # 同题例题：把讲解页图一并返回，让一道题同时展示原卷图与讲解图
        derived_qs: dict[str, Question] = {}
        derived_ids = {sid for v in derived.values() for sid in v}
        if derived_ids:
            derived_qs = {q.id: q for q in s.scalars(
                select(Question).where(Question.id.in_(derived_ids))).all()}
            devs = s.scalars(select(Evidence).where(
                Evidence.subject_type == "question",
                Evidence.subject_id.in_(derived_ids))).all()
            for e in devs:
                page_of.setdefault(e.subject_id, e.page_number or 0)

        qmap = {q.id: q for q in qs}
        years_per_doc: dict[str, set[str]] = {}
        for q in qs:
            years_per_doc.setdefault(q.source_document_id, set()).add(q.year or "")
        groups: dict[tuple[str, str], list[Question]] = {}
        for q in qs:
            groups.setdefault((q.source_document_id, q.year or ""), []).append(q)

        papers = []
        for (did, yr), gqs in groups.items():
            d = next((x for x in docs if x.id == did), None)
            if not d:
                continue
            # 同一文档装了多套卷时，用年份做标题；否则沿用文档标题（可区分同学分档）
            multi_year = len([y for y in years_per_doc.get(did, set()) if y]) > 1
            title = f"{yr} 学年期末考试" if (multi_year and yr) else d.title
            items = []
            for q in gqs:
                sim = []
                for sid, score in sorted(similar.get(q.id, []), key=lambda t: -t[1])[:4]:
                    o = qmap.get(sid)
                    if not o:
                        continue
                    od = next((x for x in docs if x.id == o.source_document_id), None)
                    sim.append({"id": o.id, "code": o.code, "stem": o.stem,
                                "paper": od.title if od else "", "score": round(score, 2)})
                if q.image_path:
                    img = f"/exam-images/{Path(q.image_path).parent.name}/{Path(q.image_path).name}"
                else:
                    pg = page_of.get(q.id, 0)
                    img = (f"/api/documents/{q.source_document_id}/page-image"
                           f"?page={pg}&width=900" if pg else "")
                extra = []
                for sid in derived.get(q.id, []):
                    eq = derived_qs.get(sid)
                    if not eq:
                        continue
                    epg = page_of.get(sid, 0)
                    eurl = (f"/api/documents/{eq.source_document_id}/page-image"
                            f"?page={epg}&width=900" if epg else "")
                    if eurl:
                        extra.append({"id": eq.id, "code": eq.code,
                                      "label": f"讲解 {eq.code}", "url": eurl})
                items.append({
                    "id": q.id, "code": q.code, "stem": q.stem,
                    "answer": q.answer, "explanation": q.explanation,
                    "qtype": q.qtype, "image_url": img,
                    "extra_images": extra,
                    "concepts": tested.get(q.id, []),
                    "similar": sim,
                })
            if items:
                papers.append({
                    "key": f"{did}::{yr}", "document_id": did,
                    "title": title, "year": yr or d.title[:9],
                    "count": len(items), "questions": items,
                })
        papers.sort(key=lambda p: p["year"], reverse=True)
        return {"papers": papers,
                "count": sum(p["count"] for p in papers),
                "concepts": len({c["name"] for v in tested.values() for c in v})}


@app.get("/api/exams/{question_id}", tags=["exams"])
def exam_detail(question_id: str):
    with get_session() as s:
        q = s.get(Question, question_id)
        d = s.get(Document, q.source_document_id) if q else None
        if not q or not d or d.doc_type != "exam":
            raise HTTPException(404, "真题不存在")
        ev = s.scalars(select(Evidence).where(
            Evidence.subject_type == "question", Evidence.subject_id == q.id)).first()
        pg = ev.page_number if ev else 0
        if q.image_path:
            img = f"/exam-images/{Path(q.image_path).parent.name}/{Path(q.image_path).name}"
        else:
            img = (f"/api/documents/{q.source_document_id}/page-image?page={pg}&width=1200"
                   if pg else "")
        return {
            "id": q.id, "code": q.code, "stem": q.stem, "answer": q.answer,
            "explanation": q.explanation, "year": q.year, "qtype": q.qtype,
            "image_url": img,
            "document_id": q.source_document_id,
        }


# ---------------- 静态页面 ----------------

@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/c/{course_id}", include_in_schema=False)
def course_index(course_id: str):
    """每个科目一个独立入口：/c/<course_id>。课程不存在直接 404，避免白页。"""
    with get_session() as s:
        if not s.get(Course, course_id):
            raise HTTPException(404, "课程不存在")
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
if EXAM_IMG.exists():
    app.mount("/exam-images", StaticFiles(directory=EXAM_IMG), name="exam-images")
