"""Replay public inputs using only mock models and the test suite's simulated decisions."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from idea2req.config import ROOT, load_settings
from idea2req.reports import export
from idea2req.schemas import Stage
from idea2req.store import StateStore
from idea2req.workflow import create_run
from m1_eval import load_cases, score
from test_core_workflow import advance, decide, reach


def replay(case, folder):
    folder.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=folder) as scratch:
        store = StateStore(Path(scratch) / "workflow.db")
        config = load_settings(ROOT / "config" / "settings.yaml")
        state = advance(store, create_run(store, case.idea, "mock", config))
        if state.stage == Stage.WAITING_FOR_USER:
            decide(store, state, "accept-idea", "仅按提供的项目说明讨论，未明确范围保留待确认。")
        export(reach(store, state), folder, store)
    score(case, folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=("RepoGenesis", "E2EDev"))
    parser.add_argument("source", type=Path)
    parser.add_argument("runs", type=Path, help="Use a fresh output directory for each replay")
    parser.add_argument("--case")
    args = parser.parse_args()
    cases = load_cases(args.source, args.dataset)
    selected = [case for case in cases if not args.case or case.case_id == args.case]
    if not selected:
        parser.error("unknown case")
    for case in selected:
        replay(case, args.runs / case.dataset / case.case_id)
        print(case.dataset, case.case_id, "OK", flush=True)


if __name__ == "__main__":
    main()
