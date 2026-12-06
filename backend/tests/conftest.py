import os

os.environ["DATABASE_URL"] = "postgresql://wangxu@/kedu_test?host=/tmp&port=17893"
os.environ["REDIS_URL"] = "redis://127.0.0.1:17894/1"
os.environ["PROJECT_ID"] = "kedu-test"
os.environ["JWT_SECRET"] = "test-jwt-secret-with-at-least-32-characters"
os.environ["SEED_DEMO"] = "false"

import pytest
from fastapi.testclient import TestClient

from core.db import transaction
from core.passwords import encode_password
from domain import seed as seed_module


@pytest.fixture(scope="session")
def client():
    # A single app lifespan creates the schema; each test resets data via TRUNCATE.
    from main import app

    with transaction() as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
    with TestClient(app) as test_client:
        with transaction() as conn:
            for role in ("admin", "operator", "viewer"):
                conn.execute(
                    "INSERT INTO users(username,password,role) VALUES (%s,%s,%s) "
                    "ON CONFLICT DO NOTHING",
                    (role, encode_password(f"pw-{role}"), role),
                )
        yield test_client


def _token(client, role):
    response = client.post("/auth/login", json={"username": role, "password": f"pw-{role}"})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


@pytest.fixture
def admin_headers(client):
    return {"Authorization": f"Bearer {_token(client, 'admin')}"}


@pytest.fixture
def operator_headers(client):
    return {"Authorization": f"Bearer {_token(client, 'operator')}"}


@pytest.fixture
def viewer_headers(client):
    return {"Authorization": f"Bearer {_token(client, 'viewer')}"}


@pytest.fixture
def seeded(client):
    """Truncate all business tables and reload the demo catalog between tests."""
    with transaction() as conn:
        conn.execute(
            "TRUNCATE equivalency_selection, selection_course, course_plan, course_match, "
            "equivalency_request, course_closure, jobs, glossary_alias, glossary_concept, "
            "partner_course RESTART IDENTITY CASCADE"
        )
        seed_module.seed(conn)
    return True


def run_compare(client, headers, reference):
    response = client.post(f"/equivalencies/{reference}/compare", headers=headers)
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    from domain.tasks import run as run_job

    with transaction() as conn:
        job = conn.execute("SELECT kind,payload FROM jobs WHERE id=%s", (job_id,)).fetchone()
        run_job(conn, job["kind"], job["payload"])
        conn.execute("UPDATE jobs SET status='succeeded' WHERE id=%s", (job_id,))
