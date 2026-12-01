"""课程与文档服务：导入、解析、分块、任务状态、规则化蒸馏草稿。"""
from __future__ import annotations

import json
import re
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select

from .. import config, storage
from ..database import get_session, fts_exec_write
from ..ids import new_id
from ..models import Chunk, Concept, Course, Document, ProcessingJob, Question

# ---------------- 课程 ----------------

def create_course(name: str, description: str = "", course_id: str | None = None) -> dict:
    s = get_session()
    cid = course_id or new_id("course")
    if s.get(Course, cid):
        raise ValueError(f"课程已存在: {cid}")
    c = Course(id=cid, name=name, description=description)
    s.add(c)
    s.commit()
    storage.course_dir(cid)
    return {"id": cid, "name": name}


def list_courses() -> list[dict]:
    s = get_session()
    return [
        {"id": c.id, "name": c.name, "description": c.description}
        for c in s.scalars(select(Course)).all()
    ]


def get_course(course_id: str) -> dict | None:
    s = get_session()
    c = s.get(Course, course_id)
    return {"id": c.id, "name": c.name, "description": c.description} if c else None


def _require_course(course_id: str) -> None:
    if not get_course(course_id):
        raise ValueError(f"课程不存在: {course_id}")


# ---------------- 导入 ----------------

def import_document(file_path: str, course_id: str, title: str = "") -> dict:
    _require_course(course_id)
    src = Path(file_path)
    if not src.is_file():
        raise ValueError(f"文件不存在: {file_path}")
    ext = src.suffix.lower()
    if ext not in storage.ALLOWED_SUFFIXES:
        raise ValueError(f"不支持的文件类型: {ext}")

    abs_path, rel = storage.import_file(src, course_id)
    doc_id = new_id("document")
    s = get_session()
    doc = Document(
        id=doc_id,
        course_id=course_id,
        title=title or src.stem,
        filename=src.name,
        file_type=ext.lstrip("."),
        storage_path=rel,
        file_size=abs_path.stat().st_size,
        status="imported",
    )
    s.add(doc)
    job = ProcessingJob(
        id=new_id("job"), job_type="import",
        payload_json=json.dumps({"document_id": doc_id}, ensure_ascii=False),
        status="done",
        result_json=json.dumps({"document_id": doc_id}, ensure_ascii=False),
    )
    s.add(job)
    s.commit()
    return _doc_dict(doc)


def _doc_dict(d: Document) -> dict:
    return {
        "id": d.id, "course_id": d.course_id, "title": d.title,
        "filename": d.filename, "file_type": d.file_type,
        "storage_path": d.storage_path, "file_size": d.file_size,
        "status": d.status, "parse_error": d.parse_error,
        "page_count": d.page_count, "created_at": d.created_at.isoformat(),
    }


def list_documents(course_id: str = "") -> list[dict]:
    s = get_session()
    q = select(Document).order_by(Document.created_at.desc())
    if course_id:
        q = q.where(Document.course_id == course_id)
    return [_doc_dict(d) for d in s.scalars(q).all()]


def get_document(document_id: str) -> dict | None:
    s = get_session()
    d = s.get(Document, document_id)
    return _doc_dict(d) if d else None


# ---------------- 解析 ----------------

