from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
SRC = BASE / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from weekend_timeline.api import create_app

app = create_app(BASE)
