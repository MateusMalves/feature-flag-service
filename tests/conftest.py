import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        test_client.session_factory = testing_session
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def make_flag(client):
    def _make(key="new-checkout", **overrides):
        body = {"key": key, "environment": "prod", "rollout_percentage": 0}
        body.update(overrides)
        response = client.post("/flags", json=body)
        assert response.status_code == 201, response.text
        return response.json()

    return _make


def evaluate(client, key="new-checkout", **overrides):
    body = {"key": key, "environment": "prod"}
    body.update(overrides)
    return client.post("/evaluate", json=body)
