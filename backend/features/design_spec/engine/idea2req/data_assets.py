"""Infer, resolve, and carry runtime data assets for the idea stage."""
from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from .inputs import digest, load_input, save_input, safe_name
from .schemas import (
    DataAsset, DataChoice, DataNeed, DataNeedDraft, FlowState, HumanDecision, InputReference,
)

REQUIREMENT_LABEL = re.compile(
    r"^\s*(?:名称|项目|背景|目标|用户|痛点|场景|范围|约束|干系人|验收|优先级|接口|上线|部署)\s*[:：]"
)
DELIMITERS = ("\t", "|", ",")
NECESSITY_LABELS = {"required": "核心场景必需", "optional": "可选", "runtime": "运行时数据", "uncertain": "需要确认"}
STATUS_LABELS = {
    "pending": "待处理", "provided": "已提供真实数据", "generated": "已生成示例数据",
    "skipped": "暂不提供", "not_needed": "无需导入",
}


def input_text(rows: Sequence[dict]) -> str:
    return "\n".join(str(row.get("text", "")) for row in rows if isinstance(row, dict))


def input_lines(rows: Sequence[dict]) -> list[str]:
    return [line.strip() for line in input_text(rows).splitlines() if line.strip()]


def looks_like_data(ref: InputReference, rows: Sequence[dict]) -> bool:
    """Detect obvious record-oriented text without requiring the user to pick a category.

    The idea model still decides whether the data is actually needed. This check only
    prevents a structured file from being treated as requirement evidence.
    """
    suffix = Path(ref.name).suffix.lower()
    if suffix in {".csv", ".tsv", ".json"}:
        return True
    if suffix != ".txt":
        return False
    lines = input_lines(rows)
    if len(lines) < 2 or any(REQUIREMENT_LABEL.match(line) for line in lines):
        return False
    if any(line.startswith("#") for line in lines) or max(map(len, lines)) > 240:
        return False
    for delimiter in DELIMITERS:
        counts = [line.count(delimiter) for line in lines]
        used = [count for count in counts if count]
        if len(used) >= max(2, int(len(lines) * 0.8)) and len(set(used)) <= 2:
            return True
    return False


def data_input_ids(state: FlowState) -> set[str]:
    return {asset.input_id for asset in state.data_assets}


def next_asset_id(state: FlowState) -> str:
    maximum = 0
    for asset in state.data_assets:
        match = re.fullmatch(r"DA-(\d+)", asset.asset_id)
        if match:
            maximum = max(maximum, int(match.group(1)))
    return f"DA-{maximum + 1:03}"


def next_need_id(needs: Sequence[DataNeed]) -> str:
    maximum = 0
    for need in needs:
        match = re.fullmatch(r"DN-(\d+)", need.need_id)
        if match:
            maximum = max(maximum, int(match.group(1)))
    return f"DN-{maximum + 1:03}"


def _add_input(state: FlowState, ref: InputReference) -> None:
    if all(item.input_id != ref.input_id for item in state.inputs):
        state.inputs.append(ref)


def asset_from_input(
    state: FlowState, ref: InputReference, rows: Sequence[dict], *, origin: Literal["user", "generated"],
    need_id: str | None = None,
    fields: Sequence[str] = (),
) -> DataAsset:
    lines = input_lines(rows)
    asset = DataAsset(
        asset_id=next_asset_id(state), input_id=ref.input_id, name=ref.name, origin=origin, need_id=need_id,
        fields=list(fields), rows=max(1, len(lines)), sample=lines[:5], sha256=ref.sha256,
    )
    state.data_assets.append(asset)
    _add_input(state, ref)
    return asset


def detect_initial_data(root: Path, state: FlowState) -> list[DataAsset]:
    """Classify content-oriented uploads as data assets before document extraction."""
    if state.brief is not None:
        return []
    known = data_input_ids(state)
    created: list[DataAsset] = []
    for key in state.document_ids:
        if key in known:
            continue
        ref, rows = load_input(root, key)
        if ref.source != "document" or not looks_like_data(ref, rows):
            continue
        created.append(asset_from_input(state, ref, rows, origin="user"))
    return created