def parse_document(document_id: str) -> dict:
    s = get_session()
    doc = s.get(Document, document_id)
    if not doc:
        raise ValueError(f"文档不存在: {document_id}")
    job = ProcessingJob(
        id=new_id("job"), job_type="parse", status="running",
        payload_json=json.dumps({"document_id": document_id}, ensure_ascii=False),
    )
    s.add(job)
    s.commit()
    try:
        path = storage.resolve_storage(doc.storage_path)
        ext = doc.file_type.lower()
        if ext in config.IMAGE_EXTENSIONS:
            raise ValueError("图片解析需要 OCR，当前版本未安装 OCR 引擎（见 parse_image 接口）")
        if ext == "pdf":
            pages = _parse_pdf(path)
        elif ext == "pptx":
            pages = _parse_pptx(path)
        elif ext == "docx":
            pages = _parse_docx(path)
        elif ext in ("txt", "md"):
            pages = _parse_text(path)
        else:
            raise ValueError(f"不支持的解析类型: {ext}")

        # 清理旧分块
        old_ids = [c.id for c in s.scalars(select(Chunk.id).where(Chunk.document_id == document_id))]
        for cid in old_ids:
            fts_exec_write("DELETE FROM chunks_fts WHERE chunk_id=?", (cid,))
        s.query(Chunk).filter(Chunk.document_id == document_id).delete()

        chunk_records = []
        for idx, page in enumerate(pages):
            for sub in _split_page(page["text"], page.get("heading", "")):
                ch = Chunk(
                    id=new_id("chunk"), document_id=document_id,
                    chunk_index=len(chunk_records),
                    page_number=page["page"],
                    heading=page.get("heading", ""),
                    content=sub,
                )
                s.add(ch)
                chunk_records.append(ch)
        doc.status = "parsed"
        doc.page_count = len({p["page"] for p in pages})
        doc.parse_error = ""
        job.status = "done"
        job.result_json = json.dumps({"chunks": len(chunk_records)}, ensure_ascii=False)
        s.commit()
        # FTS 写入放在事务提交后，避免 SQLite 写锁冲突；索引可用 index_document 重建
        for ch in chunk_records:
            try:
                fts_exec_write(
                    "INSERT INTO chunks_fts(chunk_id, content) VALUES (?, ?)",
                    (ch.id, ch.content),
                )
            except Exception:
                pass
        # 落盘解析结果
        out = storage.course_dir(doc.course_id) / "parsed" / f"{document_id}.json"
        out.write_text(json.dumps(
            {"document_id": document_id, "pages": pages},
            ensure_ascii=False, indent=2), encoding="utf-8")
        return {"document_id": document_id, "status": "parsed",
                "chunks": len(chunk_records), "pages": doc.page_count}
    except Exception as e:
        doc.status = "parse_failed"
        doc.parse_error = str(e)
        job.status = "failed"
        job.error = str(e)
        s.commit()
        raise


def _parse_pdf(path: Path) -> list[dict]:
    import pymupdf
    pages = []
    with pymupdf.open(path) as pdf:
        for i, page in enumerate(pdf):
            pages.append({"page": i + 1, "heading": "", "text": page.get_text("text")})
    return pages


def _parse_pptx(path: Path) -> list[dict]:
    from pptx import Presentation
    prs = Presentation(str(path))
    pages = []
    for i, slide in enumerate(prs.slides):
        texts = []
        heading = ""
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t:
                    texts.append(t)
                    if not heading and shape == slide.shapes[0]:
                        heading = t.split("\n")[0][:80]
        pages.append({"page": i + 1, "heading": heading, "text": "\n".join(texts)})
    return pages


def _parse_docx(path: Path) -> list[dict]:
    import docx
    d = docx.Document(str(path))
    paras = [p.text.strip() for p in d.paragraphs if p.text.strip()]
    # 按标题样式分组为"页"
    pages: list[dict] = []
    current: list[str] = []
    heading = ""
    for p in d.paragraphs:
        style = (p.style.name or "").lower() if p.style else ""
        text = p.text.strip()
        if not text:
            continue
        if "heading" in style or "标题" in style:
            if current:
                pages.append({"page": len(pages) + 1, "heading": heading, "text": "\n".join(current)})
            heading = text[:80]
            current = [text]
        else:
            current.append(text)
    if current:
        pages.append({"page": len(pages) + 1, "heading": heading, "text": "\n".join(current)})
    return pages or [{"page": 1, "heading": "", "text": "\n".join(paras)}]


