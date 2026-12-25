import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_ROOTS = (
    REPO_ROOT / "backend" / "features" / "design_spec" / "engine",
    REPO_ROOT,
)
for path in MODULE_ROOTS:
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
