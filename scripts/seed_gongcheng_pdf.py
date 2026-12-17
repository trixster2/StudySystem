"""把用户提供的《工程数学》历年卷 PDF 同步进源库。

用法:
    python3 scripts/seed_gongcheng_pdf.py <PDF路径>

PDF 共 15 页扫描件: 2025-2026(3学分) p1-3、2024-2025(3学分) p4-6、
2023-2024(3.5学分) p7-9 及该卷参考答案 p10-15。
题目转录/求解在 scripts/data/gongcheng_<学年>.json, 本脚本幂等导入:
课程改名为工程数学(原板书导入时叫复变函数)、文档+逐页 chunk、
题目+概念+tested_by+evidence(绑 document_id+page_number)+整页图 image_path。
JSON 不存在时只导入文档层, 补齐后重跑即可。
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.ids import new_id  # noqa: E402

DB = ROOT / "database" / "studysystem.db"
DOC_TITLE = "工程数学历年卷（2023-2024 / 2024-2025 / 2025-2026）"
DOC_FILENAME = "工程数学历年卷_20261202.pdf"
PAGE_HEADINGS = {
    1: "2025-2026学年第一学期期末考试卷（3学分）一、填空1-10 二",
    2: "2025-2026 三、洛朗级数 四、映射 五、积分",
    3: "2025-2026 六、变换 七、微分方程初值 八、证明",
    4: "2024-2025学年第一学期期末考试卷（3学分）一、填空1-10 二",
    5: "2024-2025 三、洛朗级数 四、映射 五、积分",
    6: "2024-2025 六、变换 七、微分方程初值 八、证明",
    7: "2023-2024学年第一学期期末考试卷（3.5学分）一、填空1-10 二、向量场",
    8: "2023-2024 三、计算题1-5",
    9: "2023-2024 四、洛朗级数 五、微分方程 六、分式线性映射 七、证明",
    10: "2023-2024参考答案 一、1-7",
    11: "2023-2024参考答案 一、8-10 二",
    12: "2023-2024参考答案 三、1-4",
    13: "2023-2024参考答案 三、4-5 四",
    14: "2023-2024参考答案 四（续）五 六",
    15: "2023-2024参考答案 六（续）七",
}
YEARS = ["2025-2026", "2024-2025", "2023-2024"]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    src = Path(sys.argv[1])
    if not src.exists():
        raise SystemExit(f"PDF 不存在: {src}")

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    ts = now()
    added = {"renamed": 0, "documents": 0, "chunks": 0, "concepts": 0,
             "questions": 0, "evidence": 0, "relations": 0}

    row = cur.execute(
        "SELECT id,name FROM courses WHERE name IN ('工程数学','复变函数')").fetchone()
    if not row:
        raise SystemExit("课程不存在, 先跑 seed_fubian_2025_board.py")
    course_id = row["id"]
    if row["name"] != "工程数学":
        cur.execute(
            "UPDATE courses SET name='工程数学', description=? WHERE id=?",
            ("复变函数与积分变换。2026-12-17 导入: 2025 板书真题一、1-4 + "
             "历年卷 PDF(2023-2024/2024-2025/2025-2026)。", course_id))
        added["renamed"] = 1

    raw_dir = ROOT / "courses" / course_id / "raw"
    parsed_dir = ROOT / "courses" / course_id / "parsed"
    raw_dir.mkdir(parents=True, exist_ok=True)
    parsed_dir.mkdir(parents=True, exist_ok=True)
    dest = raw_dir / DOC_FILENAME
    if not dest.exists() or dest.stat().st_size != src.stat().st_size:
        shutil.copyfile(src, dest)

    row = cur.execute("SELECT id FROM documents WHERE course_id=? AND title=?",
                      (course_id, DOC_TITLE)).fetchone()
    if row:
        doc_id = row["id"]
    else:
        doc_id = new_id("document")
        cur.execute(
            """INSERT INTO documents(id,course_id,title,filename,file_type,storage_path,
               file_size,status,parse_error,page_count,meta_json,created_at,doc_type)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (doc_id, course_id, DOC_TITLE, DOC_FILENAME, "pdf",
             f"courses/{course_id}/raw/{DOC_FILENAME}", dest.stat().st_size,
             "parsed", "", 15,
             json.dumps({"source": "用户提供扫描件", "captured": "2026-12-02",
                         "transcription": "逐页人工转录, 见 scripts/data/gongcheng_*.json"},
                        ensure_ascii=False),
             ts, "exam"))
        added["documents"] = 1

    chunk_by_page = {}
    for page, heading in PAGE_HEADINGS.items():
        row = cur.execute(
            "SELECT id FROM chunks WHERE document_id=? AND page_number=?",
            (doc_id, page)).fetchone()
        if row:
            chunk_by_page[page] = row["id"]
            continue
        cid = new_id("chunk")
        content = f"《工程数学》历年卷第{page}页: {heading}。原页图见 evidence 绑定的 document_id+page_number。"
        cur.execute(
            """INSERT INTO chunks(id,document_id,chunk_index,page_number,heading,content,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (cid, doc_id, page - 1, page, heading, content, ts))
        cur.execute("INSERT INTO chunks_fts(chunk_id,content) VALUES(?,?)", (cid, content))
        chunk_by_page[page] = cid
        added["chunks"] += 1
    (parsed_dir / f"{doc_id}.json").write_text(json.dumps(
        {"document_id": doc_id, "pages": [
            {"page": p, "heading": h, "text": h} for p, h in PAGE_HEADINGS.items()]},
        ensure_ascii=False, indent=2), encoding="utf-8")

    # 整页图, 作题目 image_path(与 evidence 页码一致)
    img_dir = ROOT / "database" / "exam_images" / "gongcheng"
    img_dir.mkdir(parents=True, exist_ok=True)
    if not (img_dir / "p15.jpg").exists():
        subprocess.run(["pdftoppm", "-jpeg", "-r", "150", str(dest),
                        str(img_dir / "p")], check=True)
        for f in img_dir.glob("p-*.jpg"):
            f.rename(img_dir / f"p{int(f.stem.split('-')[1])}.jpg")

    for year in YEARS:
        data_file = ROOT / "scripts" / "data" / f"gongcheng_{year}.json"
        if not data_file.exists():
            print(f"skip {year}: {data_file.name} 不存在")
            continue
        items = json.loads(data_file.read_text(encoding="utf-8"))
        for q in items:
            # 概念
            row = cur.execute("SELECT id FROM concepts WHERE course_id=? AND name=?",
                              (course_id, q["concept"])).fetchone()
            if row:
                concept_id = row["id"]
            else:
                concept_id = new_id("concept")
                cur.execute(
                    """INSERT INTO concepts(id,course_id,name,aliases_json,definition,explanation,
                       difficulty,status,source_type,created_at,updated_at,parent_id)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)""",
                    (concept_id, course_id, q["concept"], "[]",
                     q.get("concept_definition", f"工程数学考点: {q['concept']}。"),
                     "", 3, "approved", "manual", ts, ts))
                added["concepts"] += 1
            # 题目
            row = cur.execute(
                "SELECT id FROM questions WHERE course_id=? AND year=? AND code=?",
                (course_id, year, q["code"])).fetchone()
            if row:
                qid = row["id"]
            else:
                qid = new_id("question")
                explanation = q["explanation"]
                if q.get("note"):
                    explanation += f"\n注: {q['note']}"
                cur.execute(
                    """INSERT INTO questions(id,course_id,qtype,stem,options_json,answer,explanation,
                       year,source_document_id,status,created_at,code,image_path)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (qid, course_id, q.get("qtype", "calc"), q["stem"], "[]",
                     q["answer"], explanation, year, doc_id, "approved", ts,
                     q["code"], f"database/exam_images/gongcheng/p{q['page']}.jpg"))
                cur.execute("INSERT INTO questions_fts(question_id,stem) VALUES(?,?)",
                            (qid, q["stem"]))
                added["questions"] += 1
            if not cur.execute(
                    "SELECT 1 FROM evidence WHERE subject_type='question' AND subject_id=?",
                    (qid,)).fetchone():
                cur.execute(
                    """INSERT INTO evidence(id,course_id,subject_type,subject_id,document_id,
                       chunk_id,page_number,snippet,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                    (new_id("evidence"), course_id, "question", qid, doc_id,
                     chunk_by_page[q["page"]], q["page"],
                     f"{year} {q['code']} {q['stem']}", ts))
                added["evidence"] += 1
            if not cur.execute(
                    """SELECT 1 FROM relations WHERE course_id=? AND source_id=?
                       AND relation_type='tested_by' AND target_id=?""",
                    (course_id, concept_id, qid)).fetchone():
                cur.execute(
                    """INSERT INTO relations(id,course_id,source_type,source_id,target_type,
                       target_id,relation_type,evidence,source,status,created_at,score)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (new_id("relation"), course_id, "concept", concept_id,
                     "question", qid, "tested_by", f"{year} {q['code']}",
                     "manual", "approved", ts, 1.0))
                added["relations"] += 1

    con.commit()
    counts = {t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("courses", "documents", "concepts", "questions",
                        "chunks", "evidence", "relations")}
    print(json.dumps({"course_id": course_id, "doc_id": doc_id,
                      "added": added, "totals": counts}, ensure_ascii=False, indent=2))
    con.close()


if __name__ == "__main__":
    main()
