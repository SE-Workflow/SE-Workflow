import argparse
import asyncio
import difflib
import json
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError

from .config import ROOT, Settings, api_key, load_environment, load_settings
from .human import actions, respond, review_change_requests
from .model import ModelGateway, make_openai_client, validation_message
from .reports import export, json_text, local_time, metrics, run_summary
from .schemas import FlowState, Stage
from .state_machine import TERMINAL, WAITING, is_core
from .store import ConcurrentUpdate, StateStore
from .traceability import lookup
from .workflow import Workflow, create_run, retry_failed

DEFAULT_DB = ROOT / "data" / "workflows.sqlite3"
DEFAULT_SETTINGS = ROOT / "config" / "settings.yaml"

ACTIONS = {
    "clarify": "补充需求", "decide": "裁决当前议题", "defer": "延期并登记未决项",
    "revise-review": "提供整改方向并重审", "approve": "批准并冻结", "reject-spec": "退回需求规格",
    "reject-solution": "退回建设方案", "cancel": "取消流程",
    "decide-review": "确认已确认事项的变更", "revise-spec": "新建规格修订版",
    "accept-idea": "裁决关键澄清缺口", "approve-proposal": "确认建设方案", "reject-proposal": "退回建设方案",
    "approve-review": "确认评审结果", "reject-review": "反馈并重审方案", "return-discussion": "返回多方讨论",
    "return-idea": "返回想法澄清", "edit-artifact": "编辑并重新校验", "approve-design": "批准并冻结设计",
    "reject-design": "退回设计", "revise-design": "修订设计规格",
}


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="多 Agent 需求分析与方案评审")
    root.add_argument("--config", type=Path, default=DEFAULT_SETTINGS, help="启动新流程使用的 YAML")
    root.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite 文件")
    sub = root.add_subparsers(dest="command", required=True)

    start = sub.add_parser("start", help="根据原始想法开始")
    source = start.add_mutually_exclusive_group()
    source.add_argument("--idea", help="原始想法")
    source.add_argument("--idea-file", type=Path, help="UTF-8 想法文件")
    start.add_argument("--mock", action="store_true", help="使用课程管理案例的离线模型")
    start.add_argument("--non-interactive", action="store_true", help="遇到人工节点时保存并返回")
    resume = sub.add_parser("resume", help="从最近的已保存状态继续")
    resume.add_argument("run_id")
    resume.add_argument("--retry-failed", action="store_true", help="重试可恢复失败，或针对已保存方案重新检查和修复映射")
    resume.add_argument("--agenda-time-limit", type=float, metavar="SECONDS",
                        help="重试当前议题时设置总时间上限，累计耗时计入预算")
    resume.add_argument("--model-timeout", type=float, metavar="SECONDS",
                        help="重试时设置该流程中每次模型请求的时限")
    resume.add_argument("--max-stage-calls", type=int, help="六阶段流程的阶段调用预算")
    resume.add_argument("--max-context-chars", type=int, help="六阶段流程的单次请求字符预算")
    resume.add_argument("--non-interactive", action="store_true")

    human = sub.add_parser("respond", help="记录实际操作者的补充、裁决或审批")
    human.add_argument("run_id")
    human.add_argument("action", choices=ACTIONS)
    human.add_argument("--by", dest="actor", required=True, help="操作者姓名")
    human.add_argument("--note", required=True, help="补充内容、决定或退回理由")
    human.add_argument("--version", type=int, help="已查看的工件版本")
    human.add_argument("--artifact-id", help="六阶段流程中当前人工门的工件编号")
    human.add_argument("--revision", type=int, help="已查看的运行快照修订号")
    human.add_argument("--decision", help="返回讨论时重开的 DEC 编号")
    human.add_argument("--content-file", type=Path, help="编辑动作提交的内容 JSON 文件")
    human.add_argument("--issue", help="人工裁决涉及的评审问题编号")

    sub.add_parser("runs", help="列出存储中的流程")
    for name, help_text in {
        "show": "查看流程、方案、评审及审批状态",
        "history": "查询持久化日志和状态快照索引",
        "snapshot": "读取指定序号的状态快照",
        "replay": "按历史顺序重放会议发言和人工操作",
        "compare": "对比两个方案版本",
        "trace": "按需求、议题、决策、评审或验收编号查询",
        "export": "导出所有阶段产物",
        "metrics": "查看运行指标",
    }.items():
        command = sub.add_parser(name, help=help_text)
        command.add_argument("run_id")
        if name == "replay":
            command.add_argument("--agenda", help="仅重放指定议题")
        if name == "snapshot":
            command.add_argument("revision", type=int)
        if name == "compare":
            command.add_argument("from_version", type=int)
            command.add_argument("to_version", type=int)
        if name == "trace":
            command.add_argument("identifier")
            command.add_argument("--version", type=int)
        if name == "export":
            command.add_argument("--directory", type=Path)
    return root


