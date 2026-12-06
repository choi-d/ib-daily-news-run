import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture()
def app(tmp_path, monkeypatch):
    from config import Config

    class TestConfig(Config):
        TESTING = True
        DATA_DIR = tmp_path
        DB_PATH = tmp_path / "test.sqlite3"
        LOG_DIR = tmp_path / "logs"
        SCHEDULER_ENABLED = False
        REFRESH_ON_STARTUP = False

    from app import create_app
    return create_app(TestConfig, start_scheduler=False)


@pytest.fixture()
def client(app):
    return app.test_client()
