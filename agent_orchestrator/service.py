"""编排服务门面（OrchestrationService）。

这是模块对外的唯一主入口，把 LLM 智能层、对账层、DAG、HEFT 调度器、
阶段划分与质量指标串成完整流程，对应工业界调度服务（Scheduler Service）
的对外 API 形态。

两种运行模式：
- ``ALGORITHMIC`` ：纯确定性算法，零外部依赖，结果可复现；
- ``LLM_ASSISTED``：LLM 产出偏好，确定性引擎校验修复并用 HEFT 优化。

无论哪种模式，输出结构完全一致，且都保证可执行、可解释、可审计。
"""

from __future__ import annotations

import logging
import time
from enum import Enum

from .dag import DAG
from .llm import LLMHints, LLMOrchestrator
from .models import (
    AgentProfile,
    DependencyEdge,
    EdgeKind,
    OrchestrationPlan,
    ParallelGroup,
    SchedulingPolicy,
    TaskSpec,
)
from .metrics import compute_metrics
from .ports import LLMPort, OrchestrationConfig
from .ranks import schedule_analysis
from .reconciliation import reconcile
from .scheduler import Scheduler
from .stages import build_parallel_groups, build_stages

LOGGER = logging.getLogger(__name__)


class OrchestrationMode(str, Enum):
    """编排运行模式。"""

    ALGORITHMIC = "algorithmic"
    LLM_ASSISTED = "llm_assisted"


