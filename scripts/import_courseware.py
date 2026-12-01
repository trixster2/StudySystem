"""导入 courses/_assets 下的真实课程资料。

用法（项目根目录，.venv 的 Python）：
    python scripts/import_courseware.py                     # 全部导入（默认 doc_type=courseware）
    python scripts/import_courseware.py --doc-type exam     # 全部按 exam 导入
    python scripts/import_courseware.py --parse             # 导入后立即解析+建 FTS 索引
    python scripts/import_courseware.py --only 10.模电       # 只导入文件名包含关键字的文件
    python scripts/import_courseware.py --course "模拟电子技术"  # 指定目标课程名

说明：
- 课程名取自 `courses/<课程名>/` 目录（_assets 的父目录结构），不写死科目；
- 同名文件不会覆盖 raw 副本（import_document 自动生成 -2/-3 后缀）；
- .ppt（OLE）不支持，跳过并在汇总中列出；
- 解析/索引耗时较长，建议先不带 --parse 导入，再按需分课程解析。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.config import COURSES_DIR  # noqa: E402
from core.database import init_db  # noqa: E402
from core.services import document_service, rag_service  # noqa: E402
from core.storage import ALLOWED_SUFFIXES  # noqa: E402

ASSETS_DIR = COURSES_DIR / "_assets"


def discover(root: Path = ASSETS_DIR, default_course: str = "") -> list[tuple[Path, str]]:
    """返回 [(文件路径, 课程名)]。

    - 嵌套结构 courses/_assets/<课程>/...：课程名取子目录名；
    - 扁平目录（如 D:/studyallin/电路）：课程名取 default_course 或目录名。
    """
    items: list[tuple[Path, str]] = []
    if not root.exists():
        return items
    fallback = default_course or root.name
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in ALLOWED_SUFFIXES:
            continue
        rel = path.relative_to(root)
        course_name = rel.parts[0] if len(rel.parts) >= 2 else fallback
        items.append((path, course_name))
    return items


def main() -> int:
    parser = argparse.ArgumentParser(description="导入 courses/_assets 真实资料")
    parser.add_argument("--doc-type", default="courseware",
                        choices=["courseware", "exam", "homework", "textbook",
                                 "lecture", "note", "formula", "other"],
                        help="文档类型（默认 courseware）")
    parser.add_argument("--parse", action="store_true", help="导入后立即解析并建 FTS 索引")
    parser.add_argument("--only", default="", help="只导入文件名包含该关键字的文件")
    parser.add_argument("--course", default="", help="只导入该课程名（目录名）")
    parser.add_argument("--root", default=str(ASSETS_DIR), help="资料根目录")
    args = parser.parse_args()

    init_db()  # 应用迁移（doc_type 等新列）
    items = discover(Path(args.root), default_course=args.course)
    if args.only:
        items = [(p, c) for p, c in items if args.only in p.name]
    if args.course:
        items = [(p, c) for p, c in items if c == args.course]
    if not items:
        print("没有匹配的文件。检查 courses/_assets/ 结构。")
        return 1

    # 预建课程：按名称复用（同名不重复建课）
    course_ids: dict[str, str] = {}

    def _course_id(name: str) -> str:
        if name in course_ids:
            return course_ids[name]
        existing = next((c for c in document_service.list_courses()
                         if c["name"] == name), None)
        course_ids[name] = (existing["id"] if existing
                            else document_service.create_course(name)["id"])
        return course_ids[name]

    ok, failed, skipped = [], [], []
    for path, course_name in items:
        suffix = path.suffix.lower()
        if suffix == ".ppt":
            skipped.append((path, "OLE .ppt 不支持（需先转成 .pptx）"))
            continue
        try:
            doc = document_service.import_document(
                str(path), _course_id(course_name), doc_type=args.doc_type
            )
            ok.append((course_name, path.name, doc["id"]))
            print(f"[ok] {course_name} / {path.name} -> {doc['id']}")
        except Exception as exc:  # noqa: BLE001 - 汇总全部失败原因
            failed.append((path, str(exc)))
            print(f"[FAIL] {path}: {exc}")

    if args.parse:
        print("\n开始解析与索引…")
        for course_name, filename, doc_id in ok:
            try:
                result = document_service.parse_document(doc_id)
                index = rag_service.index_document(doc_id)
                print(f"[parsed] {course_name}/{filename}: {result['chunks']} chunks, "
                      f"{result['pages']} pages, indexed={index['indexed']}")
            except Exception as exc:  # noqa: BLE001
                print(f"[parse-fail] {doc_id}: {exc}")

    print(f"\n汇总：成功 {len(ok)}，失败 {len(failed)}，跳过 {len(skipped)}")
    for path, reason in skipped:
        print(f"  跳过 {path.name}: {reason}")
    for path, reason in failed:
        print(f"  失败 {path.name}: {reason}")
    return 0 if not failed else 2


if __name__ == "__main__":
    raise SystemExit(main())
