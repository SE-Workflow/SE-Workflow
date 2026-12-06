import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_ROOTS = (
    REPO_ROOT / "01idea2req_project",
    REPO_ROOT,
    REPO_ROOT / "02taskdoc_project",
    REPO_ROOT / "03assignment_project",
    REPO_ROOT / "04execution_project",
)
for path in MODULE_ROOTS:
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))