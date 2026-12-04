import sys
from pathlib import Path

# Make `import app` work however pytest is launched (pytest, python -m pytest, any OS).
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