class OrchestrationService:
    """模块主门面：线程安全的无状态服务（配置在构造时固定）。"""

    def __init__(
        self,
        config: OrchestrationConfig | None = None,
        llm_port: LLMPort | None = None,
    ) -> None:
        self.config = config or OrchestrationConfig()
        self.llm_port = llm_port

    # ------------------------------------------------------------------
    def with_llm(self, llm_port: LLMPort) -> "OrchestrationService":
        """返回一个注入新 LLM 端口的服务副本（不改变当前实例）。"""
        return OrchestrationService(self.config, llm_port)

    # ------------------------------------------------------------------
    def orchestrate(
        self,
        requirement: str,
        tasks: list[TaskSpec],
        agents: list[AgentProfile],
        *,
        mode: OrchestrationMode | None = None,
        policy: SchedulingPolicy = SchedulingPolicy.HEFT,
    ) -> OrchestrationPlan:
        started = time.perf_counter()
        self._validate(tasks, agents)

        resolved_mode = mode or (
            OrchestrationMode.LLM_ASSISTED if self.llm_port
            else OrchestrationMode.ALGORITHMIC
        )

        # ---- 1. LLM 智能层（可选）
        hints: LLMHints | None = None
        llm_degraded = False
        if resolved_mode == OrchestrationMode.LLM_ASSISTED and self.llm_port:
            hints = LLMOrchestrator(self.llm_port).plan(
                requirement, tasks, agents
            )
            if not hints.preferred_agents and not hints.edges:
                llm_degraded = True

        # ---- 2. 对账修复，得到干净输入
        reconciled = reconcile(hints, tasks, agents)
        warnings = list(reconciled.warnings)
        if llm_degraded:
            warnings.append(
                f"LLM 经过 {hints.attempts} 次尝试仍未返回有效编排，"
                "已自动降级为确定性 HEFT 算法编排。"
            )

        # ---- 3. 构建 DAG（已无环），可选传递规约
        edges = reconciled.edges
        if self.config.reduce_edges:
            reduced_dag = DAG([t.id for t in tasks], edges)
            reduced = reduced_dag.transitive_reduction()
            if len(reduced) < len(edges):
                edges = reduced
        dag = DAG([t.id for t in tasks], edges)

        # ---- 4. HEFT 确定性调度
        scheduling = Scheduler(self.config).run(
            tasks, agents, dag, policy,
            preferences=reconciled.preferences,
        )
        warnings.extend(scheduling.warnings)

        # ---- 5. 阶段与并行分组
        task_map = {task.id: task for task in tasks}
        stages = build_stages(
            dag, task_map,
            name_prefix=self.config.stage_name_prefix,
        )
        parallel_groups = self._merge_parallel_groups(
            build_parallel_groups(stages),
            reconciled.parallel_groups,
            dag,
        )

        # ---- 6. 组装依赖边并标记关键路径
        dep_edges = self._build_edges(
            dag, reconciled.edge_kinds, scheduling.critical_path
        )

        # ---- 7. 质量指标
        metrics = compute_metrics(
            scheduling, task_map, agents, stages
        )

        # ---- 8. 完整 CPM 进度分析（ES/EF/LS/LF/TF/FF）
        cpm_analysis = schedule_analysis(dag, task_map)
        float_analysis = {
            task_id: {
                "es": item.es, "ef": item.ef,
                "ls": item.ls, "lf": item.lf,
                "tf": item.tf, "ff": item.ff,
                "is_critical": item.is_critical,
            }
            for task_id, item in cpm_analysis.items()
        }

        duration_ms = int((time.perf_counter() - started) * 1000)
        return OrchestrationPlan(
            requirement=requirement,
            policy=policy,
            edges=dep_edges,
            assignments=scheduling.assignments,
            stages=stages,
            parallel_groups=parallel_groups,
            timeline={
                agent_id: timeline.entries
                for agent_id, timeline in scheduling.timelines.items()
            },
            metrics=metrics,
            critical_path=scheduling.critical_path,
            warnings=list(dict.fromkeys(warnings)),
            float_analysis=float_analysis,
            meta={
                "mode": resolved_mode.value,
                "summary": hints.summary if hints else "确定性算法编排（HEFT）",
                "duration_ms": duration_ms,
                "llm_attempts": hints.attempts if hints else 0,
                "schema_version": "orchestrator/1.0",
            },
        )

    # ------------------------------------------------------------------
    @staticmethod
    def _validate(tasks: list[TaskSpec], agents: list[AgentProfile]) -> None:
        if not tasks:
            raise ValueError("任务列表为空，无法编排")
        if not agents:
            raise ValueError("Agent 列表为空，无法编排")
        ids = [task.id for task in tasks]
        if len(set(ids)) != len(ids):
            raise ValueError("任务 ID 存在重复")

    @staticmethod
    def _build_edges(
        dag: DAG,
        edge_kinds: dict[tuple[str, str], EdgeKind],
        critical_path: list[str],
    ) -> list[DependencyEdge]:
        cp_set = set(critical_path)
        edges: list[DependencyEdge] = []
        for source, target in dag.edge_pairs():
            critical = (
                source in cp_set and target in cp_set
                and critical_path.index(target) - critical_path.index(source) == 1
            )
            edges.append(
                DependencyEdge(
                    source=source,
                    target=target,
                    kind=edge_kinds.get((source, target), EdgeKind.DEPENDENCY),
                    critical=critical,
                )
            )
        return edges

    @staticmethod
    def _merge_parallel_groups(
        auto_groups: list[ParallelGroup],
        llm_groups: list[dict],
        dag: DAG,
    ) -> list[ParallelGroup]:
        # LLM 提供的业务命名优先，自动分组仅补充未覆盖的并行关系。
        levels = dag.levels()
        merged: list[ParallelGroup] = []
        seen: set[tuple[str, ...]] = set()

        for item in llm_groups:
            nodes = item.get("nodes") or []
            key = tuple(sorted(nodes))
            if len(key) >= 2 and key not in seen:
                seen.add(key)
                level = min((levels.get(n, 0) for n in nodes), default=0)
                merged.append(
                    ParallelGroup(
                        name=item.get("name", "可并行组"),
                        node_ids=list(nodes),
                        level=level,
                    )
                )

        for group in auto_groups:
            key = tuple(sorted(group.node_ids))
            if key not in seen:
                seen.add(key)
                merged.append(group)

        merged.sort(key=lambda g: (g.level or 0, g.name))
        return merged
