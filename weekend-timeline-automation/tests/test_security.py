from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from weekend_timeline.api import _validate_uploaded_file, create_app
from weekend_timeline.config import load_settings
from weekend_timeline.secret_store import SecretStoreError, WindowsDpapiSecretStore
from weekend_timeline.servicenow import ServiceNowClient
from weekend_timeline.utils import ensure_within, excel_safe


def test_path_traversal_blocked(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError):
        ensure_within(root, tmp_path / "outside.txt")


def test_excel_formula_injection_escaped():
    assert excel_safe('=HYPERLINK("x")').startswith("'")
    assert excel_safe('+SUM(1,2)').startswith("'")
    assert excel_safe("normal") == "normal"


def test_settings_repr_does_not_expose_key(project_copy: Path):
    settings = load_settings(project_copy)
    assert settings.snow_api_key
    assert settings.snow_api_key not in repr(settings)


def test_custom_servicenow_host_is_rejected(project_copy: Path, monkeypatch):
    env_path = project_copy / ".env"
    text = env_path.read_text(encoding="utf-8")
    text = text.replace("https://atpco.service-now.com", "https://evil.example.com")
    env_path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="not approved"):
        load_settings(project_copy)


def test_local_auth_cannot_bind_to_network(project_copy: Path):
    env_path = project_copy / ".env"
    text = env_path.read_text(encoding="utf-8").replace("WEB_HOST=127.0.0.1", "WEB_HOST=0.0.0.0")
    env_path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="loopback"):
        load_settings(project_copy)


def test_untrusted_host_is_blocked(project_copy: Path):
    client = TestClient(create_app(project_copy), base_url="http://untrusted.example")
    response = client.get("/api/health")
    assert response.status_code == 400


def test_invalid_import_files_are_rejected(tmp_path: Path):
    fake_pdf = tmp_path / "bad.pdf"
    fake_pdf.write_bytes(b"not a pdf")
    with pytest.raises(Exception):
        _validate_uploaded_file(fake_pdf, ".pdf")
    fake_xlsx = tmp_path / "bad.xlsx"
    fake_xlsx.write_bytes(b"not a zip")
    with pytest.raises(Exception):
        _validate_uploaded_file(fake_xlsx, ".xlsx")


def test_servicenow_requests_verify_tls_and_block_redirects(project_copy: Path):
    settings = replace(load_settings(project_copy), snow_api_key="x" * 90)
    client = ServiceNowClient(settings)
    captured = {}

    class Response:
        status_code = 200
        text = ""
        def json(self):
            return {"result": []}

    def fake_get(url, **kwargs):
        captured.update(kwargs)
        return Response()

    client.session.get = fake_get
    client.query_table("rm_release", "numberSTARTSWITHRLSE", limit=1)
    assert captured["verify"] is True
    assert captured["allow_redirects"] is False
    assert "x-sn-apikey" in captured["headers"]
    assert "X-Request-ID" in captured["headers"]


def test_dpapi_store_is_not_silently_available_off_windows(tmp_path: Path):
    store = WindowsDpapiSecretStore(tmp_path / "key.dpapi")
    if not store.supported():
        with pytest.raises(SecretStoreError):
            store.save("x" * 90)


def test_system_status_never_exposes_api_key(project_copy: Path):
    from weekend_timeline.service import WorkflowService
    settings = load_settings(project_copy)
    payload = WorkflowService(settings).system_status(refresh=False)
    serialized = __import__('json').dumps(payload)
    assert settings.snow_api_key not in serialized
    assert 'x' * 90 not in serialized
    assert payload['serviceNow']['keyConfigured'] is True
    assert payload['serviceNow']['secretProvider'] in {'environment', 'windows_dpapi'}


def test_default_configuration_is_production_release_first(project_copy: Path):
    settings = load_settings(project_copy)
    assert settings.snow_environment == 'production'
    assert settings.snow_base_url == 'https://atpco.service-now.com'
    assert settings.default_source_mode == 'release'
    assert settings.release_ticket_required is True
    assert settings.allow_week_window_fallback is False