def live(kind: str, data: dict) -> None:
    if kind == "transition":
        previous, target = data["from"], data["to"]
        print(f"{previous} → {target}", flush=True)
        if "options" in data:
            options = " / ".join(f"{key} {name}" for key, name in data["options"].items())
            print(f"  方案 v{data['version']} · {options} · 推荐 {data['recommendation']}")
        if "repaired_from" in data:
            repaired = "、".join(data["decision_ids"] + data.get("source_ids", []) + data.get("issue_ids", []))
            print(f"  方案 v{data['version']} 局部修复 {data['repaired_from']} · {repaired}")
        if "score" in data:
            verdict = "通过" if data["passed"] else "退回"
            print(f"  方案 v{data['version']} · 加权 {data['score']:.2f} · {verdict}")
        elif "passed" in data:
            verdict = "通过" if data["passed"] else "待整改"
            print(f"  方案 v{data['version']} · 问题评审 · {verdict}")
        if "decision" in data:
            print(f"  {data['agenda_id']} · {data['decision_mode']} · {data['decision']}")
        for key in ("reason", "error", "result"):
            if key in data:
                print(f"  {data[key]}")
        for key in ("reasons", "errors", "notes"):
            for item in data.get(key, []):
                print(f"  - {item}")
    elif kind == "round_started":
        print(f"\n{data['agenda_id']} {data['title']} · 第 {data['round']} 轮", flush=True)
    elif kind == "utterance":
        print(f"  [{data['utterance_id']} {data['role']} {data['phase']}/{data['stance']}] {data['claim']}", flush=True)
    elif kind == "independent_review":
        if "issues" in data:
            print(f"  [{data['review_id']}] {data['reviewer']} · {data['verdict']}", flush=True)
            for issue in data["issues"]:
                print(f"    {issue['issue_id']} {issue['severity']} {issue['status']} · {issue['description']}")
        else:
            blocker = " · 阻断" if data["blocker"] else ""
            print(f"  [{data['review_id']}] {data['reviewer']} {data['score']}/5{blocker} · {data['rationale']}", flush=True)
    elif kind == "solution_started":
        print(f"  方案 v{data['version']} 开始生成 · 未决事项 {data['issue_count']} 项", flush=True)
    elif kind == "solution_directions_saved":
        print(f"  方案 v{data['version']} 已保存建设方向", flush=True)
    elif kind == "solution_option_saved":
        print(f"  方案 v{data['version']} 已保存备选 {data['option_id']} 的细节", flush=True)
    elif kind == "solution_outline_saved":
        print(f"  方案 v{data['version']} 的备选方案和建议已保存", flush=True)
    elif kind == "solution_issue_batch":
        print(f"  方案 v{data['version']} 已保存 {data['completed']}/{data['total']} 项未决事项处理建议", flush=True)
    elif kind == "solution_mapping_started":
        print(f"  方案 v{data['version']} 语义复核共 {data['total']} 批", flush=True)
    elif kind == "solution_mapping_resumed":
        print(f"  方案 v{data['version']} 继续语义复核 · 已保存 {data['completed']}/{data['total']} 批", flush=True)
    elif kind == "solution_mapping_split":
        print(f"  复核批次 {data['check_id']} 超时，已拆成 {'、'.join(data['pending_ids'])}", flush=True)
    elif kind == "solution_mapping_checked":
        print(f"  方案 v{data['version']} 已保存语义复核 {data['completed']}/{data['total']} 批", flush=True)
    elif kind == "requirements_started":
        print(f"  开始编写需求 SRS-{data['version']:03} · 依据方案 v{data['proposal_version']}", flush=True)
    elif kind == "requirements_plan_saved":
        source = f" · 沿用 SRS-{data['reused_from']:03} 的来源与章节" if "reused_from" in data else ""
        print(f"  已保存需求提纲 · {data['total']} 项{source}", flush=True)
    elif kind == "requirements_sections_saved":
        part = f" · {data['part']}" if "part" in data else ""
        print(f"  已保存需求规格正文{part}", flush=True)
    elif kind == "requirements_batch_split":
        print(f"  需求条目批次{data.get('reason', '超时')}，拆开生成 · {'、'.join(data['items'])}", flush=True)
    elif kind == "requirements_batch_saved":
        print(f"  已保存需求条目 {data['completed']}/{data['total']} 项", flush=True)
    elif kind == "spec_validation_batch_saved":
        print(f"  已保存需求语义复核 {data['completed']}/{data['total']} 批 · {data['batch']}", flush=True)
    elif kind == "model_call" and data["outcome"] != "ok":
        print(f"  [{data['agent']}] 第 {data['attempt']} 次请求 · {data['error']}", flush=True)


