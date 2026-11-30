from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_tree(source: Path, destination: Path) -> None:
    if source.exists():
        shutil.copytree(source, destination, dirs_exist_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    base = Path(args.base).resolve()
    backup_root = base / "backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = backup_root / f"weekend_timeline_backup_{stamp}.zip"

    with tempfile.TemporaryDirectory() as temp_dir:
        stage = Path(temp_dir) / "weekend_timeline_backup"
        stage.mkdir()
        db_source = base / "data" / "weekend_timeline.sqlite3"
        if db_source.exists():
            db_target = stage / "data" / "weekend_timeline.sqlite3"
            db_target.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(db_source) as source, sqlite3.connect(db_target) as target:
                source.backup(target)
        signing_key = base / "data" / "artifact_signing_key.dpapi"
        if signing_key.exists():
            signing_target = stage / "data" / signing_key.name
            signing_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(signing_key, signing_target)
        copy_tree(base / "archive", stage / "archive")
        copy_tree(base / "runs", stage / "runs")
        copy_tree(base / "latest", stage / "latest")
        copy_tree(base / "config", stage / "config")
        for name in ("README.md", ".env.example"):
            source = base / name
            if source.exists():
                shutil.copy2(source, stage / name)
        manifest = {
            "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "applicationVersion": "0.40.5",
            "containsSecrets": False,
            "notes": "The ServiceNow API key and .env are excluded. The DPAPI-protected artifact signing key is included so existing artifact signatures remain verifiable for the same Windows user profile and machine.",
            "files": [],
        }
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                manifest["files"].append({
                    "path": str(path.relative_to(stage)).replace("\\", "/"),
                    "size": path.stat().st_size,
                    "sha256": sha256(path),
                })
        (stage / "backup_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in stage.rglob("*"):
                if path.is_file():
                    archive.write(path, path.relative_to(stage))
    print(destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
