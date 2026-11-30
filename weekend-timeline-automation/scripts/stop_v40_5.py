from __future__ import annotations
import json
import os
import signal
from pathlib import Path

base = Path(__file__).resolve().parents[1]
state_path = base / ".runtime" / "server.json"
if not state_path.exists():
    print("No V40.5 server state was found.")
    raise SystemExit(0)
state = json.loads(state_path.read_text(encoding="utf-8"))
pid = int(state.get("pid") or 0)
if pid:
    try:
        os.kill(pid, signal.SIGTERM)
        print(f"Stopped V40.5 server process {pid}.")
    except ProcessLookupError:
        print("The recorded V40.5 server is no longer running.")
    except PermissionError:
        print("The server could not be stopped with the current Windows account.")
        raise SystemExit(1)
state_path.unlink(missing_ok=True)
