"""文件存储与路径安全。

所有文件访问限制在 StudySystem 数据目录内；
storage_path 一律保存相对 DATA_HOME 的 POSIX 路径。
"""
from __future__ import annotations

import shutil
from pathlib import Path

from . import config

ALLOWED_SUFFIXES = config.SUPPORTED_EXTENSIONS | config.IMAGE_EXTENSIONS


class StorageError(Exception):
    pass


def safe_join(rel_path: str) -> Path:
    """把相对路径解析到 DATA_HOME 内，禁止越界。"""
    rel = Path(rel_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise StorageError(f"非法路径: {rel_path}")
    target = (config.DATA_HOME / rel).resolve()
    home = config.DATA_HOME.resolve()
    if home not in target.parents and target != home:
        raise StorageError(f"路径越界: {rel_path}")
    return target


def course_dir(course_id: str) -> Path:
    d = config.COURSES_DIR / course_id
    for sub in ("raw", "parsed", "distilled", "questions", "knowledge", "reports"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d


def import_file(source: str | Path, course_id: str, filename: str | None = None) -> tuple[Path, str]:
    """把外部文件复制进课程 raw/ 目录，返回 (绝对路径, 相对 storage_path)。"""
    src = Path(source)
    if not src.is_file():
        raise StorageError(f"文件不存在: {src}")
    if src.suffix.lower() not in ALLOWED_SUFFIXES:
        raise StorageError(f"不支持的文件类型: {src.suffix}")
    name = filename or src.name
    # 防止重名：追加短后缀
    dest_dir = course_dir(course_id) / "raw"
    dest = dest_dir / name
    if dest.exists():
        dest = dest_dir / f"{dest.stem}_{src.stat().st_size % 100000}_{dest.suffix}"
    shutil.copy2(src, dest)
    rel = dest.relative_to(config.DATA_HOME).as_posix()
    return dest, rel


def resolve_storage(storage_path: str) -> Path:
    p = safe_join(storage_path)
    if not p.is_file():
        raise StorageError(f"文件不存在: {storage_path}")
    return p
