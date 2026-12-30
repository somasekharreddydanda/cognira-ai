"""Shared isolated pytest fixtures (fresh temp SQLite DB, wiki dir, checkpoints)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "cognira_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_file = (data_dir / "test.db").resolve()
    ckpt_file = (data_dir / "ckpt.db").resolve()

    monkeypatch.setenv("COGNIRA_ENV", "test")
    monkeypatch.setenv("COGNIRA_SECRET_KEY", "unit-test-secret-key-0123456789abcdef0123456789")
    monkeypatch.setenv("COGNIRA_DATA_DIR", str(data_dir))
    monkeypatch.setenv("COGNIRA_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("COGNIRA_CHECKPOINT_DB", str(ckpt_file))
    monkeypatch.setenv("COGNIRA_UPLOAD_DIR", str(data_dir / "uploads"))
    monkeypatch.setenv("COGNIRA_WIKI_DIR", str(data_dir / "wiki"))
    monkeypatch.setenv("COGNIRA_LLM_MODE", "deterministic_local")
    monkeypatch.setenv("COGNIRA_SEED_DEMO_USERS", "true")

    from backend.config import reset_settings_cache
    from backend.db.session import dispose_db, init_db, session_scope
    from backend.security.auth import seed_default_workspaces_and_users
    from backend.security.rate_limit import rate_limiter
    from retrieval.engine import invalidate_retrieval_cache

    reset_settings_cache()
    dispose_db()
    rate_limiter.reset()
    invalidate_retrieval_cache()
    init_db()
    with session_scope() as db:
        seed_default_workspaces_and_users(db)

    yield data_dir

    dispose_db()
    reset_settings_cache()
    invalidate_retrieval_cache()


@pytest.fixture()
def client(isolated_env):
    from backend.main import create_app

    app = create_app()
    with TestClient(app) as tc:
        yield tc


def auth_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