def data_input_context(state: FlowState) -> list[dict]:
    return [
        {
            "asset_id": asset.asset_id,
            "name": asset.name,
            "origin": asset.origin,
            "need_id": asset.need_id,
            "fields": asset.fields,
            "rows": asset.rows,
            "sample": asset.sample[:3],
        }
        for asset in state.data_assets
    ]


def data_need_context(state: FlowState) -> list[dict]:
    return [need.model_dump(mode="json") for need in state.data_needs]


def data_need_lines(state: FlowState) -> list[str]:
    lines = []
    for need in state.data_needs:
        fields = "、".join(need.fields) if need.fields else "待确认"
        lines.append(
            f"{need.name}（{NECESSITY_LABELS.get(need.necessity, need.necessity)}，"
            f"{STATUS_LABELS.get(need.status, need.status)}）；字段：{fields}；用途：{need.purpose}"
        )
    return lines


def _field_list(need: DataNeed) -> list[str]:
    return list(dict.fromkeys(field.strip() for field in need.fields if field.strip()))


def validate_sample_rows(rows: list[dict[str, str]], need: DataNeed) -> list[dict[str, str]]:
    fields = _field_list(need)
    if not fields:
        raise ValueError(f"数据需求“{need.name}”还没有可生成示例数据的字段")
    if not rows:
        raise ValueError(f"数据需求“{need.name}”的示例数据为空")
    if len(rows) > 20:
        raise ValueError(f"数据需求“{need.name}”的示例数据超过 20 条")
    normalised = []
    for index, row in enumerate(rows, 1):
        if set(row) != set(fields) or any(not str(value).strip() for value in row.values()):
            raise ValueError(f"数据需求“{need.name}”第 {index} 条示例数据必须恰好包含字段：{'、'.join(fields)}")
        normalised.append({field: str(row[field]).strip() for field in fields})
    return normalised


def save_generated_asset(root: Path, state: FlowState, need: DataNeed, rows: list[dict[str, str]],
                         decision_id: str | None = None) -> DataAsset:
    fields = _field_list(need)
    normalised = validate_sample_rows(rows, need)
    content = json.dumps({"fields": fields, "rows": normalised, "source": "generated_example"},
                         ensure_ascii=False, indent=2)
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", need.name).strip(" .") or "data"
    name = safe_name(f"{safe[:80]}-示例数据.json")
    payload = content.encode("utf-8")
    input_rows = [{"location": f"第 {n} 行", "text": line} for n, line in enumerate(content.splitlines(), 1)]
    ref = save_input(root, name, "data", len(payload), digest(payload), input_rows,
                     characters=len(content), risks=[])
    asset = asset_from_input(state, ref, input_rows, origin="generated", need_id=need.need_id, fields=fields)
    asset.rows = len(normalised)
    asset.sample = [json.dumps(row, ensure_ascii=False) for row in normalised[:3]]
    return asset


def _normalise_name(name: str) -> str:
    return re.sub(r"[\s，。、；;,.!?！？:：()（）\[\]【】\"'“”‘’]+", "", name).casefold()


def _bind(asset: DataAsset, need: DataNeed) -> DataNeed:
    if asset.need_id not in (None, need.need_id):
        return need
    asset.need_id = need.need_id
    if not asset.fields:
        asset.fields = _field_list(need)
    return need.model_copy(update={"status": "provided", "asset_id": asset.asset_id,
                                   "provided_file": asset.name})


def _find_asset(assets: Sequence[DataAsset], name: str | None) -> DataAsset | None:
    if not name:
        return None
    needle = name.strip().casefold()
    return next((asset for asset in assets if asset.name.strip().casefold() == needle), None)


