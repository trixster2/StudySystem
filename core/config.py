"""StudySystem 全局配置：路径、环境变量、默认值。"""
from __future__ import annotations

import json
import os
from pathlib import Path

# 项目根目录（本文件位于 core/ 下，根目录是其父目录）
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 允许通过环境变量整体重定向数据目录（测试/部署用）
DATA_HOME = Path(os.environ.get("STUDYSYSTEM_HOME", PROJECT_ROOT)).resolve()

DB_PATH = Path(os.environ.get("STUDYSYSTEM_DB", DATA_HOME / "database" / "studysystem.db"))
INDEX_DIR = Path(os.environ.get("STUDYSYSTEM_INDEX", DATA_HOME / "indexes"))
LOG_DIR = Path(os.environ.get("STUDYSYSTEM_LOGS", DATA_HOME / "logs"))
CONFIG_DIR = Path(os.environ.get("STUDYSYSTEM_CONFIG", DATA_HOME / "config"))
COURSES_DIR = Path(os.environ.get("STUDYSYSTEM_COURSES", DATA_HOME / "courses"))

# 默认用户（MVP 单用户）
DEFAULT_USER = os.environ.get("STUDYSYSTEM_USER", "default")

# 掌握度阈值
MASTERY_THRESHOLD = float(os.environ.get("STUDYSYSTEM_MASTERY_THRESHOLD", "0.6"))

SUPPORTED_EXTENSIONS = {".pdf", ".pptx", ".docx", ".txt", ".md"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tiff"}


def ensure_dirs() -> None:
    for p in (DB_PATH.parent, INDEX_DIR, LOG_DIR, CONFIG_DIR, COURSES_DIR):
        p.mkdir(parents=True, exist_ok=True)


def get_config_path() -> Path:
    return CONFIG_DIR / "settings.json"


def load_settings() -> dict:
    p = get_config_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_settings(data: dict) -> None:
    ensure_dirs()
    get_config_path().write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
