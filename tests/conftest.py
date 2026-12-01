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
    for mod in list(sys.modules):
        if mod.startswith("core"):
            del sys.modules[mod]
    from core.database import init_db
    init_db()
    return d


@pytest.fixture()
def services(data_home):
    from core.services import document_service, graph_service, rag_service
    return {
        "doc": document_service,
        "graph": graph_service,
        "rag": rag_service,
    }
