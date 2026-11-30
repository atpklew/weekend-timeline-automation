from __future__ import annotations

import compileall
import shutil
import subprocess
import sys
from pathlib import Path


def run(command: list[str], base: Path) -> None:
    print("  >", " ".join(command))
    subprocess.run(command, cwd=base, check=True)


def main() -> int:
    base = Path(__file__).resolve().parents[1]
    python = sys.executable
    if not compileall.compile_dir(base / "src", quiet=1):
        raise RuntimeError("Python compilation failed")
    run([python, "-m", "pytest", "--cov=src/weekend_timeline", "--cov-report=term-missing"], base)
    coverage_file = base / ".coverage"
    if coverage_file.exists():
        coverage_file.unlink()
    node = shutil.which("node")
    if node:
        run([node, "--check", "static/app.js"], base)
    else:
        print("Node.js not found; JavaScript syntax check skipped.")
    run([python, "generate_preview.py"], base)
    run([python, "scripts/source_security_scan.py", "--base", str(base)], base)
    run([python, "scripts/package_hygiene.py", "--base", str(base)], base)
    print("\nV40.5 validation completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
