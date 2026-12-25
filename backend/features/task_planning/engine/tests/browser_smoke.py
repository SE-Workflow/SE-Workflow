"""Run the actual Studio page in headless Chrome against isolated databases and loopback HTTP."""

import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from werkzeug.serving import make_server
from graph_fixture import provider, ROOT, REVIEW

sys.path.insert(0, str(ROOT))
from backend.app import main as app
from backend.features.design_spec import api as platform_a
from backend.shared.engine.store import PlanStore


def graph_review(graph):
    if graph["tasks"][0]["task_name"] != "裁决交互回归":
        return REVIEW
    items = [
        dict(item_id="R1", type="cycle", severity="blocker", message="误报循环"),
        dict(
            item_id="R2",
            type="logic_gap",
            severity="blocker",
            nodes=["T01"],
            message="缺少验证证据",
        ),
    ]
    return dict(REVIEW, passed=False, items=items, blockers=[i["message"] for i in items])


def main():
    with tempfile.TemporaryDirectory() as tmp, provider(tmp, graph_review=graph_review) as calls:
        app.app.testing = True
        app.store = PlanStore(Path(tmp) / "plans")
        platform_a.DATA_ROOT = Path(tmp) / "m1"
        with (
            patch.dict(os.environ, {"API_ACCESS_KEY": ""}),
            make_server("127.0.0.1", 0, app.app, threaded=True) as web,
        ):
            threading.Thread(target=web.serve_forever, daemon=True).start()
            try:
                subprocess.run(
                    [
                        "node",
                        str(Path(__file__).with_suffix(".mjs")),
                        f"http://127.0.0.1:{web.server_port}",
                    ],
                    check=True,
                    cwd=ROOT,
                    timeout=90,
                )
                assert any(c[1] == "task_graph_generation" for c in calls)
            finally:
                web.shutdown()


if __name__ == "__main__":
    main()
