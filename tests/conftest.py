"""测试夹具：使用独立临时数据目录，避免污染正式数据。"""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def data_home(tmp_path_factory):
    d = tmp_path_factory.mktemp("studysystem_test")
    os.environ["STUDYSYSTEM_HOME"] = str(d)
    # config 在首次 import 时读取环境变量，确保在导入 core 前设置
    for mod in list(sys.modules):
        if mod.startswith("core"):
            del sys.modules[mod]
    from core import config  # noqa: F401  触发一次性配置
    from core.database import init_db
    init_db()
    return d


@pytest.fixture()
def services(data_home):
    from core.services import document_service, knowledge_service, learning_service, rag_service
    return {
        "doc": document_service,
        "kn": knowledge_service,
        "lr": learning_service,
        "rag": rag_service,
    }
