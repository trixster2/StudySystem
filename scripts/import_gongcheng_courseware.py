"""把《工程数学》课件 PDF(2026 1a~7c、10)幂等导入源库。

用法:
    .venv/bin/python scripts/import_gongcheng_courseware.py <解压目录>

19 份均为南京理工大学《工程数学》课件(首页/目录页逐份核过):
复变函数第1-5章、积分变换第6-7章、场论第10章。
每份: documents(courseware) + 逐页 chunks(超1200字按段拆) + chunks_fts
+ evidence(subject_type=document, 绑 document_id+chunk_id+page_number)
+ 整页图 export/pages/<document_id>/<页码>.jpg(宽1000, 与现有课件一致)
+ parsed/<document_id>.json。按 course_id+filename 幂等, meta_json 存 sha256。
注: PDF 文本层中文为乱码(字体编码问题, 与库里旧课件同), chunk 首行加
中文标题+页码保证 FTS 可命中; 原文以整页图为准。
"""
from __future__ import annotations

import hashlib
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

# 文件名 -> 标题(首页+目录页高亮节核对, 2026-12-17)
TITLES = {
    "2026 1a.pdf": "工程数学课件 1a 第一章 复变函数（含参考书目）",
    "2026 1b.pdf": "工程数学课件 1b 第一章 复数与复变函数",
    "2026 2a.pdf": "工程数学课件 2a 第二章 解析函数·复数列",
    "2026 2b.pdf": "工程数学课件 2b 第二章 解析函数·复变函数的极限和连续性",
    "2026 2c.pdf": "工程数学课件 2c 第二章 解析函数·复变函数的可导性和解析性",
    "2026 2d.pdf": "工程数学课件 2d 第二章 解析函数·共形映射",
    "2026 3a.pdf": "工程数学课件 3a 第三章 复积分·复变函数的积分",
    "2026 3b.pdf": "工程数学课件 3b 第三章 复积分·Cauchy积分公式与积分的应用",
    "2026 4a.pdf": "工程数学课件 4a 第四章 级数·无穷级数与Taylor级数",
    "2026 4b.pdf": "工程数学课件 4b 第四章 级数·Laurent级数与级数的应用",
    "2026 5a.pdf": "工程数学课件 5a 第五章 留数及其应用·留数和留数的计算",
    "2026 5b.pdf": "工程数学课件 5b 第五章 留数及其应用·留数定理与留数的应用",
    "2026 6a.pdf": "工程数学课件 6a 第六章 Fourier变换（含参考书目）",
    "2026 6b.pdf": "工程数学课件 6b 第六章 Fourier变换的性质",
    "2026 6c.pdf": "工程数学课件 6c 第六章 Fourier变换的应用",
    "2026 7a.pdf": "工程数学课件 7a 第七章 Laplace变换的引入",
    "2026 7b.pdf": "工程数学课件 7b 第七章 Laplace变换的性质",
    "2026 7c.pdf": "工程数学课件 7c 第七章 Laplace变换的应用",
    "2026 10.pdf": "工程数学课件 10 第十章 场论",
}


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def split_page(text: str, max_chars: int = 1200) -> list[str]:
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


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    src_dir = Path(sys.argv[1])
    import pymupdf

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    ts = now()
    row = cur.execute("SELECT id FROM courses WHERE name=?", (COURSE_NAME,)).fetchone()
    if not row:
        raise SystemExit(f"课程不存在: {COURSE_NAME}")
    course_id = row["id"]
    raw_dir = ROOT / "courses" / course_id / "raw"
    parsed_dir = ROOT / "courses" / course_id / "parsed"
    raw_dir.mkdir(parents=True, exist_ok=True)
    parsed_dir.mkdir(parents=True, exist_ok=True)

    report = []
    for filename, title in TITLES.items():
        src = src_dir / filename
        if not src.exists():
            raise SystemExit(f"缺文件: {src}")
        sha = hashlib.sha256(src.read_bytes()).hexdigest()
        with pymupdf.open(src) as pdf:
            pages = [{"page": i + 1, "heading": title,
                      "text": page.get_text("text").strip()}
                     for i, page in enumerate(pdf)]
            page_count = len(pdf)

            existing = cur.execute(
                "SELECT id,meta_json FROM documents WHERE course_id=? AND filename=?",
                (course_id, filename)).fetchone()
            added = {"documents": 0, "chunks": 0, "evidence": 0, "images": 0}
            if existing:
                doc_id = existing["id"]
                meta = json.loads(existing["meta_json"] or "{}")
                if meta.get("sha256") and meta["sha256"] != sha:
                    raise SystemExit(f"{filename} 已存在但 sha256 不同, 停下人工核对")
            else:
                dest = raw_dir / filename
                if not dest.exists() or dest.stat().st_size != src.stat().st_size:
                    shutil.copyfile(src, dest)
                doc_id = new_id("document")
                cur.execute(
                    """INSERT INTO documents(id,course_id,title,filename,file_type,
                       storage_path,file_size,status,parse_error,page_count,meta_json,
                       created_at,doc_type) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (doc_id, course_id, title, filename, "pdf",
                     f"courses/{course_id}/raw/{filename}", dest.stat().st_size,
                     "parsed", "", page_count,
                     json.dumps({"source": "用户提供课件 zip 2026_1b_15_tyjm.zip",
                                 "sha256": sha,
                                 "note": "文本层中文乱码, 原文以整页图为准"},
                                ensure_ascii=False),
                     ts, "courseware"))
                added["documents"] = 1

            # chunks + FTS + evidence(逐页, 幂等)
            chunk_index = cur.execute(
                "SELECT COALESCE(MAX(chunk_index)+1,0) FROM chunks WHERE document_id=?",
                (doc_id,)).fetchone()[0]
            for page in pages:
                first_chunk = cur.execute(
                    "SELECT id FROM chunks WHERE document_id=? AND page_number=? "
                    "ORDER BY chunk_index LIMIT 1", (doc_id, page["page"])).fetchone()
                if not first_chunk:
                    header = f"《工程数学》{title} 第{page['page']}页"
                    body = page["text"] or "(本页无文本层, 见整页图)"
                    for sub in split_page(f"{header}\n{body}"):
                        cid = new_id("chunk")
                        cur.execute(
                            """INSERT INTO chunks(id,document_id,chunk_index,page_number,
                               heading,content,created_at) VALUES(?,?,?,?,?,?,?)""",
                            (cid, doc_id, chunk_index, page["page"], title, sub, ts))
                        cur.execute(
                            "INSERT INTO chunks_fts(chunk_id,content) VALUES(?,?)",
                            (cid, sub))
                        chunk_index += 1
                        added["chunks"] += 1
                        if first_chunk is None:
                            first_chunk = {"id": cid}
                if not cur.execute(
                        """SELECT 1 FROM evidence WHERE subject_type='document'
                           AND subject_id=? AND document_id=? AND page_number=?""",
                        (doc_id, doc_id, page["page"])).fetchone():
                    cur.execute(
                        """INSERT INTO evidence(id,course_id,subject_type,subject_id,
                           document_id,chunk_id,page_number,snippet,created_at)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
                        (new_id("evidence"), course_id, "document", doc_id, doc_id,
                         first_chunk["id"], page["page"],
                         f"{title} 第{page['page']}页", ts))
                    added["evidence"] += 1

            # 整页图 export/pages/<doc_id>/<page>.jpg, 宽 1000
            img_dir = ROOT / "export" / "pages" / doc_id
            img_dir.mkdir(parents=True, exist_ok=True)
            for i, page in enumerate(pdf):
                out = img_dir / f"{i + 1}.jpg"
                if out.exists():
                    continue
                zoom = 1000 / page.rect.width
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
                pix.save(str(out), jpg_quality=85)
                added["images"] += 1

            (parsed_dir / f"{doc_id}.json").write_text(json.dumps(
                {"document_id": doc_id, "pages": pages},
                ensure_ascii=False, indent=2), encoding="utf-8")
        report.append({"file": filename, "title": title, "doc_id": doc_id,
                       "pages": page_count, "added": added})
        print(f"{filename} pages={page_count} added={added} doc={doc_id}")

    con.commit()
    totals = {t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("courses", "documents", "concepts", "questions",
                        "chunks", "evidence", "relations")}
    totals["chunks_fts"] = cur.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
    print(json.dumps({"course_id": course_id, "totals": totals},
                     ensure_ascii=False, indent=2))
    con.close()


if __name__ == "__main__":
    main()