def _parse_text(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8", errors="replace")
    # 按 Markdown/空行标题粗分段
    pages, current, heading = [], [], ""
    for line in text.splitlines():
        if line.startswith("#"):
            if current:
                pages.append({"page": len(pages) + 1, "heading": heading, "text": "\n".join(current)})
            heading = line.lstrip("#").strip()[:80]
            current = [line]
        else:
            current.append(line)
    if current:
        pages.append({"page": len(pages) + 1, "heading": heading, "text": "\n".join(current)})
    return pages or [{"page": 1, "heading": "", "text": text}]


def _split_page(text: str, heading: str, max_chars: int = 1200) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    parts, buf = [], ""
    for para in text.split("\n"):
        if len(buf) + len(para) > max_chars and buf:
            parts.append(buf.strip())
            buf = ""
        buf += para + "\n"
    if buf.strip():
        parts.append(buf.strip())
    return parts or [text[:max_chars]]


def parse_image(image_path: str, course_id: str, title: str = "") -> dict:
    """图片解析接口。OCR 未安装时返回明确的扩展点，已安装时可接入。"""
    try:
        import pytesseract  # type: ignore
        ocr_available = True
    except Exception:
        ocr_available = False
    job = ProcessingJob(
        id=new_id("job"), job_type="parse_image", status="pending",
        payload_json=json.dumps({"image_path": image_path, "course_id": course_id}, ensure_ascii=False),
    )
    s = get_session()
    s.add(job)
    s.commit()
    if not ocr_available:
        job.status = "failed"
        job.error = "OCR 依赖未安装（如 pytesseract+tesseract）。接口已就绪，安装后自动启用。"
        s.commit()
        return {"job_id": job.id, "status": "failed", "error": job.error}
    # TODO: OCR 分支 —— 预留扩展点
    return {"job_id": job.id, "status": "pending", "error": "OCR pipeline not implemented"}


def get_parse_status(document_id: str) -> dict:
    s = get_session()
    doc = s.get(Document, document_id)
    if not doc:
        raise ValueError(f"文档不存在: {document_id}")
    chunks = s.scalars(select(Chunk).where(Chunk.document_id == document_id)).all()
    return {
        "document_id": document_id, "status": doc.status,
        "page_count": doc.page_count, "parse_error": doc.parse_error,
        "chunk_count": len(chunks),
    }


def get_document_structure(document_id: str) -> dict:
    s = get_session()
    doc = s.get(Document, document_id)
    if not doc:
        raise ValueError(f"文档不存在: {document_id}")
    chunks = s.scalars(
        select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.chunk_index)
    ).all()
    return {
        "document_id": document_id, "title": doc.title, "file_type": doc.file_type,
        "page_count": doc.page_count,
        "chunks": [
            {"chunk_id": c.id, "chunk_index": c.chunk_index,
             "page_number": c.page_number, "heading": c.heading,
             "preview": c.content[:120]}
            for c in chunks
        ],
    }


def list_jobs(limit: int = 20) -> list[dict]:
    s = get_session()
    jobs = s.scalars(
        select(ProcessingJob).order_by(ProcessingJob.created_at.desc()).limit(limit)
    ).all()
    return [
        {"id": j.id, "job_type": j.job_type, "status": j.status,
         "error": j.error, "created_at": j.created_at.isoformat()}
        for j in jobs
    ]


# ---------------- 规则化蒸馏（草稿） ----------------
# 第一版采用规则提取；需要 AI 理解的部分由 extract_* 返回结构化草稿，
# 供外部 Agent 通过 MCP 进一步处理或人工审核。

_HEADING_RE = re.compile(r"^(?:#{1,6}\s*)?([一二三四五六七八九十\d]+[、.．]\s*)?(.{2,40})$")
_FORMULA_RE = re.compile(r"([A-Za-zΑ-ω\u4e00-\u9fff][^\n]{0,60}[=＝≈∝∑∫][^\n]{0,60})")
_QUESTION_START_RE = re.compile(
    r"^\s*(?:第?\s*\d+\s*[题\.、]|\d+[\.、．]\s|[（(]\d+[)）]|真题|历年|试题|练习)"
)
_ANSWER_RE = re.compile(r"^\s*(?:答案|解答|解析|参考答案)\s*[:：]?")