def merge_data_needs(draft: Sequence[DataNeedDraft], previous: Sequence[DataNeed],
                     assets: Sequence[DataAsset], choices: Sequence[DataChoice]) -> list[DataNeed]:
    """Keep stable need ids, preserve resolved decisions, and bind provided files."""
    merged = [item.model_copy(deep=True) for item in previous]
    by_name = {_normalise_name(item.name): item for item in merged}
    for candidate in draft:
        key = _normalise_name(candidate.name)
        if not key:
            continue
        current = by_name.get(key)
        if current is None:
            current = DataNeed(need_id=next_need_id(merged), **candidate.model_dump())
            merged.append(current)
            by_name[key] = current
            continue
        if current.status == "pending":
            current.purpose = candidate.purpose
            current.fields = list(candidate.fields) if candidate.fields else current.fields
            current.necessity = candidate.necessity
            current.evidence = candidate.evidence or current.evidence
            current.provided_file = candidate.provided_file or current.provided_file
        elif not current.provided_file and candidate.provided_file:
            current.provided_file = candidate.provided_file

    for need in merged:
        if need.status != "pending" or need.asset_id:
            continue
        asset = _find_asset(assets, need.provided_file)
        if asset is not None:
            merged[merged.index(need)] = _bind(asset, need)
            continue

    pending = [need for need in merged if need.status == "pending" and not need.asset_id
               and need.necessity in {"required", "uncertain"}]
    unbound = [asset for asset in assets if asset.need_id is None]
    if len(pending) == 1 and len(unbound) == 1:
        index = merged.index(pending[0])
        merged[index] = _bind(unbound[0], pending[0])

    latest = {choice.need_id: choice for choice in choices}
    statuses = {"provide": "provided", "generate": "generated", "skip": "skipped",
                "not_needed": "not_needed"}
    for index, need in enumerate(merged):
        choice = latest.get(need.need_id)
        asset = next((item for item in assets if item.need_id == need.need_id), None)
        if choice is not None:
            merged[index] = need.model_copy(update={
                "status": statuses[choice.action],
                "asset_id": asset.asset_id if asset else need.asset_id,
                "provided_file": asset.name if asset else need.provided_file,
            })
        elif need.status == "pending" and need.necessity == "runtime":
            merged[index] = need.model_copy(update={"status": "not_needed"})
    return merged


def pending_required(needs: Sequence[DataNeed]) -> list[DataNeed]:
    return [need for need in needs if need.status == "pending" and need.necessity in {"required", "uncertain"}]


def record_data_choices(state: FlowState, record: HumanDecision, choices: list[dict] | None,
                        root: Path) -> None:
    if choices in (None, []):
        return
    if not isinstance(choices, list):
        raise ValueError("数据选择格式不正确")
    needs = {need.need_id for need in state.data_needs}
    if not needs:
        raise ValueError("当前没有可处理的数据需求")
    seen: set[str] = set()
    for item in choices:
        if not isinstance(item, dict):
            raise ValueError("数据选择格式不正确")
        need_id = item.get("need_id")
        action = item.get("action")
        input_id = item.get("input_id")
        if not isinstance(need_id, str) or need_id not in needs or need_id in seen:
            raise ValueError("数据选择引用了未知或重复的数据需求")
        if action not in {"provide", "generate", "skip", "not_needed"}:
            raise ValueError("数据选择动作不正确")
        if action == "provide":
            if not isinstance(input_id, str) or not input_id:
                raise ValueError("上传数据时必须提供有效的文件编号")
            ref, _ = load_input(root, input_id)
            if ref.source != "document":
                raise ValueError("只能使用上传的文档作为数据文件")
        elif input_id not in (None, ""):
            raise ValueError("只有上传真实数据时才需要文件编号")
        state.data_choices.append(DataChoice(
            need_id=need_id, action=action, input_id=input_id if action == "provide" else None,
            decision_id=record.decision_id,
        ))
        seen.add(need_id)


def mark_pending_as_skipped(state: FlowState) -> None:
    if not state.data_needs:
        return
    required = {need.need_id for need in pending_required(state.data_needs)}
    state.data_needs = [
        need.model_copy(update={"status": "skipped"}) if need.need_id in required else need
        for need in state.data_needs
    ]


def load_asset_content(root: Path, asset: DataAsset) -> str:
    _, rows = load_input(root, asset.input_id)
    return input_text(rows)
