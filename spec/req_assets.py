"""A 类需求：数据资产完整性（库、文件、索引三者一致）。"""
from __future__ import annotations

import sqlite3

from .contract import requirement
from .fixtures import Ctx

CAT = "数据资产"


def _rows(ctx: Ctx, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    conn = sqlite3.connect(ctx.db_path)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


@requirement(
    "A1",
    "文档记录与落盘文件一致",
    category=CAT,
    priority="P0",
    statement="documents 表中的每条记录都必须在数据目录内有一份真实文件，且 file_size 与实际字节数一致。",
    acceptance="遍历全部文档：storage_path 可解析、文件存在、大小相等；无孤儿记录。",
    source="README「原始文件只读复制到 courses/<course>/raw/」",
)
def a1(ctx: Ctx) -> None:
    docs = ctx.doc.list_documents()
    assert docs, "documents 表为空：请先运行 scripts/seed_demo.py 或导入资料"
    for d in docs:
        path = ctx.root / d["storage_path"]
        assert path.is_file(), f"文档 {d['id']} 的 storage_path 不存在: {d['storage_path']}"
        actual = path.stat().st_size
        assert actual == d["file_size"], (
            f"文档 {d['id']} 记录大小 {d['file_size']} 与实际 {actual} 不一致"
        )


@requirement(
    "A2",
    "分块可追溯到页码",
    category=CAT,
    priority="P0",
    statement="每个 chunk 必须带有合法页码，且同一文档内 chunk_index 从 0 连续递增。",
    acceptance="page_number ∈ [1, page_count]；chunk_index 序列等于 range(n)。",
    source="README「页码记录」「证据溯源」",
)
def a2(ctx: Ctx) -> None:
    docs = ctx.doc.list_documents()
    assert docs, "没有文档可供检查"
    for d in docs:
        chunks = ctx.doc.get_document_structure(d["id"])["chunks"]
        assert chunks, f"文档 {d['id']} 解析后没有任何分块"
        indexes = [c["chunk_index"] for c in chunks]
        assert indexes == list(range(len(chunks))), (
            f"文档 {d['id']} 的 chunk_index 不连续: {indexes[:10]}"
        )
        bad = [c for c in chunks if not (1 <= c["page_number"] <= d["page_count"])]
        assert not bad, (
            f"文档 {d['id']} 存在越界页码: chunk {bad[0]['chunk_id']} "
            f"page={bad[0]['page_number']} page_count={d['page_count']}"
        )


@requirement(
    "A3",
    "关系两端不悬空",
    category=CAT,
    priority="P0",
    statement="relations 的 source/target 必须指向真实存在的知识点或题目，不能引用已删除对象。",
    acceptance="按 source_type/target_type 逐一解析，全部命中；未知类型直接判失败。",
    source="models.Relation + knowledge_service.get_relations",
)
def a3(ctx: Ctx) -> None:
    rels = ctx.graph.get_relations()["relations"]
    assert rels, "relations 表为空，无法验证"
    for r in rels:
        for side in ("source", "target"):
            kind = r[f"{side}_type"]
            oid = r[f"{side}_id"]
            if kind == "concept":
                found = ctx.graph.get_concept(oid)
            elif kind == "question":
                found = ctx.graph.get_question(oid)
            else:
                raise AssertionError(f"关系 {r['id']} 含未知端点类型: {kind}")
            assert found, f"关系 {r['id']} 的 {side} 悬空: {kind} {oid}"


@requirement(
    "A4",
    "证据可回指原文",
    category=CAT,
    priority="P0",
    statement="evidence 必须指向存在的文档；带 chunk_id 时，该 chunk 必须属于同一文档且页码一致。",
    acceptance="evidence.document_id 可查；chunk 归属与 page_number 对齐。",
    source="README「证据溯源」",
)
def a4(ctx: Ctx) -> None:
    rows = _rows(ctx, "SELECT * FROM evidence")
    assert rows, "evidence 表为空，无法验证溯源"
    for e in rows:
        doc = ctx.doc.get_document(e["document_id"])
        assert doc, f"证据 {e['id']} 指向不存在的文档 {e['document_id']}"
        if e["chunk_id"]:
            chunk = _rows(
                ctx,
                "SELECT document_id, page_number FROM chunks WHERE id=?",
                (e["chunk_id"],),
            )
            assert chunk, f"证据 {e['id']} 指向不存在的 chunk {e['chunk_id']}"
            assert chunk[0]["document_id"] == e["document_id"], (
                f"证据 {e['id']} 的 chunk 属于其他文档"
            )
            assert chunk[0]["page_number"] == e["page_number"], (
                f"证据 {e['id']} 页码 {e['page_number']} 与 chunk "
                f"{chunk[0]['page_number']} 不一致"
            )


@requirement(
    "A5",
    "审核门禁：正式数据必须完整",
    category=CAT,
    priority="P1",
    statement="approved 知识点必须有定义；approved 选择题必须有选项；例题需 illustrates 关联，其他题需 tested_by 关联。",
    acceptance="无「已批准但内容缺失」的知识点/题目；每道 approved 题目至少有一条正确类型的关系。",
    source="README「draft 草稿，审核后 approved」+ 例题/真题分型",
)
def a5(ctx: Ctx) -> None:
    concepts = ctx.graph.list_concepts(status="approved")["concepts"]
    assert concepts, "没有已批准知识点，无法验证"
    empty = [c for c in concepts if not c["definition"].strip()]
    assert not empty, f"已批准但无定义的知识点: {empty[0]['name']} ({empty[0]['id']})"

    questions = ctx.graph.list_questions(status="approved")["questions"]
    assert questions, "没有已批准题目，无法验证"
    for q in questions:
        if q["qtype"] == "choice":
            assert q["options"], f"已批准选择题缺少选项: {q['id']}"
        rtype = "illustrates" if q["qtype"] == "example" else "tested_by"
        rels = [
            r
            for r in ctx.graph.get_relations()["relations"]
            if r["target_type"] == "question"
            and r["target_id"] == q["id"]
            and r["relation_type"] == rtype
        ]
        assert rels, f"已批准题目缺少 {rtype} 关联: {q['id']}"


@requirement(
    "A6",
    "索引重建幂等",
    category=CAT,
    priority="P1",
    statement="对同一文档重复执行 index_document，索引行数必须稳定，且覆盖该文档全部分块。",
    acceptance="连续两次 index_document 返回相同 indexed 数；chunks_fts 中该文档行数等于 chunk 数。",
    source="rag_service.index_document「幂等：先删后插」",
)
def a6(ctx: Ctx) -> None:
    doc = ctx.doc.list_documents()[0]
    first = ctx.rag.index_document(doc["id"])
    second = ctx.rag.index_document(doc["id"])
    assert first["indexed"] == second["indexed"], (
        f"重复索引数量漂移: {first['indexed']} -> {second['indexed']}"
    )
    chunk_ids = [c["chunk_id"] for c in ctx.doc.get_document_structure(doc["id"])["chunks"]]
    placeholders = ",".join("?" for _ in chunk_ids)
    rows = _rows(
        ctx,
        f"SELECT COUNT(*) AS n FROM chunks_fts WHERE chunk_id IN ({placeholders})",
        tuple(chunk_ids),
    )
    assert rows[0]["n"] == len(chunk_ids), (
        f"索引覆盖不全: FTS {rows[0]['n']} / chunks {len(chunk_ids)}"
    )
