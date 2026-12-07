import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_ROOTS = (
    REPO_ROOT / "01idea2req_project",
    REPO_ROOT,
)
for path in MODULE_ROOTS:
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))