def out_dir(state: FlowState) -> Path:
    return ROOT / "outputs" / state.run_id


def describe_wait(state: FlowState, directory: Path) -> None:
    if is_core(state):
        from .core_human import gate

        view = gate(state)
        if view:
            print(f"当前工件 {view['artifact_id']} · 版本 {view['version']} · 运行修订 {view['revision']}")
            for finding in view["validation_result"]:
                print(f"  - {finding}")
        if view and state.stage in {Stage.PROPOSAL_APPROVAL, Stage.REVIEW_APPROVAL, Stage.DESIGN_APPROVAL}:
            print(f"审阅 {directory / (view['kind'] + '.md')}")
    if state.stage == Stage.WAITING_FOR_USER and state.brief is not None:
        print(f"想法完备度 {state.brief.completeness:.0%}，请补充以下信息。")
        for question in state.brief.questions.values():
            print(f"  - {question}")
    elif state.stage == Stage.HUMAN_ESCALATION and state.escalation == "discussion":
        item = state.agenda_item
        if item is None:
            return
        print(f"{item.agenda_id} {item.title} 需要人工裁决 · {item.stop_reason}")
        for note in state.round_notes:
            print(f"  - {note}")
        for turn in state.meeting.transcript:
            if turn.agenda_item == item.agenda_id and turn.position in {"block", "accept_with_change"}:
                print(f"  - {turn.utterance_id} {turn.claim}")
    elif state.stage == Stage.HUMAN_ESCALATION:
        card = state.scorecards[-1]
        print(f"方案 SP-{card.proposal_version:03} 需要人工处理。{card.summary}")
        for item in card.remediation:
            print(f"  - {item.review_id} {item.action}")
        for request in review_change_requests(state):
            print(json_text(request))
    elif state.stage == Stage.HUMAN_APPROVAL:
        version = state.specs[-1].version
        print(f"需求规格 SRS-{version:03} 等待人工审批，请先查看 {directory / 'RequirementsSpec.md'}。")
    print("可用操作 " + " / ".join(f"{name}（{ACTIONS[name]}）" for name in actions(state)))


def human_input(store: StateStore, state: FlowState) -> bool:
    try:
        action = input("操作（回车退出并保留状态）> ").strip()
        if not action:
            return False
        if action not in actions(state):
            print("当前节点不接受该操作。")
            return False
        actor = input("操作者姓名 > ")
        note = input(f"{ACTIONS[action]}说明 > ")
        if is_core(state):
            from .core_human import gate

            view = gate(state) or {}
            content = json.loads(Path(input("编辑 JSON 文件路径 > ")).read_text(encoding="utf-8-sig")) if action == "edit-artifact" else None
            decision_id = input("重开的 DEC 编号（新增议题时留空）> ").strip() or None if action == "return-discussion" else None
            decision = respond(store, state, action, actor, note, view.get("version"), artifact_id=view.get("artifact_id"),
                               revision=view.get("revision"), decision_id=decision_id, content=content)
            print(f"已记录 {decision.decision_id} · {state.stage}")
            return True
        version = None
        if action in {"approve", "reject-spec", "reject-solution", "revise-spec"}:
            version = int(input("已查看的需求规格版本号（例如 1）> "))
        issue_id = input("需要裁决的评审问题编号 > ").strip() if action == "decide-review" else None
        decision = respond(store, state, action, actor, note, version, issue_id=issue_id)
        print(f"已记录 {decision.decision_id} · {state.stage}")
        return True
    except EOFError:
        return False


async def run_segment(store: StateStore, state: FlowState) -> None:
    settings = Settings.model_validate(state.configuration)
    if state.mode == "mock":
        from .mock import MockModelClient
        client = MockModelClient()
    else:
        client = make_openai_client(settings.model)
    try:
        await Workflow(store, state, ModelGateway(client, settings.model), live).run()
    finally:
        await client.close()


def drive(store: StateStore, state: FlowState, non_interactive: bool) -> int:
    print(f"流程 {state.run_id} · {'模拟模型' if state.mode == 'mock' else '模型服务'}", flush=True)
    directory = out_dir(state)
    while True:
        if state.stage not in WAITING | TERMINAL:
            asyncio.run(run_segment(store, state))
        # 导出时取已提交的状态，避免用中断前尚未落库的内存状态生成报告。
        state = store.load(state.run_id)
        export(state, directory, store)
        print(f"当前状态 {state.stage} · 产物 {directory}", flush=True)
        if state.stage == Stage.FAILED:
            print(state.error)
            return 1
        if state.stage not in WAITING:
            return 0
        describe_wait(state, directory)
        if non_interactive or not human_input(store, state):
            return 0


