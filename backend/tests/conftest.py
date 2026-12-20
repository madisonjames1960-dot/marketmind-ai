import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://marketmind:devpass@localhost:5432/marketmind_test")
os.environ["ENVIRONMENT"] = "test"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["OPENAI_API_KEY"] = ""

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.db import engine  # noqa: E402
from app.main import app  # noqa: E402

HEADERS = {"x-mm-client": "web"}


@pytest.fixture(scope="session", autouse=True)
def migrated():
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def no_real_waits(monkeypatch):
    """The AI retry waits a few seconds when a service is busy; tests should not."""
    from app.ai import providers
    monkeypatch.setattr(providers, "sleep", lambda seconds: None)
    providers.reset_model_health()
    # Tests use a fixed model list; asking Google which models exist is tested on its own.
    providers._AVAILABLE = (None, float("inf"))


@pytest.fixture(autouse=True)
def clean_db():
    yield
    with engine.begin() as c:
        c.execute(text("TRUNCATE users, sessions, login_attempts, audit_events, ai_conversations, ai_messages, model_invocations CASCADE"))
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    with TestClient(app) as c:
        c.headers.update(HEADERS)
        yield c


def register(client, email="ilias@example.com", password="StrongPass123", name="Ilias Test"):
    return client.post("/api/auth/register", json={"full_name": name, "email": email, "password": password, "timezone": "Africa/Lagos"})


@pytest.fixture
def logged_in(client):
    r = register(client)
    assert r.status_code == 201, r.text
    return client
