"""隔离沙箱与测试资料构造。

每条需求都在独立的临时数据目录中验证：
- 复制 database/ 与 courses/，不改动工作区真实数据；
- 进入沙箱时执行一次 init_db()，模拟一次服务启动；
- 退出时释放引擎并删除临时目录。
"""
from __future__ import annotations

import hashlib
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


@dataclass
class Ctx:
    """沙箱上下文：路径 + 四个服务模块（延迟导入，确保 config 已重定向）。"""

    root: Path

    @property
    def db_path(self) -> Path:
        return self.root / "database" / "studysystem.db"

    @property
    def doc(self):
        from core.services import document_service

        return document_service

    @property
    def graph(self):
        from core.services import graph_service

        return graph_service

    @property
    def rag(self):
        from core.services import rag_service

        return rag_service


class Sandbox:
    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="ss_spec_"))

    def __enter__(self) -> Ctx:
        db_src = PROJECT_ROOT / "database" / "studysystem.db"
        (self.root / "database").mkdir(parents=True, exist_ok=True)
        if db_src.exists():
            shutil.copy2(db_src, self.root / "database" / "studysystem.db")
        courses_src = PROJECT_ROOT / "courses"
        if courses_src.exists():
            shutil.copytree(courses_src, self.root / "courses")
        self._bind()
        from core.database import init_db

        init_db()  # 与真实服务启动一致：补迁移、建 FTS 表
        return Ctx(self.root)

    def _bind(self) -> None:
        from core import config, database

        config.DATA_HOME = self.root
        config.DB_PATH = self.root / "database" / "studysystem.db"
        config.INDEX_DIR = self.root / "indexes"
        config.LOG_DIR = self.root / "logs"
        config.CONFIG_DIR = self.root / "config"
        config.COURSES_DIR = self.root / "courses"
        if database._engine is not None:
            database._engine.dispose()
        database._engine = None
        database._SessionLocal = None
        config.ensure_dirs()

    def __exit__(self, *exc) -> None:
        from core import database

        if database._engine is not None:
            database._engine.dispose()
        database._engine = None
        database._SessionLocal = None
        shutil.rmtree(self.root, ignore_errors=True)


# ---------------- 资料构造 ----------------

def new_course(ctx: Ctx, name: str = "规格测试课程") -> str:
    return ctx.doc.create_course(name)["id"]


def import_text(ctx: Ctx, course_id: str, text: str, filename: str = "notes.txt",
                doc_type: str = "courseware"):
    inbox = ctx.root / "inbox"
    inbox.mkdir(exist_ok=True)
    path = inbox / filename
    path.write_text(text, encoding="utf-8")
    doc = ctx.doc.import_document(str(path), course_id, doc_type=doc_type)
    return doc, path


def make_pdf(path: Path, pages: list[str]) -> Path:
    import pymupdf

    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=11, fontname="china-s")
    doc.save(path)
    doc.close()
    return path


def make_pptx(path: Path, titles: list[str]) -> Path:
    from pptx import Presentation

    prs = Presentation()
    for title in titles:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
    prs.save(path)
    return path


def make_docx(path: Path, sections: list[tuple[str, str]]) -> Path:
    import docx

    d = docx.Document()
    for heading, body in sections:
        d.add_heading(heading, level=1)
        d.add_paragraph(body)
    d.save(path)
    return path


SAMPLE_TEXT = """# 第一章 电路基本概念

定义：电压是两点之间的电位差，单位伏特。

# 第二章 欧姆定律

定理：V = I × R。

1. 已知 V=10V，R=5Ω，求电流 I。
答案：I=2A。
"""
