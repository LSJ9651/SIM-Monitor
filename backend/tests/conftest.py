from __future__ import annotations

import logging
import shutil
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings
from app.crypto import CredentialCipher
from app.database import Database
from app.factory import create_app
from tests.helpers import FakeAuthSession, FakeTelecomClient


class Runtime:
    def __init__(self):
        self.query_client = FakeTelecomClient()
        self.onboarding_client = FakeTelecomClient()
        self.auth_sessions: list[FakeAuthSession] = []

    def auth_factory(self, phone: str) -> FakeAuthSession:
        session = FakeAuthSession(phone)
        self.auth_sessions.append(session)
        return session


@pytest.fixture()
def settings():
    data_dir = PROJECT_DIR / "data" / "test-runs" / uuid.uuid4().hex
    data_dir.mkdir(parents=True)
    settings = Settings(
        data_dir=data_dir,
        database_path=data_dir / "test.sqlite3",
        frontend_dist=data_dir / "frontend-dist",
        encryption_key="test-encryption-key-that-is-long-enough-123456",
        telecom_query_retries=0,
    )
    yield settings
    # Release rotating log file handles on Windows before removing test data.
    logger = logging.getLogger("sim_monitor")
    for handler in list(logger.handlers):
        if getattr(handler, "_sim_monitor_handler", False):
            logger.removeHandler(handler)
            handler.close()
    shutil.rmtree(data_dir, ignore_errors=True)


@pytest.fixture()
def db(settings):
    database = Database(settings.database_path)
    database.initialize()
    return database


@pytest.fixture()
def cipher(settings):
    return CredentialCipher(settings.encryption_key)


@pytest.fixture()
def runtime():
    return Runtime()


@pytest.fixture()
def app(settings, runtime):
    return create_app(
        settings,
        start_scheduler=False,
        query_client_factory=lambda: runtime.query_client,
        onboarding_client_factory=lambda: runtime.onboarding_client,
        auth_factory=runtime.auth_factory,
    )


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client
