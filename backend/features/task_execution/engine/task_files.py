"""File ownership and verified handoffs for M5 coding tasks."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
from pathlib import PureWindowsPath
import re

from .agent_workspace import WorkspaceError, iter_run_artifacts
from .task_executor import ExecutorError


def snapshot(workspace):
    files = {}
    for path in iter_run_artifacts(workspace.root):
        with path.open("rb") as stream:
            files[path.relative_to(workspace.root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return files


def _filename(label):
    token = label.strip().split(" ", 1)[0].strip("`").replace("\\", "/")
    if token.startswith("./"):
        token = token[2:]
    if re.fullmatch(r"[\w./-]+\.[a-zA-Z0-9]{1,10}", token):
        return token.casefold()
    return ""


def _matches(path, filename):
    return path.casefold() == filename or (
        "/" not in filename and PureWindowsPath(path).name.casefold() == filename
    )


def _modules(labels):
    return {match.group().casefold() for label in labels
            if (match := re.match(r"[a-zA-Z][\w]*[-_][a-zA-Z0-9_-]+(?=\s|\.|$)", label))}


def _shared(path, required, modules):
    return (any(_matches(path, name) for name in required)
            or PureWindowsPath(path).stem.casefold() in modules)


class TaskFiles:
    def __init__(self, plan, task_id, m5, context, workspace):
        self.before = snapshot(workspace)
        self.readonly = set()
        self.reserved = set()
        self.modules = set()
        self.inputs = []
        labels = m5.get("deliverables") or []
        self.required = {name for label in labels if (name := _filename(label))}
        own_modules = _modules(labels)
        for other in plan.get("tasks") or []:
            if other.get("task_id") == task_id:
                continue
            outputs = other.get("deliverables") or []
            self.modules.update(_modules(outputs) - own_modules)
            self.reserved.update(name for label in outputs
                                 if (name := _filename(label)) and name not in self.required)

        upstream = context.get("upstream_results") or {}
        completed = context.get("completed_files") or {}
        self.violations = set()
        self.workspace = workspace
        for path, (source, digest) in completed.items():
            if not _shared(path, self.required, own_modules):
                self.readonly.add(path.casefold())
            if self.before.get(path) != digest:
                raise ExecutorError(f"交接失败：{source} 的已验收文件 {path} 缺失或内容变化，请核对运行记录。")

        for edge in m5.get("handoffs") or []:
            source = edge["source_task_id"]
            result = upstream.get(source) or {}
            label = edge.get("predecessor_deliverable") or ""
            target = edge.get("successor_input") or ""
            if result.get("verified") is not True:
                raise ExecutorError(f"交接失败：{source} 尚未通过验收，无法提供 {label}。")
            manifest = result.get("file_manifest") or {}
            paths = list(manifest) if "file_manifest" in result else result.get("artifacts") or []
            filename = _filename(label)
            if filename:
                paths = [path for path in paths if _matches(path, filename)]
            if label and not paths:
                raise ExecutorError(f"交接失败：{source} 未提供 {label} 的实际文件。")
            for path in paths:
                expected = completed[path][1] if path in completed else manifest.get(path)
                if path not in self.before or (expected and self.before[path] != expected):
                    raise ExecutorError(f"交接失败：{source} 的 {path} 缺失或内容变化。")
                if not _shared(path, self.required, own_modules):
                    self.readonly.add(path.casefold())
            self.inputs.append(f"{source}：{label} → {target}，文件：{', '.join(paths)}")

    def declared_paths(self, files):
        return {path for path in files if any(_matches(path, name) for name in self.required)}

    @contextmanager
    def protect_command(self):
        backup = {path: self.workspace.resolve(path).read_bytes()
                  for path in self.before if self.protected(path)}
        try:
            yield
        finally:
            for path, original in backup.items():
                target = self.workspace.resolve(path)
                if not target.is_file() or target.read_bytes() != original:
                    self.violations.add(f"命令越界修改 {path}，已恢复")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(original)
        if self.violations:
            raise WorkspaceError("；".join(sorted(self.violations)))

    def protected(self, path):
        return (path.casefold() in self.readonly
                or PureWindowsPath(path).stem.casefold() in self.modules
                or any(_matches(path, name) for name in self.reserved))

    def check(self, after):
        errors = list(self.violations)
        for path in self.before.keys() | after.keys():
            if self.before.get(path) != after.get(path) and self.protected(path):
                errors.append(f"越界修改其他任务文件 {path}")
        for name in self.required:
            if not any(_matches(path, name) for path in after):
                errors.append(f"缺少约定交付文件 {name}")
        return sorted(errors)