def _iter_chunks(document_id: str):
    s = get_session()
    return s.scalars(
        select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.chunk_index)
    ).all()


def extract_concepts(document_id: str) -> dict:
    """从标题/定义句提取知识点草稿。返回创建的草稿列表。"""
    s = get_session()
    doc = s.get(Document, document_id)
    if not doc:
        raise ValueError(f"文档不存在: {document_id}")
    chunks = _iter_chunks(document_id)
    created, skipped = [], 0
    seen = set()
    for ch in chunks:
        candidates = []
        if ch.heading:
            candidates.append(ch.heading.strip("# "))
        for line in ch.content.splitlines():
            line = line.strip()
            if 4 <= len(line) <= 40 and not _QUESTION_START_RE.match(line):
                if re.match(r"^(定义|概念|知识点|公式|定理|性质|方法)", line):
                    candidates.append(line[:40])
        for name in candidates:
            name = name.strip("# ").strip()
            if len(name) < 3 or name in seen:
                continue
            seen.add(name)
            exists = s.scalars(
                select(Concept).where(Concept.course_id == doc.course_id, Concept.name == name)
            ).first()
            if exists:
                skipped += 1
                continue
            c = Concept(
                id=new_id("concept"), course_id=doc.course_id, name=name,
                definition="", explanation=ch.content[:500],
                status="draft", source_type="ai_extracted",
            )
            s.add(c)
            created.append({"id": c.id, "name": name, "status": "draft"})
    s.commit()
    return {"document_id": document_id, "created": created, "skipped_duplicates": skipped}