def _run(args) -> int:
    load_environment()
    store = StateStore(args.db)
    if args.command == "start":
        if not args.mock and not api_key():
            raise ValueError("缺少 MODEL_API_KEY，可配置 .env 或用 --mock 运行离线示例")
        if args.idea_file:
            idea = args.idea_file.read_text(encoding="utf-8-sig")
        elif args.idea is not None:
            idea = args.idea
        elif args.mock:
            idea = (ROOT / "examples" / "course_idea.txt").read_text(encoding="utf-8")
        elif args.non_interactive:
            raise ValueError("请在非交互模式下通过 --idea 或 --idea-file 提供初始想法")
        else:
            idea = input("初始想法 > ")
        state = create_run(store, idea, "mock" if args.mock else "model", load_settings(args.config))
        return drive(store, state, args.non_interactive)
    if args.command == "runs":
        print(json_text([row | {"at": local_time(row["at"])} for row in store.runs()]))
        return 0
    state = store.load(args.run_id)
    match args.command:
        case "resume":
            limits = (args.agenda_time_limit, args.model_timeout, args.max_stage_calls, args.max_context_chars)
            if any(limit is not None for limit in limits) and not args.retry_failed:
                raise ValueError("重试预算参数须与 --retry-failed 一起使用")
            if args.retry_failed:
                retry_failed(store, state, agenda_time_limit=args.agenda_time_limit, model_timeout=args.model_timeout,
                             max_stage_calls=args.max_stage_calls, max_context_chars=args.max_context_chars)
            return drive(store, state, args.non_interactive)
        case "respond":
            content = json.loads(args.content_file.read_text(encoding="utf-8-sig")) if args.content_file else None
            decision = respond(store, state, args.action, args.actor, args.note, args.version, issue_id=args.issue,
                               artifact_id=args.artifact_id, revision=args.revision, decision_id=args.decision, content=content)
            export(store.load(state.run_id), out_dir(state), store)
            print(f"已记录 {decision.decision_id} · {state.stage}")
        case "show":
            from .core_human import gate

            print(json_text(run_summary(state) | {"actions": actions(state), "change_requests": review_change_requests(state),
                                                 "gate": gate(state) if is_core(state) else None}))
        case "history":
            for event in store.events(state.run_id):
                data = event["data"]
                label = " · ".join(str(data[key]) for key in ("agenda_id", "utterance_id", "to", "agent", "outcome")
                                   if key in data)
                print(f"{event['revision']:03} {local_time(event['at'])} {event['stage']} {event['kind']} {label}")
        case "snapshot":
            print(json_text(store.load(state.run_id, args.revision)))
        case "replay":
            for event in store.events(state.run_id):
                data, kind = event["data"], event["kind"]
                if kind == "utterance" and (not args.agenda or data["agenda_item"] == args.agenda):
                    print(local_time(data["at"]), end=" ")
                    live(kind, data)
                if kind == "human_decision" and (not args.agenda or (data.get("subject_id") or data["target"]) == args.agenda):
                    print(f"{local_time(data['at'])}  [{data['decision_id']}] {data['actor']} "
                          f"{data['action']} · {data['note']}")
        case "compare":
            proposals = {item.version: item for item in state.proposals}
            if {args.from_version, args.to_version} - proposals.keys():
                raise LookupError("指定的方案版本不存在")
            before, after = (proposals[v] for v in (args.from_version, args.to_version))
            lines = difflib.unified_diff(
                json_text(before).splitlines(), json_text(after).splitlines(),
                fromfile=before.proposal_id, tofile=after.proposal_id, lineterm="")
            print("\n".join(lines))
        case "trace":
            if not state.specs:
                raise LookupError("当前流程尚未生成需求规格")
            version = args.version if args.version is not None else state.specs[-1].version
            spec = next((spec for spec in state.specs if spec.version == version), None)
            if spec is None:
                raise LookupError(f"没有需求版本 {version}")
            result = lookup(spec, args.identifier)
            if not result["rows"] and not result["remediations"]:
                raise LookupError(f"此版本找不到编号 {args.identifier}")
            print(json_text(result))
        case "export":
            directory = args.directory or out_dir(state)
            export(state, directory, store)
            print(directory.resolve())
        case "metrics":
            print(json_text(metrics(state)))
    return 0


def main(argv=None) -> int:
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure is not None:
                reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        return _run(args)
    except KeyboardInterrupt:
        print("\n已中断。用 runs 查看流程编号，再用 resume 从快照继续。", file=sys.stderr)
        return 130
    except ValidationError as exc:
        print("输入校验失败 " + validation_message(exc), file=sys.stderr)
        return 2
    except yaml.YAMLError:
        print("配置文件不是有效的 YAML。", file=sys.stderr)
        return 2
    except (EOFError, LookupError, OSError, ValueError, ConcurrentUpdate) as exc:
        print(str(exc) or "没有收到输入。", file=sys.stderr)
        return 2
