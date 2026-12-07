"""把课件页面渲染成图片，供 UI 显示"原始页面"。

- PDF：PyMuPDF 按目标宽度渲染，带磁盘缓存。
- PPTX：用本机 PowerPoint 导出全部幻灯片（一次会话导完），再按需缩放。
- 其他格式：不支持页面图，调用方回退到文字。

缓存目录：database/page_images/<document_id>/
"""
from __future__ import annotations

import threading
from pathlib import Path

import pymupdf
from PIL import Image

from core.config import DATA_HOME, PROJECT_ROOT
from core.database import get_session
from core.models import Document

ROOT = PROJECT_ROOT
CACHE = DATA_HOME / "database" / "page_images"
CACHE.mkdir(parents=True, exist_ok=True)

# 同一文档的渲染串行化，避免并发写坏缓存
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
_ppt_lock = threading.Lock()


class PageImageError(Exception):
    """页面图不可用（格式不支持、页码越界、渲染失败）。"""


def _lock_for(document_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(document_id, threading.Lock())


def _document(document_id: str) -> Document:
    with get_session() as s:
        doc = s.get(Document, document_id)
        if not doc:
            raise PageImageError("文档不存在")
        s.expunge(doc)
        return doc


def _source_path(doc: Document) -> Path:
    p = Path(doc.storage_path)
    if not p.is_absolute():
        p = ROOT / p
    if not p.exists():
        raise PageImageError(f"源文件不存在：{doc.storage_path}")
    return p


def _cache_path(document_id: str, page: int, width: int) -> Path:
    d = CACHE / document_id
    d.mkdir(parents=True, exist_ok=True)
    return d / f"p{page:04d}_w{width}.png"


def _render_pdf(path: Path, page: int, width: int, target: Path) -> None:
    with pymupdf.open(path) as pdf:
        if not 1 <= page <= pdf.page_count:
            raise PageImageError(f"页码超出范围：{page}/{pdf.page_count}")
        p = pdf[page - 1]
        zoom = max(0.4, min(width / p.rect.width, 4.0))
        pix = p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        tmp = target.with_suffix(".tmp.png")
        pix.save(tmp)
        tmp.replace(target)


def export_pptx_slides(document_id: str, width: int = 1600, on_progress=None) -> Path:
    """预生成整份 PPTX 的页面图（离线脚本调用，不在 Web 请求里跑）。"""
    doc = _document(document_id)
    path = _source_path(doc)
    out_dir = CACHE / doc.id / "slides"
    marker = out_dir / ".done"
    if marker.exists():
        return out_dir
    with _ppt_lock:
        if marker.exists():
            return out_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            import pythoncom
            import win32com.client as win32
        except ImportError as exc:  # 非 Windows 环境
            raise PageImageError("当前环境无法渲染 PPTX 页面（缺少 pywin32）") from exc

        pythoncom.CoInitialize()
        app = None
        try:
            app = win32.DispatchEx("PowerPoint.Application")
            pres = app.Presentations.Open(str(path), ReadOnly=True, WithWindow=False)
            try:
                for i in range(1, pres.Slides.Count + 1):
                    target = out_dir / f"p{i:04d}.png"
                    if not target.exists():
                        pres.Slides(i).Export(str(target), "PNG", width, round(width * 0.75))
                    if on_progress:
                        on_progress(i, pres.Slides.Count)
            finally:
                pres.Close()
            marker.write_text("ok", encoding="utf-8")
        except Exception as exc:
            raise PageImageError(f"PPTX 页面渲染失败：{exc}") from exc
        finally:
            if app is not None:
                try:
                    app.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()
    return out_dir


def _render_pptx(doc: Document, page: int, width: int, target: Path) -> None:
    slides = CACHE / doc.id / "slides"
    if not (slides / ".done").exists():
        raise PageImageError(
            "该 PPTX 还没有页面图，请先运行 python scripts/render_pptx.py")
    src = slides / f"p{page:04d}.png"
    if not src.exists():
        raise PageImageError(f"页码超出范围：{page}")
    with Image.open(src) as im:
        if width < im.width:
            ratio = width / im.width
            im = im.resize((width, round(im.height * ratio)), Image.LANCZOS)
        tmp = target.with_suffix(".tmp.png")
        im.save(tmp, format="PNG", optimize=True)
        tmp.replace(target)


def get_page_image(document_id: str, page: int, width: int = 1200) -> Path:
    """返回页面 PNG 的本地路径；必要时渲染并缓存。"""
    width = max(320, min(int(width), 2000))
    doc = _document(document_id)
    target = _cache_path(document_id, page, width)
    if target.exists():
        return target

    path = _source_path(doc)
    suffix = path.suffix.lower()
    with _lock_for(document_id):
        if target.exists():
            return target
        if suffix == ".pdf":
            _render_pdf(path, page, width, target)
        elif suffix in (".pptx", ".ppt"):
            _render_pptx(doc, page, width, target)
        else:
            raise PageImageError(f"该格式不支持页面预览：{suffix}")
    return target


def page_image_url(document_id: str, page: int, width: int = 1200) -> str:
    """给 API 响应用的相对地址；没有页码时返回空串。"""
    if not document_id or not page:
        return ""
    return f"/api/documents/{document_id}/page-image?page={page}&width={width}"