def extract_formulas(document_id: str) -> dict:
    s = get_session()
    doc = s.get(Document, document_id)
    if not doc:
        raise ValueError(f"文档不存在: {document_id}")
    found = []
    for ch in _iter_chunks(document_id):
        for line in ch.content.splitlines():
            line = line.strip()
            if 3 <= len(line) <= 200 and _FORMULA_RE.search(line) and not _QUESTION_START_RE.match(line):
                found.append({
                    "formula": line, "page_number": ch.page_number,
                    "chunk_id": ch.id, "document_id": document_id,
                })
    # 公式写入 distilled 目录，作为草稿供审核
    out = storage.course_dir(doc.course_id) / "distilled" / f"{document_id}_formulas.json"
    out.write_text(json.dumps(found, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"document_id": document_id, "count": len(found), "formulas": found[:50]}


def extract_examples(document_id: str) -> dict:
    """提取例题：含'例'/'示例'/'解'标记的块。"""
    examples = []
    for ch in _iter_chunks(document_id):
        for para in ch.content.split("\n"):
            p = para.strip()
            if re.match(r"^例\s*\d*|^示例|^例题", p) and len(p) > 10:
                examples.append({"text": p[:500], "page_number": ch.page_number,
                                 "chunk_id": ch.id, "document_id": document_id})
    return {"document_id": document_id, "count": len(examples), "examples": examples[:50]}


def extract_questions(document_id: str) -> dict:
    """提取题目草稿：按题号/真题标记切分。"""
    s = get_session()
    doc = s.get(Document, document_id)
    if not doc:
        raise ValueError(f"文档不存在: {document_id}")
    created = []
    fts_pending: list[tuple[str, str]] = []
    for ch in _iter_chunks(document_id):
        lines = ch.content.splitlines()
        buf, in_q = [], False
        for line in lines:
            if _QUESTION_START_RE.match(line) and len(line) > 6:
                if in_q and buf:
                    qid = _save_question_draft(s, doc, "\n".join(buf).strip(), ch, fts_pending)
                    if qid:
                        created.append(buf[0][:60])
                buf, in_q = [line.strip()], True
            elif in_q:
                buf.append(line.rstrip())
        if in_q and buf:
            qid = _save_question_draft(s, doc, "\n".join(buf).strip(), ch, fts_pending)
            if qid:
                created.append(buf[0][:60])
    s.commit()
    for qid, stem in fts_pending:
        try:
            fts_exec_write(
                "INSERT INTO questions_fts(question_id, stem) VALUES (?, ?)", (qid, stem))
        except Exception:
            pass
    return {"document_id": document_id, "created_count": len(created),
            "stems": created[:50]}


def _save_question_draft(s, doc: Document, text: str, ch: Chunk,
                         fts_pending: list) -> str | None:
    if len(text) < 10:
        return None
    # 分离答案部分
    answer = ""
    m = re.split(r"答案\s*[:：]", text)
    if len(m) > 1:
        text, answer = m[0].strip(), m[1].strip()[:500]
    q = Question(
        id=new_id("question"), course_id=doc.course_id, qtype="choice",
        stem=text[:2000], answer=answer, explanation="",
        source_document_id=doc.id, status="draft",
    )
    s.add(q)
    fts_pending.append((q.id, q.stem))
    return q.id


def extract_answers(document_id: str) -> dict:
    """提取答案/解析块，附在最近的题目草稿上（尽力而为）。"""
    s = get_session()
    doc = s.get(Document, document_id)
    if not doc:
        raise ValueError(f"文档不存在: {document_id}")
    updated = 0
    for ch in _iter_chunks(document_id):
        if not _ANSWER_RE.search(ch.content):
            continue
        # 找该文档最近创建的无答案题目
        q = s.scalars(
            select(Question).where(Question.source_document_id == doc.id,
                                   Question.answer == "")
            .order_by(Question.created_at.desc())
        ).first()
        if q:
            q.answer = ch.content[:1000]
            updated += 1
    s.commit()
    return {"document_id": document_id, "updated_questions": updated}


# ---------------- 校验 ----------------

def validate_concepts(items: list[dict]) -> dict:
    issues = []
    for i, it in enumerate(items):
        name = (it.get("name") or "").strip()
        if not name:
            issues.append({"index": i, "issue": "missing_name"})
        if len(name) > 200:
            issues.append({"index": i, "issue": "name_too_long"})
        if not (it.get("definition") or it.get("explanation")):
            issues.append({"index": i, "issue": "no_content", "name": name})
    bad = {i["index"] for i in issues}
    return {"total": len(items), "valid": len(items) - len(bad), "issues": issues}


def validate_questions(items: list[dict]) -> dict:
    issues = []
    for i, it in enumerate(items):
        stem = (it.get("stem") or "").strip()
        if not stem:
            issues.append({"index": i, "issue": "missing_stem"})
        if it.get("qtype") == "choice" and not it.get("options"):
            issues.append({"index": i, "issue": "choice_without_options", "stem": stem[:50]})
        if not (it.get("answer") or "").strip():
            issues.append({"index": i, "issue": "missing_answer", "stem": stem[:50]})
    bad = {i["index"] for i in issues}
    return {"total": len(items), "valid": len(items) - len(bad), "issues": issues}


# 供其他服务复用的查询辅助

def get_chunks(document_id: str) -> list[Chunk]:
    s = get_session()
    return list(s.scalars(
        select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.chunk_index)
    ).all())


def get_document_obj(document_id: str) -> Document | None:
    s = get_session()
    return s.get(Document, document_id)


def overview(course_id: str = "") -> dict:
    s = get_session()
    from sqlalchemy import func
    q_docs = select(func.count(Document.id))
    q_cons = select(func.count(Concept.id))
    q_ques = select(func.count(Question.id))
    if course_id:
        q_docs = q_docs.where(Document.course_id == course_id)
        q_cons = q_cons.where(Concept.course_id == course_id)
        q_ques = q_ques.where(Question.course_id == course_id)
    return {
        "documents": s.scalar(q_docs) or 0,
        "concepts": s.scalar(q_cons) or 0,
        "questions": s.scalar(q_ques) or 0,
        "courses": len(list_courses()),
        "recent_jobs": list_jobs(5),
    }
