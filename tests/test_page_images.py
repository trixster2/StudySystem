"""页面图渲染：PDF 逐页出图、缓存复用、越界报错。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _make_pdf(path: Path) -> None:
    import pymupdf
    doc = pymupdf.open()
    for i in (1, 2):
        page = doc.new_page(width=720, height=540)
        page.insert_text((72, 72), f"Page {i}", fontsize=18)
    doc.save(path)
    doc.close()


def _add_document(course_id: str, path: Path, doc_id: str, page_count: int = 2) -> None:
    from core.database import get_session
    from core.models import Document
    with get_session() as s:
        s.add(Document(
            id=doc_id, course_id=course_id, doc_type="courseware",
            title="页面图测试", filename=path.name, file_type=path.suffix.lstrip("."),
            storage_path=str(path), file_size=path.stat().st_size, page_count=page_count,
        ))
        s.commit()


def test_pdf_page_image_and_cache(services, tmp_path):
    from server import page_images as pi
    from PIL import Image

    course = services["doc"].create_course("页面图课程")
    pdf = tmp_path / "sample.pdf"
    _make_pdf(pdf)
    _add_document(course["id"], pdf, "doc_test_image")

    out = pi.get_page_image("doc_test_image", 1, 480)
    assert out.exists()
    with Image.open(out) as im:
        assert im.width == 480 and im.height == 360

    # 第二次直接命中缓存
    again = pi.get_page_image("doc_test_image", 1, 480)
    assert again == out
    assert again.stat().st_mtime == out.stat().st_mtime


def test_page_out_of_range(services, tmp_path):
    from server import page_images as pi

    course = services["doc"].create_course("页面图越界")
    pdf = tmp_path / "small.pdf"
    _make_pdf(pdf)
    _add_document(course["id"], pdf, "doc_test_range")

    with pytest.raises(pi.PageImageError):
        pi.get_page_image("doc_test_range", 9, 480)


def test_unsupported_format(services, tmp_path):
    from server import page_images as pi

    course = services["doc"].create_course("页面图格式")
    txt = tmp_path / "note.txt"
    txt.write_text("没有页面概念", encoding="utf-8")
    _add_document(course["id"], txt, "doc_test_txt")

    with pytest.raises(pi.PageImageError):
        pi.get_page_image("doc_test_txt", 1, 480)
