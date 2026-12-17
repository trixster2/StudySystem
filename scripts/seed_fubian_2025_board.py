"""把 2026-12-17 课堂板书中的 2025 复变函数真题（一、1—4）同步进源库。

用法:
    python3 scripts/seed_fubian_2025_board.py <全景照片> <左半照片>

幂等: 按课程名、文档标题、(year, code) 查重, 重跑只补缺失项, 不重复插入。
板书是唯一来源; 答案均已独立复算。第 4 题分母中段被老师的手遮住,
可见的 )² 与右下角高阶导数公式共同确定分母为 3(ζ-z)², 解析里已标注。
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.ids import new_id  # noqa: E402

DB = ROOT / "database" / "studysystem.db"
COURSE_NAME = "工程数学"
YEAR = "2025"

CONCEPTS = [
    ("复数幂与多值函数",
     "复数幂 z^α = e^{α Ln z}, Ln z = ln|z| + i Arg z 多值, 故分数幂一般有多个值, "
     "由辐角 Arg z = arg z + 2kπ 的不同分支给出。",
     "求 i^(2/3) 这类题先写 Ln i = i(π/2 + 2kπ), 再乘指数 2/3, k 只取使结果互异的值。"),
    ("复变函数极限与连续性",
     "z→z0 时函数值的极限; 有理函数在分母不为零处连续, 极限可直接代入, "
     "0/0 型先约去公因子再代入。",
     "本题分母 1+z²=(z-i)(z+i), 与分子约去 (z-i) 后在 z=i 处连续, 代入得 -1/2。"),
    ("幂函数映射 w=z²",
     "w=z² 把模平方、辐角加倍: z=ρe^{iθ} 时 w=ρ²e^{i2θ}; "
     "扇形区域的张角随之加倍, 半径平方。",
     "0<arg z<π/2、|z|<2 映成 0<arg w<π、|w|<4, 即上半圆盘。"),
    ("柯西积分公式与高阶导数公式",
     "f^{(n)}(z0) = n!/(2πi) ∮ f(z)/(z-z0)^{n+1} dz; "
     "反过来, 形如 ∮ g(ζ)/(ζ-z)² dζ 的积分等于 2πi g'(z)。",
     "先认出被积函数的 g(ζ) 与分母幂次, 再套公式, 不要对 ζ 直接求导了事。"),
]

QUESTIONS = [
    {
        "code": "一、1", "concept": 0, "doc": 1,
        "stem": "i^(2/3) = ____。",
        "answer": "1/2 + i√3/2，1/2 − i√3/2，−1（共三个值）",
        "explanation": (
            "i^(2/3) = e^{(2/3)Ln i}，Ln i = ln|i| + i Arg i = i(π/2 + 2kπ)，"
            "故 i^(2/3) = e^{i(π+4kπ)/3} = cos((π+4kπ)/3) + i sin((π+4kπ)/3)，k=0,1,2。"
            "k=0 得 1/2+i√3/2；k=1（辐角 5π/3）得 1/2−i√3/2；k=2（辐角 3π）得 −1。"
            "三者立方均为 −1 = i²，可作验算。"
        ),
        "snippet": "2025 一、1. i^(2/3) = ；板书推导 i^(2/3)=e^{(2/3)Ln i}，结果 1/2+i√3/2，1/2−i√3/2，−1。",
        "crop": (0.14, 0.35, 0.62, 0.50),
    },
    {
        "code": "一、2", "concept": 1, "doc": 1,
        "stem": "lim_{z→i} (z−i) / [z(1+z²)] = ____。",
        "answer": "−1/2",
        "explanation": (
            "1+z² = (z−i)(z+i)，约去公因子 (z−i) 得 1/[z(z+i)]，"
            "它在 z=i 处连续（板书标注“连续性”），直接代入："
            "1/[i·(i+i)] = 1/(i·2i) = 1/(−2) = −1/2。"
        ),
        "snippet": "2. lim_{z→i} (z−i)/[z(1+z²)] = −1/2，板书标注连续性，约分得 1/[z(z+i)]。",
        "crop": (0.14, 0.50, 0.75, 0.75),
    },
    {
        "code": "一、3", "concept": 2, "doc": 0,
        "stem": "w = z² 将 z 平面中 0 < arg z < π/2，|z| < 2 映成 w 平面中 ____。",
        "answer": "0 < arg w < π，|w| < 4",
        "explanation": (
            "设 z = ρe^{iθ}，则 w = z² = ρ²e^{i2θ}：模平方、辐角加倍。"
            "ρ<2 给出 |w|=ρ²<4；0<θ<π/2 给出 0<arg w=2θ<π。"
            "像区域是半径 4 的上半圆盘。"
        ),
        "snippet": "3. w=z² 将 z 平面中 0<arg z<π/2，|z|<2 映成 w 平面中 0<arg w<π，|w|<4；z=ρe^{iθ}，w=ρ²e^{i2θ}。",
        "crop": (0.50, 0.39, 1.00, 0.67),
    },
    {
        "code": "一、4", "concept": 3, "doc": 0,
        "stem": "设 f(z) = ∮_{|ζ|=3} (ζ²+3ζ) / [3(ζ−z)²] dζ，则 f′(1−i) = ____。",
        "answer": "4πi/3",
        "explanation": (
            "记 g(ζ) = (ζ²+3ζ)/3，则 f(z) = ∮_{|ζ|=3} g(ζ)/(ζ−z)² dζ。"
            "由柯西高阶导数公式（板书右下角 f^{(n)}(z0) = n!/(2πi) ∮ f(z)/(z−z0)^{n+1} dz），"
            "当 |z|<3 时 f(z) = 2πi g′(z) = 2πi(2z+3)/3。"
            "于是 f′(z) = 4πi/3 为常数，f′(1−i) = 4πi/3。"
            "注：板书照片中分母中段被老师的手遮住，可见的 )² 与高阶导数公式共同确定分母为 3(ζ−z)²；"
            "板书第二行 2πi((ζ²+3ζ)/3) 是套公式前的 g(ζ)，尚未求导代入。"
        ),
        "snippet": "4. f(z)=∮_{|ζ|=3} (ζ²+3ζ)/[3(ζ−z)²] dζ，则 f′(1−i)=；板书右下角高阶导数公式。分母中段被手遮挡，)² 可见。",
        "crop": (0.49, 0.59, 0.99, 0.79),
    },
]

DOCS = [
    ("2025 复变真题课堂板书（全景）", "2025复变真题板书_全景.jpg",
     "2025 复变函数真题一、1—4 课堂板书全景：一、1 i^(2/3) 三个值；一、2 极限 −1/2；"
     "一、3 w=z² 映射区域；一、4 柯西高阶导数公式求 f′(1−i)。"),
    ("2025 复变真题课堂板书（左半）", "2025复变真题板书_左半.jpg",
     "2025 一、1. i^(2/3) = ；2. lim_{z→i} (z−i)/[z(1+z²)] = −1/2，连续性，约分 1/[z(z+i)]。"),
]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    sources = [Path(sys.argv[1]), Path(sys.argv[2])]
    for p in sources:
        if not p.exists():
            raise SystemExit(f"照片不存在: {p}")

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    ts = now()
    added = {"course": 0, "documents": 0, "chunks": 0, "concepts": 0,
             "questions": 0, "evidence": 0, "relations": 0}

    row = cur.execute("SELECT id FROM courses WHERE name=?", (COURSE_NAME,)).fetchone()
    if row:
        course_id = row["id"]
    else:
        course_id = new_id("course")
        cur.execute(
            "INSERT INTO courses(id,name,description,created_at) VALUES(?,?,?,?)",
            (course_id, COURSE_NAME,
             "2026-12-17 课堂板书导入：2025 年真题一、1—4（i 的分数幂、极限、w=z² 映射、柯西高阶导数公式）。",
             ts))
        added["course"] = 1

    raw_dir = ROOT / "courses" / course_id / "raw"
    parsed_dir = ROOT / "courses" / course_id / "parsed"
    raw_dir.mkdir(parents=True, exist_ok=True)
    parsed_dir.mkdir(parents=True, exist_ok=True)

    doc_ids, chunk_ids = [], []
    for (title, filename, chunk_text), src in zip(DOCS, sources):
        dest = raw_dir / filename
        if not dest.exists() or dest.stat().st_size != src.stat().st_size:
            shutil.copyfile(src, dest)
        row = cur.execute(
            "SELECT id FROM documents WHERE course_id=? AND title=?",
            (course_id, title)).fetchone()
        if row:
            doc_id = row["id"]
        else:
            doc_id = new_id("document")
            cur.execute(
                """INSERT INTO documents(id,course_id,title,filename,file_type,storage_path,
                   file_size,status,parse_error,page_count,meta_json,created_at,doc_type)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (doc_id, course_id, title, filename, "jpg",
                 f"courses/{course_id}/raw/{filename}", dest.stat().st_size,
                 "parsed", "", 1,
                 json.dumps({"source": "课堂板书照片", "captured": "2026-12-17",
                             "transcription": "人工转录"}, ensure_ascii=False),
                 ts, "exam"))
            added["documents"] += 1
        doc_ids.append(doc_id)

        row = cur.execute(
            "SELECT id FROM chunks WHERE document_id=? AND chunk_index=0",
            (doc_id,)).fetchone()
        if row:
            chunk_id = row["id"]
        else:
            chunk_id = new_id("chunk")
            cur.execute(
                """INSERT INTO chunks(id,document_id,chunk_index,page_number,heading,content,created_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (chunk_id, doc_id, 0, 1, title, chunk_text, ts))
            cur.execute("INSERT INTO chunks_fts(chunk_id,content) VALUES(?,?)",
                        (chunk_id, chunk_text))
            added["chunks"] += 1
            (parsed_dir / f"{doc_id}.json").write_text(json.dumps(
                {"document_id": doc_id,
                 "pages": [{"page": 1, "heading": title, "text": chunk_text}]},
                ensure_ascii=False, indent=2), encoding="utf-8")
        chunk_ids.append(chunk_id)

    concept_ids = []
    for name, definition, explanation in CONCEPTS:
        row = cur.execute(
            "SELECT id FROM concepts WHERE course_id=? AND name=?",
            (course_id, name)).fetchone()
        if row:
            concept_ids.append(row["id"])
            continue
        cid = new_id("concept")
        cur.execute(
            """INSERT INTO concepts(id,course_id,name,aliases_json,definition,explanation,
               difficulty,status,source_type,created_at,updated_at,parent_id)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)""",
            (cid, course_id, name, "[]", definition, explanation, 3,
             "approved", "manual", ts, ts))
        concept_ids.append(cid)
        added["concepts"] += 1

    # 每题裁剪图, 与既有真题 image_path 约定一致
    from PIL import Image
    img_dir = ROOT / "database" / "exam_images" / "2025-fubian"
    img_dir.mkdir(parents=True, exist_ok=True)

    for i, q in enumerate(QUESTIONS, start=1):
        img_rel = f"database/exam_images/2025-fubian/A{i}.jpg"
        img_path = ROOT / img_rel
        if not img_path.exists():
            im = Image.open(sources[q["doc"]])
            w, h = im.size
            x0, y0, x1, y1 = q["crop"]
            im.crop((int(w * x0), int(h * y0), int(w * x1), int(h * y1))).save(
                img_path, quality=92)

        row = cur.execute(
            "SELECT id FROM questions WHERE course_id=? AND year=? AND code=?",
            (course_id, YEAR, q["code"])).fetchone()
        if row:
            qid = row["id"]
        else:
            qid = new_id("question")
            cur.execute(
                """INSERT INTO questions(id,course_id,qtype,stem,options_json,answer,explanation,
                   year,source_document_id,status,created_at,code,image_path)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (qid, course_id, "fill", q["stem"], "[]", q["answer"], q["explanation"],
                 YEAR, doc_ids[q["doc"]], "approved", ts, q["code"], img_rel))
            cur.execute("INSERT INTO questions_fts(question_id,stem) VALUES(?,?)",
                        (qid, q["stem"]))
            added["questions"] += 1

        if not cur.execute(
                "SELECT 1 FROM evidence WHERE subject_type='question' AND subject_id=?",
                (qid,)).fetchone():
            cur.execute(
                """INSERT INTO evidence(id,course_id,subject_type,subject_id,document_id,
                   chunk_id,page_number,snippet,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (new_id("evidence"), course_id, "question", qid, doc_ids[q["doc"]],
                 chunk_ids[q["doc"]], 1, q["snippet"], ts))
            added["evidence"] += 1

        cid = concept_ids[q["concept"]]
        if not cur.execute(
                """SELECT 1 FROM relations WHERE course_id=? AND source_id=?
                   AND relation_type='tested_by' AND target_id=?""",
                (course_id, cid, qid)).fetchone():
            cur.execute(
                """INSERT INTO relations(id,course_id,source_type,source_id,target_type,
                   target_id,relation_type,evidence,source,status,created_at,score)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (new_id("relation"), course_id, "concept", cid, "question", qid,
                 "tested_by", q["snippet"], "manual", "approved", ts, 1.0))
            added["relations"] += 1

    con.commit()

    counts = {t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("courses", "documents", "concepts", "questions",
                        "chunks", "evidence", "relations")}
    print(json.dumps({"course_id": course_id, "doc_ids": doc_ids,
                      "added": added, "totals": counts}, ensure_ascii=False, indent=2))
    con.close()


if __name__ == "__main__":
    main()
