from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .artifact_signing import ArtifactSigner
from .config import Settings
from .database import Database
from .utils import ensure_within, iso_now, opaque_id, safe_filename, sha256_file


class LocalArtifactStore:
    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db
        self.signer = ArtifactSigner(settings.base_dir / "data")
        settings.archive_root.mkdir(parents=True, exist_ok=True)
        settings.latest_root.mkdir(parents=True, exist_ok=True)

    def register(
        self,
        *,
        source_path: Path,
        run: dict[str, Any],
        artifact_type: str,
        artifact_status: str,
        revision: int,
        actor: str,
        supersedes_artifact_id: str | None = None,
    ) -> dict[str, Any]:
        weekend = run["weekend_date"]
        year, month, day = weekend.split("-")
        release = safe_filename(run["release_number"])
        folder = self.settings.archive_root / year / month / day / release / artifact_status
        folder.mkdir(parents=True, exist_ok=True)
        suffix = "FINAL" if artifact_status == "final" else "REVIEW_DRAFT"
        revision_suffix = "" if revision == 1 else f"_R{revision:02d}"
        filename = f"Weekend_Timeline_{weekend}_{release}_{suffix}{revision_suffix}.xlsx"
        destination = folder / filename
        if destination.exists():
            existing_hash = sha256_file(destination)
            source_hash = sha256_file(source_path)
            if existing_hash != source_hash:
                raise RuntimeError("An artifact with this immutable production name already exists.")
        else:
            shutil.copy2(source_path, destination)
        digest = sha256_file(destination)
        artifact = {
            "artifact_id": opaque_id("artifact"),
            "run_id": run["run_id"],
            "release_number": run["release_number"],
            "weekend_date": weekend,
            "artifact_type": artifact_type,
            "artifact_status": artifact_status,
            "revision_number": revision,
            "source_draft_revision": int(run.get("draft_revision") or 0),
            "profile_name": run["profile_name"],
            "file_name": filename,
            "storage_backend": "local",
            "storage_location": str(destination.relative_to(self.settings.base_dir)),
            "sha256": digest,
            "file_size": destination.stat().st_size,
            "created_by": actor,
            "created_at": iso_now(),
            "finalized_by": actor if artifact_status == "final" else None,
            "finalized_at": iso_now() if artifact_status == "final" else None,
            "supersedes_artifact_id": supersedes_artifact_id,
            "integrity_algorithm": ArtifactSigner.ALGORITHM,
            "metadata": {
                "sourceDraftRevision": int(run.get("draft_revision") or 0),
                "integrityModel": "sha256+hmac-sha256",
            },
        }
        artifact["integrity_signature"] = self.signer.sign(artifact)
        self._write_integrity_sidecar(destination, artifact)
        self.db.add_artifact(artifact)
        if artifact_status == "final":
            if supersedes_artifact_id:
                self.db.execute(
                    "UPDATE artifacts SET artifact_status='superseded' WHERE artifact_id=?",
                    (supersedes_artifact_id,),
                )
            self._update_latest(destination)
        return artifact

    def sign_existing(self, artifact: dict[str, Any], path: Path) -> dict[str, Any]:
        artifact.setdefault("source_draft_revision", 0)
        artifact.setdefault("integrity_algorithm", ArtifactSigner.ALGORITHM)
        artifact.setdefault("metadata", {})
        artifact["metadata"].setdefault("integrityModel", "sha256+hmac-sha256")
        artifact["integrity_signature"] = self.signer.sign(artifact)
        self._write_integrity_sidecar(path, artifact)
        return artifact

    def resolve(self, artifact: dict[str, Any]) -> Path:
        path = ensure_within(self.settings.base_dir, self.settings.base_dir / artifact["storage_location"])
        if not path.exists():
            raise FileNotFoundError("The archived artifact could not be found.")
        if sha256_file(path) != artifact["sha256"]:
            raise RuntimeError("File integrity check failed for this archived artifact.")
        if not self.signer.verify(artifact):
            raise RuntimeError("Artifact metadata signature verification failed.")
        return path

    def _write_integrity_sidecar(self, destination: Path, artifact: dict[str, Any]) -> None:
        payload = {
            "file": destination.name,
            "sha256": artifact["sha256"],
            "signature": artifact["integrity_signature"],
            "algorithm": artifact.get("integrity_algorithm", ArtifactSigner.ALGORITHM),
            "artifactId": artifact["artifact_id"],
            "sourceDraftRevision": artifact.get("source_draft_revision", 0),
        }
        destination.with_suffix(destination.suffix + ".integrity.json").write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def _update_latest(self, final_path: Path) -> None:
        for existing in self.settings.latest_root.iterdir():
            if existing.is_file():
                existing.unlink()
        shutil.copy2(final_path, self.settings.latest_root / final_path.name)
        sidecar = final_path.with_suffix(final_path.suffix + ".integrity.json")
        if sidecar.exists():
            shutil.copy2(sidecar, self.settings.latest_root / sidecar.name)
        pointer = self.settings.latest_root / "LATEST_FINAL.txt"
        pointer.write_text(str(final_path), encoding="utf-8")
