"""Regression for the unwanted reviewer-comment dialog shown in the screenshot."""

from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from weekend_timeline.api import create_app
from test_v40_5_oct10 import _create_offline_run


@pytest.mark.parametrize("code", [
    "PLACEMENT_REVIEW_REQUIRED", "DURATION_MISMATCH",
    "MANUAL_OVERRIDE_SOURCE_CHANGED", "POSSIBLE_DUPLICATE_SCOPE",
])
def test_warning_acknowledgment_requires_no_comment_and_keeps_audit(project_copy, monkeypatch, mutation_headers, code):
    service, run, _ = _create_offline_run(project_copy, monkeypatch)
    issue = deepcopy(next(issue for issue in run["issues"] if issue["severity"] == "warning"))
    issue.update(issue_id=f"no-comment-{code}", code=code)
    service.db.save_revision(run["run_id"], run["draft_revision"], run["timelineRows"], [issue])
    response = TestClient(create_app(project_copy)).post(
        f"/api/runs/{run['run_id']}/issues/{issue['issue_id']}/acknowledge",
        headers=mutation_headers, json={},
    )
    assert response.status_code == 200
    acknowledged = response.json()["issues"][0]
    assert acknowledged["status"] == "acknowledged"
    assert acknowledged["resolution_comment"] == ""
    assert acknowledged["resolved_by"] == "Timeline Reviewer"
    assert acknowledged["resolved_at"]


def test_information_needs_no_acknowledgment_and_blocking_cannot_be_acknowledged(project_copy, monkeypatch, mutation_headers):
    service, run, _ = _create_offline_run(project_copy, monkeypatch)
    info = deepcopy(next(issue for issue in run["issues"] if issue["severity"] == "information"))
    blocking = {**info, "issue_id": "blocking-test", "severity": "blocking", "blocking": True, "code": "MISSING_PREDECESSOR"}
    service.db.save_revision(run["run_id"], run["draft_revision"], run["timelineRows"], [info, blocking])
    client = TestClient(create_app(project_copy))
    response = client.post(f"/api/runs/{run['run_id']}/issues/{info['issue_id']}/acknowledge", headers=mutation_headers, json={})
    assert response.status_code == 200
    unchanged = next(issue for issue in response.json()["issues"] if issue["issue_id"] == info["issue_id"])
    assert unchanged["status"] == "open" and not unchanged["resolved_by"]
    response = client.post(f"/api/runs/{run['run_id']}/issues/blocking-test/acknowledge", headers=mutation_headers, json={})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BLOCKING_ISSUE"


def test_new_page_and_assets_cannot_use_cached_comment_interface(project_copy):
    client = TestClient(create_app(project_copy))
    page = client.get("/")
    assert page.status_code == 200
    assert '<title>Weekend Timeline</title>' in page.text
    assert 'app-build' not in page.text
    assert 'V40.5' not in page.text
    assert 'V40.4' not in page.text
    assert '/assets/app.js?v=0.40.5' in page.text
    assert client.get("/api/health").json()["build"] == "0.40.5"
    for url in ("/", "/assets/app.js?v=0.40.5", "/assets/app.css?v=0.40.5"):
        response = client.get(url)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
    source = client.get("/assets/app.js?v=0.40.5").text
    assert 'prompt(' not in source
    assert 'data-issue-comment' not in source
    assert 'issueRequiresComment' not in source
