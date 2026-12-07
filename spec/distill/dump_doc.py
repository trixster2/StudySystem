"""打印一份课件的全文分块，供蒸馏 Agent 阅读。

用法：
    .venv/Scripts/python.exe spec/distill/dump_doc.py <document_id>
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.services import document_service as ds  # noqa: E402


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: dump_doc.py <document_id>")
        return 2
    d = ds.get_document_structure(sys.argv[1], full_text=True)
    print(f"# {d['title']} | {d['page_count']} pages | {d['document_id']}")
    for c in d["chunks"]:
        print(f"\n[p{c['page_number']}] {c['content']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
