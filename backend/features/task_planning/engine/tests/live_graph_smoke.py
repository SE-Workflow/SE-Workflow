"""Opt-in, billable provider smoke. Only sends the synthetic order fixture."""

import argparse
import json
import os
import subprocess
import sys
import zipfile
from dotenv import load_dotenv

from pathlib import Path

from graph_fixture import ROOT, sample

MODULE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE_ROOT))
from taskplan_service.graph_api import package
from taskplan_service.graph_workflow import Workflow, initial


def check_export(state, folder):
    """Use a test-only copy for a simulated confirmation. No live write or approval."""
    req = dict(
        action="confirm",
        confirmed=True,
        actor="M5 自动化验收（模拟确认）",
        reason="仅验证排期与文档，未获用户审批，禁止正式发布",
    )
    test = Workflow(test=True).run(initial(state, req), req, state)
    assert test["status"] == "awaiting_approval", test["problem"]
    assert (
        test["plan"]["metadata"]["origin"] == "test" and state["status"] == "waiting_confirmation"
    )
    assert test["plan"]["tasks"] == state["graph"]["tasks"]
    assert test["plan"]["dependencies"] == state["graph"]["dependencies"]
    archive = folder / "openspec.zip"
    archive.write_bytes(package(test["plan"]))
    with zipfile.ZipFile(archive) as z:
        z.extractall(folder)
    change = state["source"]["change_id"]
    cli = ROOT / "node_modules/@fission-ai/openspec/bin/openspec.js"

    def run(*args):
        env = dict(os.environ, OPENSPEC_TELEMETRY="0", CI="1", NO_COLOR="1")
        result = subprocess.run(
            ["node", str(cli), *args, "--json"],
            cwd=folder,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=20,
            check=True,
        )
        return json.loads(result.stdout)

    valid = run("validate", change, "--type", "change", "--strict", "--no-interactive")
    assert valid["items"][0]["valid"]
    apply = run("instructions", "apply", "--change", change)
    assert apply["progress"]["total"] == len(test["plan"]["tasks"])
    report = {
        "strict": valid,
        "progress": apply["progress"],
        "status": test["status"],
        "confirmed_by_test": True,
        "checks": test["stages"],
        "provider_graph_hash": state["graph_hash"],
    }
    (folder / "checks.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("OpenSpec", apply["progress"], "export", folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export-test-copy", action="store_true")
    opts = parser.parse_args()
    load_dotenv(ROOT / ".env")
    # Keep the production result at the interactive gate, without authorizing it.
    req = {"action": "new", "input": sample(), "generate": True}
    state = Workflow().run(initial(None, req), req)
    for call in state["calls"]:
        print(json.dumps(call, ensure_ascii=False))
    print(state["status"], state.get("review"), state.get("problem"))
    if state["status"] != "waiting_confirmation":
        raise SystemExit(1)
    print([t["task_id"] for t in state["graph"]["tasks"]], state["graph_hash"])
    if opts.export_test_copy:
        folder = ROOT / "data/m5-acceptance" / state["id"]
        folder.mkdir(parents=True, exist_ok=False)
        (folder / "provider.json").write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        check_export(state, folder)


if __name__ == "__main__":
    main()
