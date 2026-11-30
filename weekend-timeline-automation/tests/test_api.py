from pathlib import Path

from fastapi.testclient import TestClient

from weekend_timeline.api import create_app


def test_health_and_static_frontend(project_copy: Path):
    client = TestClient(create_app(project_copy))
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["version"] == "0.40.5"
    assert health.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in health.headers["content-security-policy"]
    page = client.get("/")
    assert page.status_code == 200
    assert "Previous timelines" in page.text
    assert "Select the on-cycle release" in page.text
    assert "Production On-Cycle release" in page.text
    assert "Testing and recovery sources" in page.text


def test_history_is_available_without_servicenow(project_copy: Path):
    client = TestClient(create_app(project_copy))
    response = client.get("/api/history")
    assert response.status_code == 200
    assert response.json() == []


def test_mutating_api_requires_application_header(project_copy: Path):
    client = TestClient(create_app(project_copy))
    response = client.post("/api/system/test-auth")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "REQUEST_ORIGIN_REQUIRED"
