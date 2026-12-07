"""对当前库做一次实时体检：只读，不修改任何数据。"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select  # noqa: E402

from core.database import fts_query, get_session  # noqa: E402
from core.models import (Chunk, Concept, Document, Evidence,  # noqa: E402
                         Question, Relation)

COURSE = "crs_9910d61fe6314bd5"
rows: list[tuple[bool, str, str]] = []


def check(ok: bool, name: str, detail: str) -> None:
    rows.append((ok, name, detail))


def main() -> None:
    with get_session() as s:
        docs = s.scalars(select(Document)).all()
        chunks = s.scalars(select(Chunk)).all()
        qs = s.scalars(select(Question)).all()
        cs = s.scalars(select(Concept)).all()
        rels = s.scalars(select(Relation)).all()
        evs = s.scalars(select(Evidence)).all()

    doc_ids = {d.id for d in docs}
    chunk_by_id = {c.id: c for c in chunks}
    q_by_id = {q.id: q for q in qs}
    c_by_id = {c.id: c for c in cs}

    # 1 FTS 与实体一致
    for table, n in (("chunks_fts", len(chunks)), ("questions_fts", len(qs))):
        conn, r = fts_query(f"SELECT COUNT(*) FROM {table}", ())
        f = r[0][0]
        conn.close()
        check(f == n, f"FTS 行数 {table}", f"实体 {n} / 索引 {f}")

    # 2 关系无悬空
    dangling = []
    for r in rels:
        for t, i in ((r.source_type, r.source_id), (r.target_type, r.target_id)):
            pool = {"concept": c_by_id, "question": q_by_id}.get(t, {})
            if i not in pool:
                dangling.append(f"{r.relation_type}:{t}:{i}")
    check(not dangling, "关系无悬空", f"悬空 {len(dangling)} 条 {dangling[:3]}")

    # 3 证据无悬空 + chunk 归属正确
    bad_ev = []
    for e in evs:
        if e.document_id not in doc_ids:
            bad_ev.append(f"{e.id} 文档不存在")
        elif e.chunk_id:
            ch = chunk_by_id.get(e.chunk_id)
            if not ch or ch.document_id != e.document_id:
                bad_ev.append(f"{e.id} chunk 不属于该文档")
    check(not bad_ev, "证据归属", f"异常 {len(bad_ev)} 条 {bad_ev[:3]}")

    # 4 页码不越界
    pc = {d.id: d.page_count for d in docs}
    over = [f"{c.id} p{c.page_number}>{pc.get(c.document_id)}"
            for c in chunks if c.page_number > pc.get(c.document_id, 0)]
    check(not over, "分块页码不越界", f"越界 {len(over)} 条 {over[:3]}")

    # 5 前置关系无环
    adj: dict[str, set[str]] = {}
    for r in rels:
        if r.relation_type.startswith("prerequisite") and r.source_type == "concept":
            adj.setdefault(r.source_id, set()).add(r.target_id)
    state: dict[str, int] = {}
    cyc = []

    def dfs(u: str) -> None:
        state[u] = 1
        for v in adj.get(u, ()):
            if state.get(v) == 1:
                cyc.append(f"{u}->{v}")
            elif state.get(v, 0) == 0:
                dfs(v)
        state[u] = 2

    for n in list(adj):
        if state.get(n, 0) == 0:
            dfs(n)
    check(not cyc, "前置关系无环", f"成环 {len(cyc)} 处 {cyc[:3]}")

    # 6 真题完整性
    exams = [q for q in qs if q.qtype == "exam"]
    no_tested = [q.code for q in exams
                 if not any(r.relation_type == "tested_by" and r.target_id == q.id
                            for r in rels)]
    no_img = [q.code for q in exams
              if not q.image_path or not (ROOT / q.image_path).exists()]
    empty_ans = [q.code for q in exams if not (q.answer or "").strip()]
    check(not no_tested, "真题都挂了知识点", f"未挂 {len(no_tested)} 题 {no_tested}")
    check(not no_img, "真题都有裁剪图", f"缺失 {len(no_img)} 题 {no_img}")
    check(not empty_ans, "真题都有答案", f"空答案 {len(empty_ans)} 题 {empty_ans}")

    # 7 similar_to 质量
    pairs = Counter()
    self_loop = []
    for r in rels:
        if r.relation_type == "similar_to":
            if r.source_id == r.target_id:
                self_loop.append(r.source_id)
            pairs[tuple(sorted((r.source_id, r.target_id)))] += 1
    dup = [p for p, n in pairs.items() if n > 1]
    check(not self_loop, "相似题无自环", f"自环 {len(self_loop)} 条")
    check(not dup, "相似题无重复对", f"重复 {len(dup)} 对 {dup[:2]}")
    check(len(pairs) > 0, "相似题已建立", f"{len(pairs)} 对")

    # 8 重复题（题干+答案都相同才算重复；不同卷同题干但图/答案不同属正常）
    by_stem: dict[str, list[str]] = {}
    for q in qs:
        key = " ".join((q.stem or "").split())[:60] + "||" + " ".join((q.answer or "").split())[:40]
        if key.strip("|"):
            by_stem.setdefault(key, []).append(q.id)
    dups = [v for v in by_stem.values() if len(v) > 1]
    check(not dups, "无重复题目", f"重复 {len(dups)} 组 {[len(v) for v in dups]}")

    # 9 知识点覆盖（只看本课程叶子：模块/章节本来就没有原文证据）
    tested = {r.source_id for r in rels if r.relation_type == "tested_by"}
    ev_c = {e.subject_id for e in evs if e.subject_type == "concept"}
    has_child = {c.parent_id for c in cs if c.parent_id}
    leaf = [c for c in cs if c.course_id == COURSE and c.status == "approved"
            and c.id not in has_child]
    bare = [c.name for c in leaf if c.id not in ev_c and c.id not in tested]
    check(not bare, "叶子知识点有证据或真题", f"两者皆无 {len(bare)}/{len(leaf)} 个 {bare[:5]}")

    # 10 文档落盘一致
    from core.storage import resolve_storage
    missing = [d.filename for d in docs if not resolve_storage(d.storage_path).exists()]
    check(not missing, "文档落盘一致", f"缺失 {len(missing)} 份 {missing[:3]}")

    # 输出
    w = max(len(n) for _, n, _ in rows)
    bad = 0
    for ok, name, detail in rows:
        flag = "PASS" if ok else "FAIL"
        if not ok:
            bad += 1
        print(f"[{flag}] {name.ljust(w)}  {detail}")
    print(f"\n合计 {len(rows)} 项，失败 {bad} 项")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
