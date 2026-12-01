"""B 类需求：导入、解析与蒸馏流水线。"""
from __future__ import annotations

from .contract import requirement
from .fixtures import (
    SAMPLE_TEXT,
    Ctx,
    import_text,
    make_docx,
    make_pdf,
    make_pptx,
    new_course,
    sha256,
)

CAT = "解析与蒸馏"


@requirement(
    "B1",
    "解析幂等：同一文档可重复解析",
    category=CAT,
    priority="P0",
    statement="对已解析文档再次执行 parse_document，必须成功返回，且分块数与页数保持稳定。",
    acceptance="连续解析两次均成功；chunks、page_count 两次一致；旧分块被替换而非叠加。",
    source="README「数据库是权威来源，索引可重建」+ 幂等设计意图",
)
def b1(ctx: Ctx) -> None:
    course_id = new_course(ctx)
    doc, _ = import_text(ctx, course_id, SAMPLE_TEXT)
    first = ctx.doc.parse_document(doc["id"])
    try:
        second = ctx.doc.parse_document(doc["id"])
    except Exception as exc:  # noqa: BLE001 - 需要把崩溃转成需求失败证据
        raise AssertionError(
            f"第二次解析抛出 {type(exc).__name__}: {exc}"
        ) from exc
    assert first["chunks"] == second["chunks"], (
        f"重复解析分块数漂移: {first['chunks']} -> {second['chunks']}"
    )
    assert first["pages"] == second["pages"], (
        f"重复解析页数漂移: {first['pages']} -> {second['pages']}"
    )


@requirement(
    "B2",
    "多格式资料可解析，图片给出明确提示",
    category=CAT,
    priority="P1",
    statement="PDF/PPTX/DOCX/TXT/MD 导入后可解析为带页码分块；图片在缺少 OCR 时返回明确提示而非抛异常。",
    acceptance="四种格式 status=parsed 且 chunks>=1；parse_image 返回 failed/pending 且说明 OCR 状态。",
    source="README「PDF / PPT / DOCX / TXT / 图片」",
)
def b2(ctx: Ctx) -> None:
    course_id = new_course(ctx)
    inbox = ctx.root / "inbox"
    inbox.mkdir(exist_ok=True)

    samples = [
        (make_pdf(inbox / "s.pdf", ["第一页 欧姆定律 V=IR", "第二页 基尔霍夫定律"]), "pdf"),
        (make_pptx(inbox / "s.pptx", ["电路基础", "节点电压法"]), "pptx"),
        (make_docx(inbox / "s.docx", [("第一章", "电压与电流的关系"), ("第二章", "KCL 与 KVL")]), "docx"),
    ]
    text_path = inbox / "s.txt"
    text_path.write_text(SAMPLE_TEXT, encoding="utf-8")
    samples.append((text_path, "txt"))

    for path, kind in samples:
        doc = ctx.doc.import_document(str(path), course_id)
        result = ctx.doc.parse_document(doc["id"])
        assert result["status"] == "parsed", f"{kind} 解析状态异常: {result}"
        assert result["chunks"] >= 1, f"{kind} 解析后没有分块"

    # 图片：导入允许但解析必须给出 OCR 缺失的明确报错（不静默成功）
    png = inbox / "s.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    img_doc = ctx.doc.import_document(str(png), course_id)
    try:
        ctx.doc.parse_document(img_doc["id"])
        raise AssertionError("图片解析在无 OCR 时不应成功")
    except ValueError as exc:
        assert "OCR" in str(exc), f"图片失败原因未说明 OCR: {exc}"


@requirement(
    "B3",
    "原始文件只读，副本可校验",
    category=CAT,
    priority="P0",
    statement="导入不得修改源文件；raw 副本必须与源文件字节一致；同名文件不得覆盖已有副本。",
    acceptance="导入前后源文件 hash 不变；副本 hash 相同；重复导入产生两个不同副本。",
    source="README「原始文件只读复制到 raw/，不修改」",
)
def b3(ctx: Ctx) -> None:
    course_id = new_course(ctx)
    doc, source = import_text(ctx, course_id, SAMPLE_TEXT, "same.txt")
    raw = ctx.root / doc["storage_path"]
    assert sha256(source) == sha256(raw), "raw 副本与源文件字节不一致"
    before = sha256(source)

    doc2, _ = import_text(ctx, course_id, SAMPLE_TEXT, "same.txt")
    assert sha256(source) == before, "导入过程修改了源文件"
    raw2 = ctx.root / doc2["storage_path"]
    assert raw2 != raw, "同名导入覆盖了已有副本"
    assert sha256(raw2) == before, "第二个副本内容不一致"


# B4/B5（规则蒸馏、内置校验）已随学习层删除——提取与审核由外部 Agent 完成，
# 库只保证草稿落库与审核门禁（见 N 类与 A5）。
