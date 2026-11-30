from pathlib import Path

from weekend_timeline.artifacts import LocalArtifactStore
from weekend_timeline.config import load_settings
from weekend_timeline.database import Database
from weekend_timeline.utils import sha256_file


def test_database_and_artifact_integrity(project_copy: Path):
    settings=load_settings(project_copy)
    db=Database(settings.database_path)
    db.create_run(run_id="run1",release_number="RLSE1",release_sys_id="r",weekend_date="2026-09-12",profile_name="standard_outage",output_mode="final",release_json={"number":"RLSE1"},created_by="Tester")
    source=project_copy/"sample.xlsx"; source.write_bytes(b"sample workbook")
    store=LocalArtifactStore(settings,db)
    run=db.get_run("run1")
    artifact=store.register(source_path=source,run=run,artifact_type="weekend_timeline",artifact_status="final",revision=1,actor="Tester")
    resolved=store.resolve(artifact)
    assert resolved.exists()
    assert sha256_file(resolved)==artifact["sha256"]
    assert db.list_artifacts(status="final")
