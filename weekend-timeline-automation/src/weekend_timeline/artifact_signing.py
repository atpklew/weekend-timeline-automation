from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path
from typing import Any

from .secret_store import WindowsDpapiSecretStore


class ArtifactSigner:
    """HMAC-sign artifact metadata with a machine-local protected key.

    Windows desktop deployments protect the signing key with DPAPI for the
    current user. Non-Windows development/test environments use a mode-0600
    local key file so automated tests can exercise the same integrity path.
    """

    ALGORITHM = "hmac-sha256"
    _ENTROPY = b"ATPCO Weekend Timeline Artifact Signing v40.1"

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.dpapi_path = self.data_dir / "artifact_signing_key.dpapi"
        self.dev_path = self.data_dir / "artifact_signing_key.dev"

    def sign(self, artifact: dict[str, Any]) -> str:
        return hmac.new(self._key(), self._payload(artifact), hashlib.sha256).hexdigest()

    def verify(self, artifact: dict[str, Any]) -> bool:
        expected = str(artifact.get("integrity_signature") or "")
        if not expected:
            # Legacy artifacts created before V40.1 remain hash-verified only.
            return True
        actual = self.sign(artifact)
        return hmac.compare_digest(expected, actual)

    def _key(self) -> bytes:
        if WindowsDpapiSecretStore.supported():
            store = WindowsDpapiSecretStore(
                self.dpapi_path,
                description="Weekend Timeline artifact signing key",
                entropy=self._ENTROPY,
            )
            stored = store.load()
            if not stored:
                stored = secrets.token_hex(32)
                store.save(stored)
            return bytes.fromhex(stored)

        if not self.dev_path.exists():
            self.dev_path.write_text(secrets.token_hex(32), encoding="ascii")
            try:
                os.chmod(self.dev_path, 0o600)
            except OSError:
                pass
        return bytes.fromhex(self.dev_path.read_text(encoding="ascii").strip())

    @staticmethod
    def _payload(artifact: dict[str, Any]) -> bytes:
        fields = {
            "artifact_id": artifact.get("artifact_id", ""),
            "run_id": artifact.get("run_id", ""),
            "release_number": artifact.get("release_number", ""),
            "weekend_date": artifact.get("weekend_date", ""),
            "artifact_type": artifact.get("artifact_type", ""),
            "revision_number": int(artifact.get("revision_number") or 0),
            "source_draft_revision": int(artifact.get("source_draft_revision") or 0),
            "file_name": artifact.get("file_name", ""),
            "sha256": artifact.get("sha256", ""),
            "file_size": int(artifact.get("file_size") or 0),
        }
        return json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
