import os

os.environ["DATABASE_URL"] = "sqlite:///./test_app.db"
os.environ["AUTO_SEED"] = "false"
os.environ["AUTO_AI_REVIEW"] = "false"
os.environ["LLM_ENABLED"] = "false"
os.environ["LLM_API_KEY"] = ""
os.environ["USE_CHROMA"] = "false"
os.environ["JWT_SECRET"] = "test-secret-32-bytes-long-1234567890"
os.environ["UPLOAD_DIR"] = "./test_uploads"

import pytest
from fastapi.testclient import TestClient

from app.core.database import Base, SessionLocal, engine
from app.core.seed import seed_demo
from app.main import app


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_demo(db)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def _login(client, username, password):
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["data"]["token"]}


@pytest.fixture()
def headers(client):
    return {
        "student": _login(client, "student", "student123"),
        "teacher": _login(client, "teacher", "teacher123"),
        "admin": _login(client, "admin", "admin123"),
    }
