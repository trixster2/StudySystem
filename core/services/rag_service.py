"""RAG 服务：SQLite FTS5 全文检索 + 关键词混合检索 + 来源溯源。

第一版不使用向量数据库：
- search_keyword: FTS5 MATCH
- search_hybrid: FTS5 bm25 + LIKE 关键词评分融合
- 相似题: token Jaccard 相似度（算法评分，非正确率）
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from typing import Any

from sqlalchemy import select

from .. import config
from ..database import get_session, fts_exec_write, fts_query
from ..ids import new_id
from ..models import Chunk, Document, Evidence, Question
from . import document_service


def _extract_runs(query: str) -> list[str]:
    return [t for t in re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", query) if t]


def _escape_fts(query: str) -> str:
    """trigram FTS5 MATCH 表达式：只保留长度>=3的词元（trigram 要求），OR 连接。"""
    runs = [t for t in _extract_runs(query) if len(t) >= 3]
    if not runs:
        return ""
    return " OR ".join(f'"{t}"' for t in runs[:32])


def index_document(document_id: str) -> dict:
    """把文档全部 chunks 写入 FTS5 索引（幂等：先删后插）。"""
    chunks = document_service.get_chunks(document_id)
    for ch in chunks:
        fts_exec_write("DELETE FROM chunks_fts WHERE chunk_id=?", (ch.id,))
        fts_exec_write(
            "INSERT INTO chunks_fts(chunk_id, content) VALUES (?, ?)",
            (ch.id, ch.content))
    return {"document_id": document_id, "indexed": len(chunks)}


def _chunk_dict(ch: Chunk, doc: Document | None, score: float | None = None) -> dict:
    d = {
        "chunk_id": ch.id,
        "document_id": ch.document_id,
        "filename": doc.filename if doc else "",
        "title": doc.title if doc else "",
        "page_number": ch.page_number,
        "heading": ch.heading,
        "content": ch.content,
    }
    if score is not None:
        d["score"] = round(score, 4)
    return d


def _load_chunk(chunk_id: str) -> tuple[Chunk | None, Document | None]:
    s = get_session()
    ch = s.get(Chunk, chunk_id)
    doc = s.get(Document, ch.document_id) if ch else None
    return ch, doc


def search_keyword(query: str, course_id: str = "", top_k: int = 10,
                   document_id: str = "") -> dict:
    """FTS5 全文检索。返回带来源（文件名/页码/片段）的结果。"""
    match = _escape_fts(query)
    if not match:
        # 查询过短无法被 trigram 索引，退化为 LIKE 检索
        return {"query": query, "mode": "fts5_fallback_like",
                "count": 0, "results": _like_search(query, course_id, top_k)}
    sql = """
        SELECT f.chunk_id, bm25(chunks_fts) AS rank
        FROM chunks_fts f
        WHERE chunks_fts MATCH ?
        ORDER BY rank
        LIMIT 200
    """
    conn, rows = fts_query(sql, (match,))
    try:
        s = get_session()
        results = []
        for chunk_id, rank in rows:
            ch = s.get(Chunk, chunk_id)
            if not ch:
                continue
            doc = s.get(Document, ch.document_id)
            if document_id and ch.document_id != document_id:
                continue
            if course_id and doc and doc.course_id != course_id:
                continue
            results.append(_chunk_dict(ch, doc, score=-rank))
            if len(results) >= top_k:
                break
        return {"query": query, "mode": "fts5", "count": len(results), "results": results}
    finally:
        conn.close()


def _like_search(query: str, course_id: str, top_k: int) -> list[dict]:
    """LIKE 兜底/混合召回。"""
    s = get_session()
    q = select(Chunk).join(Document, Chunk.document_id == Document.id)
    if course_id:
        q = q.where(Document.course_id == course_id)
    terms = [t for t in re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", query) if len(t) >= 2]
    if not terms:
        return []
    scored = []
    for ch in s.scalars(q.limit(2000)).all():
        doc = s.get(Document, ch.document_id)
        text = ch.content.lower()
        score = sum(text.count(t.lower()) for t in terms[:8])
        if score > 0:
            scored.append((_chunk_dict(ch, doc, score), score))
    scored.sort(key=lambda x: -x[1])
    return [d for d, _ in scored[:top_k]]


def search_hybrid(query: str, course_id: str = "", top_k: int = 10,
                  document_id: str = "") -> dict:
    """混合检索 = FTS5 结果 ∪ LIKE 结果，按归一化分数融合。"""
    fts = search_keyword(query, course_id=course_id, top_k=top_k * 3,
                         document_id=document_id)
    like = _like_search(query, course_id, top_k * 3)
    merged: dict[str, dict] = {}
    if fts["results"]:
        maxf = max(r.get("score", 0) for r in fts["results"]) or 1
        for r in fts["results"]:
            merged[r["chunk_id"]] = {**r, "hybrid_score": round(r.get("score", 0) / maxf, 4)}
    if like:
        maxl = max(r.get("score", 0) for r in like) or 1
        for r in like:
            cid = r["chunk_id"]
            if cid in merged:
                merged[cid]["hybrid_score"] = round(
                    merged[cid]["hybrid_score"] + 0.5 * r["score"] / maxl, 4)
            else:
                merged[cid] = {**r, "hybrid_score": round(0.5 * r["score"] / maxl, 4)}
    results = sorted(merged.values(), key=lambda x: -x["hybrid_score"])[:top_k]
    return {"query": query, "mode": "hybrid", "count": len(results), "results": results}


def retrieve_chunks(document_id: str, top_k: int = 20) -> dict:
    chunks = document_service.get_chunks(document_id)
    s = get_session()
    doc = s.get(Document, document_id)
    return {
        "document_id": document_id,
        "filename": doc.filename if doc else "",
        "count": len(chunks),
        "chunks": [_chunk_dict(c, doc) for c in chunks[:top_k]],
    }


def get_adjacent_chunks(document_id: str, chunk_index: int,
                        window: int = 1) -> dict:
    chunks = document_service.get_chunks(document_id)
    s = get_session()
    doc = s.get(Document, document_id)
    lo = max(0, chunk_index - window)
    hi = min(len(chunks), chunk_index + window + 1)
    return {
        "document_id": document_id,
        "chunks": [_chunk_dict(c, doc) for c in chunks[lo:hi]],
    }


def retrieve_document_context(document_id: str, query: str = "",
                              window: int = 1, top_k: int = 5) -> dict:
    """取文档内与 query 最相关的 chunks 及其前后文。"""
    chunks = document_service.get_chunks(document_id)
    if not query:
        picked = chunks[:top_k]
    else:
        terms = re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", query.lower())
        scored = []
        for c in chunks:
            text = c.content.lower()
            score = sum(text.count(t) for t in terms if len(t) >= 2)
            if score:
                scored.append((score, c))
        scored.sort(key=lambda x: -x[0])
        picked = []
        seen = set()
        for _, c in scored[:top_k]:
            for cc in chunks[max(0, c.chunk_index - window):
                             min(len(chunks), c.chunk_index + window + 1)]:
                if cc.id not in seen:
                    seen.add(cc.id)
                    picked.append(cc)
    s = get_session()
    doc = s.get(Document, document_id)
    return {
        "document_id": document_id,
        "filename": doc.filename if doc else "",
        "count": len(picked),
        "chunks": [_chunk_dict(c, doc) for c in picked],
    }


def trace_evidence(subject_type: str, subject_id: str) -> dict:
    """来源溯源：返回该知识点/题目关联的所有原始证据。"""
    s = get_session()
    evs = s.scalars(
        select(Evidence).where(
            Evidence.subject_type == subject_type,
            Evidence.subject_id == subject_id,
        )
    ).all()
    results = []
    for e in evs:
        doc = s.get(Document, e.document_id)
        results.append({
            "evidence_id": e.id,
            "document_id": e.document_id,
            "filename": doc.filename if doc else "",
            "title": doc.title if doc else "",
            "page_number": e.page_number,
            "chunk_id": e.chunk_id,
            "snippet": e.snippet,
        })
    return {"subject_type": subject_type, "subject_id": subject_id,
            "count": len(results), "evidence": results}


def add_evidence(course_id: str, subject_type: str, subject_id: str,
                 document_id: str, page_number: int, snippet: str,
                 chunk_id: str = "") -> dict:
    s = get_session()
    e = Evidence(
        id=new_id("evidence"),
        course_id=course_id, subject_type=subject_type, subject_id=subject_id,
        document_id=document_id, chunk_id=chunk_id,
        page_number=page_number, snippet=snippet[:2000],
    )
    s.add(e)
    s.commit()
    return {"id": e.id}


# ---------------- 相似题 ----------------

def _tokens(text: str) -> set[str]:
    return set(t for t in re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", text.lower()) if len(t) >= 2)


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def search_similar_questions(question_id: str = "", stem: str = "",
                             course_id: str = "", top_k: int = 10) -> dict:
    """基于题干 token Jaccard 相似度。注意：这是算法相似度评分，不代表正确率。"""
    s = get_session()
    if question_id:
        q = s.get(Question, question_id)
        if not q:
            raise ValueError(f"题目不存在: {question_id}")
        stem = q.stem
        course_id = course_id or q.course_id
    if not stem:
        raise ValueError("必须提供 question_id 或 stem")
    query = select(Question).where(Question.stem != "")
    if course_id:
        query = query.where(Question.course_id == course_id)
    qt = _tokens(stem)
    scored = []
    for other in s.scalars(query).all():
        if question_id and other.id == question_id:
            continue
        sim = _jaccard(qt, _tokens(other.stem))
        if sim > 0:
            scored.append((sim, other))
    scored.sort(key=lambda x: -x[0])
    results = [{
        "question_id": o.id, "stem": o.stem[:300], "qtype": o.qtype,
        "year": o.year, "status": o.status,
        "similarity_score": round(sim, 4),
        "note": "文本相似度（Jaccard），为算法评分而非正确率",
    } for sim, o in scored[:top_k]]
    return {"query_stem": stem[:200], "count": len(results), "results": results}
