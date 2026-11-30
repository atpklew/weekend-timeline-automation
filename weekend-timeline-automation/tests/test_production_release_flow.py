from __future__ import annotations

from pathlib import Path

from weekend_timeline.config import load_settings
from weekend_timeline.servicenow import ServiceNowClient


class FakeResponse:
    def __init__(self, rows):
        self.status_code = 200
        self._rows = rows
        self.text = ''

    def json(self):
        return {'result': self._rows}


def test_exact_production_release_uses_confirmed_release_relationship(project_copy: Path):
    client = ServiceNowClient(load_settings(project_copy))
    calls: list[tuple[str, str]] = []

    def fake_get(url, **kwargs):
        query = kwargs['params']['sysparm_query']
        calls.append((url, query))
        if url.endswith('/rm_release'):
            return FakeResponse([{
                'sys_id': {'value': 'release-sys-id', 'display_value': 'release-sys-id'},
                'number': {'value': 'RLSE0012658', 'display_value': 'RLSE0012658'},
                'type': {'value': 'on_cycle', 'display_value': 'On-cycle'},
                'state': {'value': 'confirmed', 'display_value': 'Confirmed'},
                'planned_start_date': {'value': '2026-09-12 17:30:00', 'display_value': '2026-09-12 17:30:00'},
                'planned_end_date': {'value': '2026-09-13 00:30:00', 'display_value': '2026-09-13 00:30:00'},
            }])
        return FakeResponse([{
            'sys_id': {'value': 'change-sys-id', 'display_value': 'change-sys-id'},
            'number': {'value': 'CHG0045706', 'display_value': 'CHG0045706'},
            'u_confirmed_release': {'value': 'release-sys-id', 'display_value': 'RLSE0012658'},
            'short_description': {'value': 'Production database change', 'display_value': 'Production database change'},
            'assignment_group': {'value': 'group-id', 'display_value': 'Ensono Mainframe DB2 Logical'},
            'cmdb_ci': {'value': 'ci-id', 'display_value': 'Rules'},
        }])

    client.session.get = fake_get
    release, changes = client.inspect_release('rlse0012658')

    assert release.number == 'RLSE0012658'
    assert len(changes) == 1
    assert changes[0].number == 'CHG0045706'
    assert calls[0][1] == 'number=RLSE0012658'
    assert calls[1][1].startswith('u_confirmed_release=release-sys-id')
    assert all(url.startswith('https://atpco.service-now.com/api/now/table/') for url, _ in calls)
