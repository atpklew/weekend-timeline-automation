from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture
def project_copy(tmp_path: Path) -> Path:
    base = Path(__file__).resolve().parents[1]
    target = tmp_path / "project"
    target.mkdir()
    for name in ["config", "static", "src", ".env.example"]:
        source = base / name
        if source.is_dir():
            import shutil
            shutil.copytree(source, target / name)
        else:
            (target / name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    env = (target / ".env.example").read_text(encoding="utf-8")
    env = env.replace("DATABASE_PATH=data/weekend_timeline.sqlite3", "DATABASE_PATH=data/test.sqlite3")
    env = env.replace("SNOW_API_KEY=", "SNOW_API_KEY=" + "x" * 90)
    env = env.replace("TRUSTED_HOSTS=127.0.0.1,localhost", "TRUSTED_HOSTS=127.0.0.1,localhost,testserver")
    env = env.replace("RATE_LIMIT_PER_MINUTE=240", "RATE_LIMIT_PER_MINUTE=5000")
    env = env.replace("RATE_LIMIT_SENSITIVE_PER_MINUTE=30", "RATE_LIMIT_SENSITIVE_PER_MINUTE=5000")
    (target / ".env").write_text(env, encoding="utf-8")
    return target


@pytest.fixture
def mutation_headers() -> dict[str, str]:
    return {"X-Weekend-Request": "1"}
