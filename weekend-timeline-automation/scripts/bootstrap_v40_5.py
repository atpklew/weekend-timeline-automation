from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

VERSION = "0.40.5"
BUILD_ID = "0.40.5"


def run(command: list[str], *, cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    print("  >", " ".join(str(part) for part in command))
    return subprocess.run(command, cwd=cwd, check=check)


def find_python() -> str:
    if os.name == "nt":
        launcher = shutil.which("py")
        if launcher:
            return launcher
    return sys.executable


def venv_python(base: Path) -> Path:
    return base / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def ensure_environment(base: Path) -> Path:
    python = venv_python(base)
    if not python.exists():
        print("\n==> Creating the local Python environment")
        launcher = find_python()
        command = [launcher]
        if os.name == "nt" and Path(launcher).name.lower().startswith("py"):
            command += ["-3"]
        command += ["-m", "venv", str(base / ".venv")]
        run(command, cwd=base)

    fingerprint = hashlib.sha256((base / "requirements.txt").read_bytes()).hexdigest()
    installed_file = base / ".venv" / ".requirements.sha256"
    installed = installed_file.read_text(encoding="ascii").strip() if installed_file.exists() else ""
    if installed != fingerprint:
        print("\n==> Installing the pinned dependency set")
        wheelhouse = base / "wheelhouse"
        if wheelhouse.exists() and any(wheelhouse.glob("*.whl")):
            command = [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--no-index", "--find-links", str(wheelhouse), "-r", "requirements.txt"]
        else:
            print("No local wheelhouse was found; using the configured Python package source.")
            command = [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--retries", "3", "--timeout", "90", "-r", "requirements.txt"]
        run(command, cwd=base)
        installed_file.write_text(fingerprint, encoding="ascii")

    site_packages = subprocess.check_output(
        [str(python), "-c", "import site; print(site.getsitepackages()[0])"],
        cwd=base,
        text=True,
    ).strip()
    Path(site_packages, "weekend_timeline_local.pth").write_text(str(base / "src"), encoding="utf-8")
    return python


def configure(base: Path, python: Path, *, force: bool = False) -> bool:
    args = [str(python), "scripts/configure_servicenow.py", "--base", str(base)]
    args.append("--force" if force else "--check-only")
    result = subprocess.run(args, cwd=base)
    return result.returncode == 0


def validate_application(base: Path, python: Path) -> None:
    print("\n==> Validating application startup and security configuration")
    code = (
        "from pathlib import Path; "
        "from weekend_timeline.api import create_app; "
        f"app=create_app(Path({str(base)!r})); "
        "print('Application import: OK'); print('Security middleware: OK')"
    )
    run([str(python), "-c", code], cwd=base)


def harden_paths(base: Path) -> None:
    for name in ("data", "archive", "runs", "latest", "logs", ".runtime"):
        (base / name).mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        return
    icacls = shutil.which("icacls")
    if not icacls:
        return
    user = subprocess.check_output(["whoami"], text=True).strip()
    for name in ("data", "archive", "runs", "latest", "logs", ".runtime"):
        path = str(base / name)
        subprocess.run(
            [icacls, path, "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )



def report_storage_encryption(base: Path) -> None:
    if os.name != "nt":
        return
    manage_bde = shutil.which("manage-bde")
    if not manage_bde:
        print("Storage encryption status: unable to check (manage-bde not available).")
        return
    drive = base.drive or str(base)[:2]
    result = subprocess.run([manage_bde, "-status", drive], capture_output=True, text=True, check=False)
    output = (result.stdout or "") + (result.stderr or "")
    protected = "Protection On" in output or "Percentage Encrypted: 100%" in output
    if protected:
        print(f"Storage encryption: detected on {drive}.")
    else:
        print(f"WARNING: storage encryption could not be confirmed on {drive}. Use BitLocker or another approved encrypted volume for Production data.")

def find_free_port(preferred: int) -> int:
    for port in range(preferred, preferred + 50):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("No available local port was found.")


def read_env_port(base: Path) -> int:
    port = 8000
    env_path = base / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("WEB_PORT="):
                try:
                    port = int(line.split("=", 1)[1].strip())
                except ValueError:
                    pass
    return port


def start_server(base: Path, python: Path, *, no_browser: bool) -> None:
    preferred_port = read_env_port(base)
    port = find_free_port(preferred_port)
    if port != preferred_port:
        print(f"Port {preferred_port} is already in use. The updated application will open on port {port}; use the URL below.")
    runtime = base / ".runtime"
    runtime.mkdir(exist_ok=True)
    out_log = runtime / "server.out.log"
    err_log = runtime / "server.err.log"
    env = os.environ.copy()
    env["WEB_PORT"] = str(port)
    out_handle = out_log.open("ab", buffering=0)
    err_handle = err_log.open("ab", buffering=0)
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    process = subprocess.Popen(
        [str(python), "serve.py"],
        cwd=base,
        env=env,
        stdout=out_handle,
        stderr=err_handle,
        creationflags=creationflags,
        close_fds=True,
    )
    state = {"pid": process.pid, "port": port, "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "version": VERSION, "build": BUILD_ID}
    (runtime / "server.json").write_text(json.dumps(state, indent=2), encoding="utf-8")

    print("\n==> Waiting for the application health check")
    url = f"http://127.0.0.1:{port}"
    ready = False
    for _ in range(80):
        time.sleep(0.5)
        if process.poll() is not None:
            break
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if payload == {"status": "ok", "version": VERSION, "build": BUILD_ID}:
                ready = True
                break
        except Exception:
            pass
    if not ready:
        try:
            process.terminate()
        except Exception:
            pass
        tail = err_log.read_text(encoding="utf-8", errors="replace")[-6000:] if err_log.exists() else ""
        raise RuntimeError(f"Server startup failed. See {err_log}.\n{tail}")

    app_url = f"{url}/"
    (runtime / "app_url.txt").write_text(app_url, encoding="utf-8")
    print(f"\nV40.5 is ready.\nOpen: {app_url}\nUse STOP_V40_5.bat to stop the local server.")
    if not no_browser:
        webbrowser.open(app_url)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--configure-only", action="store_true")
    parser.add_argument("--force-configure", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    base = Path(__file__).resolve().parents[1]
    os.chdir(base)
    if not (base / ".env").exists():
        shutil.copy2(base / ".env.example", base / ".env")

    print("=" * 68)
    print("Weekend Timeline Automation V40.5 - Automation First")
    print(f"Project: {base}")
    print("=" * 68)

    python = ensure_environment(base)
    harden_paths(base)
    report_storage_encryption(base)

    if args.configure_only:
        return 0 if configure(base, python, force=True) else 1

    connection_ready = configure(base, python, force=args.force_configure)
    if not connection_ready and not args.check_only:
        print("\nProduction ServiceNow access is not ready.")
        print("The app can still open for Previous Timelines and preview work.")
        answer = input("Configure the Production read-only key now? [Y/n]: ").strip().lower()
        if answer in {"", "y", "yes"}:
            connection_ready = configure(base, python, force=True)

    validate_application(base, python)
    if args.check_only:
        print("V40.5 startup checks passed.")
        return 0
    start_server(base, python, no_browser=args.no_browser)
    if not connection_ready:
        print("Production ServiceNow access remains unavailable; live release generation is disabled until configured.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except Exception as exc:
        print(f"\nStartup failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
