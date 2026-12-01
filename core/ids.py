"""稳定唯一 ID 生成。格式: <prefix>_<16位hex>"""
from __future__ import annotations

import secrets

_PREFIXES = {
    "document": "doc",
    "chunk": "chk",
    "concept": "con",
    "question": "que",
    "relation": "rel",
    "evidence": "evd",
    "mastery": "mst",
    "event": "evt",
    "job": "job",
    "course": "crs",
}


def new_id(kind: str) -> str:
    prefix = _PREFIXES.get(kind, kind[:3])
    return f"{prefix}_{secrets.token_hex(8)}"
