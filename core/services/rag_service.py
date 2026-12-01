"""RAG 服务：FTS5(trigram) 索引、检索、顺序读全文、证据溯源。

- search_chunks: 单路检索（FTS5 或 LIKE 兜底），不做多路分数融合；
  score 语义由 mode 说明，排序解释交给 Agent。
- 不做生成、不做融合权重——判断归 Agent。
"""
from __future__ import annotations

import re

from sqlalchemy import func, select

from ..database import get_session, fts_exec_write, fts_query
from ..ids import new_id
from ..models import Chunk, Document, Evidence


def index_document(document_id: str) -> dict:
    """把文档全部分块写入 FTS5 索引（幂等：先删该文档旧行再插入）。"""
    with get_session() as s:
        chunks = list(s.scalars(
            select(Chunk).where(Chunk.document_id == document_id)
            .order_by(Chunk.chunk_index)).all())
        for ch in chunks:
            fts_exec_write("DELETE FROM chunks_fts WHERE chunk_id=?", (ch.id,))
        for ch in chunks:
            fts_exec_write(
                "INSERT INTO chunks_fts(chunk_id, content) VALUES (?, ?)",
                (ch.id, ch.content))
        return {"document_id": document_id, "indexed": len(chunks)}


def rebuild_fts() -> dict:
    """显式重建全部 FTS 索引（分词器变更等场景用）。启动流程不会自动调用。"""
    with get_session() as s:
        doc_ids = [d.id for d in s.scalars(select(Document.id)).all()]
        total = 0
        for did in doc_ids:
            total += index_document(did)["indexed"]
        return {"documents": len(doc_ids), "chunks_indexed": total}


def _extract_runs(query: str) -> list[str]:
    return [t for t in re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", query) if t]


def _escape_fts(query: str) -> str:
    """trigram FTS5 MATCH：只保留长度>=3的词元，OR 连接。"""
    runs = [t for t in _extract_runs(query) if len(t) >= 3]
    return " OR ".join(f'"{t}"' for t in runs[:32]) if runs else ""


def _chunk_dict(ch: Chunk, doc: Document | None, score: float | None = None) -> dict:
    d = {
        "chunk_id": ch.id,
        "document_id": ch.document_id,
        "filename": doc.filename if doc else "",
        "doc_type": doc.doc_type if doc else "",
        "title": doc.title if doc else "",
        "page_number": ch.page_number,
        "heading": ch.heading,
        "content": ch.content,
    }
    if score is not None:
        d["score"] = round(score, 4)
    return d


def _load_docs(chunk_ids: list[str]) -> dict[str, Document]:
    with get_session() as s:
        docs = {}
        for cid in chunk_ids:
            ch = s.get(Chunk, cid)
            if ch and ch.document_id not in docs:
                docs[ch.document_id] = s.get(Document, ch.document_id)
        return docs


def _filter_chunk(s, ch: Chunk, course_id: str, doc_type: str,
                  document_id: str) -> bool:
    doc = s.get(Document, ch.document_id)
    if document_id and ch.document_id != document_id:
        return False
    if not doc:
        return False
    if course_id and doc.course_id != course_id:
        return False
    if doc_type and doc.doc_type != doc_type:
        return False
    return True


def search_chunks(query: str, course_id: str = "", doc_type: str = "",
                  document_id: str = "", top_k: int = 10) -> dict:
    """检索分块。

    - 查询含 >=3 字符词元 → FTS5 trigram（score = -bm25，越大越相关）；
    - 否则 → LIKE 命中计数（score = 命中次数）。
    - course_id / doc_type / document_id 过滤全部生效。
    """
    top_k = max(1, min(top_k, 100))
    match = _escape_fts(query)
    with get_session() as s:
        if match:
            sql = """
                SELECT f.chunk_id, bm25(chunks_fts) AS rank
                FROM chunks_fts f
                WHERE chunks_fts MATCH ?
                ORDER BY rank
                LIMIT 500
            """
            conn, rows = fts_query(sql, (match,))
            try:
                results = []
                for chunk_id, rank in rows:
                    ch = s.get(Chunk, chunk_id)
                    if not ch or not _filter_chunk(s, ch, course_id, doc_type, document_id):
                        continue
                    doc = s.get(Document, ch.document_id)
                    results.append(_chunk_dict(ch, doc, score=-rank))
                    if len(results) >= top_k:
                        break
                return {"query": query, "mode": "fts5_trigram",
                        "count": len(results), "results": results}
            finally:
                conn.close()
        # LIKE 兜底（短查询）
        results = _like_search(s, query, course_id, doc_type, document_id, top_k)
        return {"query": query, "mode": "like_fallback",
                "count": len(results), "results": results}


def _like_search(s, query: str, course_id: str, doc_type: str,
                 document_id: str, top_k: int) -> list[dict]:
    q = select(Chunk).join(Document, Chunk.document_id == Document.id)
    if course_id:
        q = q.where(Document.course_id == course_id)
    if doc_type:
        q = q.where(Document.doc_type == doc_type)
    if document_id:
        q = q.where(Chunk.document_id == document_id)
    terms = [t for t in _extract_runs(query) if len(t) >= 2]
    if not terms:
        return []
    scored = []
    for ch in s.scalars(q.limit(5000)).all():
        doc = s.get(Document, ch.document_id)
        text = ch.content.lower()
        score = sum(text.count(t.lower()) for t in terms[:8])
        if score > 0:
            scored.append((_chunk_dict(ch, doc, score), score))
    scored.sort(key=lambda x: -x[1])
    return [d for d, _ in scored[:top_k]]


def get_chunks(document_id: str, offset: int = 0, limit: int = 50) -> dict:
    """按 chunk_index 升序分页读取全文——Agent 蒸馏的主读接口。"""
    with get_session() as s:
        doc = s.get(Document, document_id)
        if not doc:
            raise ValueError(f"文档不存在: {document_id}")
        total = s.scalar(
            select(func.count(Chunk.id))
            .where(Chunk.document_id == document_id)) or 0
        rows = s.scalars(
            select(Chunk).where(Chunk.document_id == document_id)
            .order_by(Chunk.chunk_index)
            .offset(offset).limit(limit)).all()
        return {
            "document_id": document_id, "total": total,
            "offset": offset, "count": len(rows),
            "chunks": [{
                "chunk_id": c.id,
                "document_id": c.document_id,
                "chunk_index": c.chunk_index,
                "page_number": c.page_number,
                "heading": c.heading,
                "content": c.content,
            } for c in rows],
        }


def trace_evidence(subject_type: str, subject_id: str) -> dict:
    """来源溯源：返回知识点/题目/例题关联的原始证据。"""
    with get_session() as s:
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
                "doc_type": doc.doc_type if doc else "",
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
    """写入证据。不变式：subject 与 document 必须存在；chunk_id 须属于该 document。"""
    with get_session() as s:
        doc = s.get(Document, document_id)
        if not doc:
            raise ValueError(f"文档不存在: {document_id}")
        if doc.course_id != course_id:
            raise ValueError("证据 course_id 与文档课程不一致")
        if chunk_id:
            ch = s.get(Chunk, chunk_id)
            if not ch or ch.document_id != document_id:
                raise ValueError("chunk_id 不属于该文档")
        e = Evidence(
            id=new_id("evidence"), course_id=course_id,
            subject_type=subject_type, subject_id=subject_id,
            document_id=document_id, chunk_id=chunk_id,
            page_number=page_number, snippet=snippet[:2000],
        )
        s.add(e)
        s.commit()
        return {"id": e.id}
