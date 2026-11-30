from __future__ import annotations

import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
SRC = BASE / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import uvicorn
from dotenv import load_dotenv


def main() -> int:
    load_dotenv(BASE / ".env", override=False)
    host = os.getenv("WEB_HOST", "127.0.0.1")
    port = int(os.getenv("WEB_PORT", "8000"))
    uvicorn.run("app:app", host=host, port=port, reload=False, access_log=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
