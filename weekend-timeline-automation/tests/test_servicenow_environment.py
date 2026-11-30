from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from datetime import datetime, timedelta

from weekend_timeline.config import load_settings
from weekend_timeline.servicenow import ServiceNowClient


class FakeResponse:
    def __init__(self, status_code, rows=None, text=''):
        self.status_code = status_code
        self._rows = rows or []
        self.text = text

    def json(self):
        return {'result': self._rows}


def test_release_picker_uses_selected_environment(project_copy: Path):
    settings = replace(
        load_settings(project_copy),
        snow_environment='production',
        snow_base_url='https://atpco.service-now.com',
        snow_api_key='x' * 90,
    )
    client = ServiceNowClient(settings)

    def fake_get(url, **kwargs):
        assert url.startswith('https://atpco.service-now.com/api/now/table/rm_release')
        return FakeResponse(200, [{
            'sys_id': {'value': 'abc', 'display_value': 'abc'},
            'number': {'value': 'RLSE0012658', 'display_value': 'RLSE0012658'},
            'type': {'value': 'on_cycle', 'display_value': 'On-cycle'},
            'planned_start_date': {'value': (datetime.now() + timedelta(days=14)).strftime('%Y-%m-%d 17:30:00'), 'display_value': (datetime.now() + timedelta(days=14)).strftime('%Y-%m-%d 17:30:00')},
            'state': {'value': 'confirmed', 'display_value': 'Confirmed'},
        }])

    client.session.get = fake_get
    rows = client.list_releases(limit=10, on_cycle_only=True)
    assert rows[0]['number'] == 'RLSE0012658'
    assert rows[0]['cycle_type'] == 'On-cycle'


def test_access_diagnostic_distinguishes_auth_failure(project_copy: Path):
    settings = replace(
        load_settings(project_copy),
        snow_environment='production',
        snow_base_url='https://atpco.service-now.com',
        snow_api_key='x' * 90,
    )
    client = ServiceNowClient(settings)
    client.session.get = lambda *args, **kwargs: FakeResponse(401, text='not authenticated')
    result = client.diagnose_access()
    assert result['status'] == 'auth_failed'
    assert result['environmentLabel'] == 'PROD'
