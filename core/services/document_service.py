"""课程与文档服务：导入、解析、分块、结构读取。

职责边界（审计口径）：
- 负责：课程、doc_type 分类、文件导入、格式解析、分页/全文读取；
- 不负责：知识点/题目/例题抽取——那是 Agent 的职责，产出物由 Agent 写入 draft。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from sqlalchemy import func, select

from .. import config, storage
from ..database import get_session, fts_exec_write
from ..ids import new_id
from ..models import Chunk, Concept, Course, Document, Question

DOC_TYPES = {"courseware", "exam", "answer", "other"}


# ---------------- 课程 ----------------

def create_course(name: str, description: str = "", course_id: str | None = None) -> dict:
    with get_session() as s:
        cid = course_id or new_id("course")
        if s.get(Course, cid):
            raise ValueError(f"课程已存在: {cid}")
        c = Course(id=cid, name=name, description=description)
        s.add(c)
        s.commit()
        storage.course_dir(cid)
        return {"id": cid, "name": name}


def list_courses() -> list[dict]:
    with get_session() as s:
        return [
            {"id": c.id, "name": c.name, "description": c.description}
            for c in s.scalars(select(Course)).all()
        ]


def get_course(course_id: str) -> dict | None:
    with get_session() as s:
        c = s.get(Course, course_id)
        return {"id": c.id, "name": c.name, "description": c.description} if c else None


def _require_course(course_id: str) -> None:
    if not get_course(course_id):
        raise ValueError(f"课程不存在: {course_id}")


# ---------------- 导入 ----------------

def import_document(file_path: str, course_id: str, title: str = "",
                    doc_type: str = "other") -> dict:
    """导入文件。doc_type ∈ courseware/exam/answer/other。

    - courseware: 课件（产出知识点/例题）
    - exam:      真题卷
    - answer:    参考答案/解析
    - other:     其他资料
    """
    _require_course(course_id)
    if doc_type not in DOC_TYPES:
        raise ValueError(f"doc_type 必须是 {sorted(DOC_TYPES)} 之一，收到: {doc_type}")
    src = Path(file_path)
    if not src.is_file():
        raise ValueError(f"文件不存在: {file_path}")
    ext = src.suffix.lower()
    if ext not in storage.ALLOWED_SUFFIXES:
        raise ValueError(f"不支持的文件类型: {ext}")
    if ext == ".ppt":
        raise ValueError("旧版 .ppt (OLE) 不支持，请先用 LibreOffice/PowerPoint 另存为 .pptx")

    abs_path, rel = storage.import_file(src, course_id)
    doc_id = new_id("document")
    with get_session() as s:
        doc = Document(
            id=doc_id, course_id=course_id, doc_type=doc_type,
            title=title or src.stem, filename=src.name,
            file_type=ext.lstrip("."), storage_path=rel,
            file_size=abs_path.stat().st_size, status="imported",
        )
        s.add(doc)
        s.commit()
        return _doc_dict(doc)


def _doc_dict(d: Document) -> dict:
    return {
        "id": d.id, "course_id": d.course_id, "doc_type": d.doc_type,
        "title": d.title, "filename": d.filename, "file_type": d.file_type,
        "storage_path": d.storage_path, "file_size": d.file_size,
        "status": d.status, "parse_error": d.parse_error,
        "page_count": d.page_count, "created_at": d.created_at.isoformat(),
    }


def list_documents(course_id: str = "", doc_type: str = "") -> list[dict]:
    with get_session() as s:
        q = select(Document).order_by(Document.created_at.desc())
        if course_id:
            q = q.where(Document.course_id == course_id)
        if doc_type:
            if doc_type not in DOC_TYPES:
                raise ValueError(f"doc_type 必须是 {sorted(DOC_TYPES)} 之一")
            q = q.where(Document.doc_type == doc_type)
        return [_doc_dict(d) for d in s.scalars(q).all()]


def get_document(document_id: str) -> dict | None:
    with get_session() as s:
        d = s.get(Document, document_id)
        return _doc_dict(d) if d else None


# ---------------- 解析 ----------------

def parse_document(document_id: str) -> dict:
    """解析文档为带页码的分块。幂等：可重复调用，旧分块先删后建。"""
    with get_session() as s:
        doc = s.get(Document, document_id)
        if not doc:
            raise ValueError(f"文档不存在: {document_id}")
        try:
            path = storage.resolve_storage(doc.storage_path)
            ext = doc.file_type.lower().lstrip(".")
            if f".{ext}" in config.IMAGE_EXTENSIONS:
                raise ValueError("图片解析需要 OCR，当前版本未安装 OCR 引擎")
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

            # 删除旧分块（幂等重解析）
            old_ids = s.scalars(select(Chunk.id).where(Chunk.document_id == document_id)).all()
            if old_ids:
                for cid in old_ids:
                    fts_exec_write("DELETE FROM chunks_fts WHERE chunk_id=?", (cid,))
                s.query(Chunk).filter(Chunk.document_id == document_id).delete()

            chunk_records = []
            for page in pages:
                for sub in _split_page(page["text"]):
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
            s.commit()
            # FTS 写入在事务提交后；失败向上抛，不静默吞掉
            for ch in chunk_records:
                fts_exec_write(
                    "INSERT INTO chunks_fts(chunk_id, content) VALUES (?, ?)",
                    (ch.id, ch.content))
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
            s.commit()
            raise


def _parse_pdf(path: Path) -> list[dict]:
    import pymupdf
    pages = []
    ocr_pages: list[int] = []
    with pymupdf.open(path) as pdf:
        for i, page in enumerate(pdf):
            text = page.get_text("text").strip()
            pages.append({"page": i + 1, "heading": "", "text": text})
            if len(text) < 20:
                ocr_pages.append(i)
        if ocr_pages:
            _ocr_pdf_pages(pdf, pages, ocr_pages)
    return pages


_OCR_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ocr_image.ps1"


def _ocr_pdf_pages(pdf, pages: list[dict], indices: list[int]) -> None:
    """扫描版 PDF 无文本层时，逐页渲染成图片走 Windows OCR（WinRT）。

    依赖 scripts/ocr_image.ps1（Windows.Media.Ocr，需系统装有对应语言包）。
    OCR 失败只影响该页文本，不中断解析。
    """
    if not _OCR_SCRIPT.exists():
        return
    import subprocess
    import tempfile
    import pymupdf
    for i in indices:
        try:
            pix = pdf[i].get_pixmap(matrix=pymupdf.Matrix(3, 3))
            fd, tmp_name = tempfile.mkstemp(suffix=".png")
            import os
            os.close(fd)
            tmp_path = Path(tmp_name)
            pix.save(str(tmp_path))
            try:
                proc = subprocess.run(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", str(_OCR_SCRIPT), "-ImagePath", str(tmp_path)],
                    capture_output=True, timeout=180)
                text = proc.stdout.decode("utf-8", errors="replace").strip()
                if proc.returncode == 0 and text:
                    # OCR 常在汉字间插空格，去掉 CJK 相邻空格否则 FTS/LIKE 均无法命中
                    text = re.sub(r" +(?=[一-鿿])|(?<=[一-鿿]) +", "", text)
                    pages[i]["text"] = text
            finally:
                tmp_path.unlink(missing_ok=True)
        except Exception:
            continue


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
                    if not heading:
                        heading = t.split("\n")[0][:80]
        pages.append({"page": i + 1, "heading": heading, "text": "\n".join(texts)})
    return pages


def _parse_docx(path: Path) -> list[dict]:
    import docx
    d = docx.Document(str(path))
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
                pages.append({"page": len(pages) + 1, "heading": heading,
                              "text": "\n".join(current)})
            heading = text[:80]
            current = [text]
        else:
            current.append(text)
    if current:
        pages.append({"page": len(pages) + 1, "heading": heading,
                      "text": "\n".join(current)})
    return pages or [{"page": 1, "heading": "", "text": ""}]


def _parse_text(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8", errors="replace")
    pages, current, heading = [], [], ""
    for line in text.splitlines():
        if line.startswith("#"):
            if current:
                pages.append({"page": len(pages) + 1, "heading": heading,
                              "text": "\n".join(current)})
            heading = line.lstrip("#").strip()[:80]
            current = [line]
        else:
            current.append(line)
    if current:
        pages.append({"page": len(pages) + 1, "heading": heading,
                      "text": "\n".join(current)})
    return pages or [{"page": 1, "heading": "", "text": text}]


def _split_page(text: str, max_chars: int = 1200) -> list[str]:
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


def get_parse_status(document_id: str) -> dict:
    with get_session() as s:
        doc = s.get(Document, document_id)
        if not doc:
            raise ValueError(f"文档不存在: {document_id}")
        n = s.scalar(select(func.count(Chunk.id)).where(Chunk.document_id == document_id)) or 0
        return {
            "document_id": document_id, "status": doc.status,
            "page_count": doc.page_count, "parse_error": doc.parse_error,
            "chunk_count": n,
        }


def get_document_structure(document_id: str, full_text: bool = False) -> dict:
    """文档结构。full_text=True 时返回全部分块全文（Agent 顺序读全文的入口）。"""
    with get_session() as s:
        doc = s.get(Document, document_id)
        if not doc:
            raise ValueError(f"文档不存在: {document_id}")
        chunks = s.scalars(
            select(Chunk).where(Chunk.document_id == document_id)
            .order_by(Chunk.chunk_index)).all()
        items = []
        for c in chunks:
            items.append({
                "chunk_id": c.id, "chunk_index": c.chunk_index,
                "page_number": c.page_number, "heading": c.heading,
                "content": c.content if full_text else c.content[:120],
            })
        return {
            "document_id": document_id, "title": doc.title,
            "doc_type": doc.doc_type, "file_type": doc.file_type,
            "page_count": doc.page_count, "full_text": full_text,
            "chunks": items,
        }


def overview(course_id: str = "") -> dict:
    """首页统计。"""
    with get_session() as s:
        q_docs = select(func.count(Document.id))
        q_cons = select(func.count(Concept.id))
        q_ques = select(func.count(Question.id))
        if course_id:
            q_cons = q_cons.where(Concept.course_id == course_id)
            q_ques = q_ques.where(Question.course_id == course_id)
            q_docs = q_docs.where(Document.course_id == course_id)
        return {
            "documents": s.scalar(q_docs) or 0,
            "concepts": s.scalar(q_cons) or 0,
            "questions": s.scalar(q_ques) or 0,
            "courses": len(list_courses()),
        }
