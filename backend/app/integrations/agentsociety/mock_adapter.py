"""Seeded arrival stream with a chronological agenda and per-role FIFO queues."""

import heapq
import math
import random
from collections.abc import Iterator
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

from app.modules.plans.schemas import ReviewRule, TaskAllocation
from app.modules.zpj_contracts import ValidationError

from .base import artifact
from .compiler import compile_simulation_config
from .schemas import (
    BusinessEvent,
    CompiledSimulationConfig,
    EngineStatusReport,
    EngineSubmission,
    EventType,
    SimulationRunRequest,
    TaskWorkloadItem,
)


class _Simulation:
    def __init__(self, config: CompiledSimulationConfig):
        self.config = config
        if config.extra_conditions.get("role_calendars") or config.extra_conditions.get("intake_delay_minutes"):
            raise ValidationError(message="分时排班需要 AgentSociety，测试引擎不支持")
        # Optional end-to-end SLA, distinct from the arrival horizon.
        timeout = config.extra_conditions.get("task_timeout_minutes")
        if timeout is not None and (
            type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0
        ):
            raise ValidationError(message="task_timeout_minutes 必须为有限正数")
        self.timeout = timeout
        self.allocations = {
            row["task_type"]: TaskAllocation.model_validate(row) for row in config.allocations
        }
        self.reviews = [
            ReviewRule.model_validate(row) for row in config.review_rules if row["required"]
        ]
        # At most one workstation per task can be occupied concurrently.
        tasks = sum(item.count for item in config.workloads)
        self.pools = {role: [0.0] * min(capacity, tasks) for role, capacity in config.roles.items()}
        self.default_role = next((role for role, pool in self.pools.items() if pool), None)

    def _human_work(self, role: str, now: float, minutes: float) -> tuple[float, dict]:
        pool = self.pools[role]
        start = max(now, pool[0])
        end = start + minutes
        heapq.heapreplace(pool, end)
        hourly = self.config.unit_costs.human_hourly_cost
        return end, {
            "actor_type": "human",
            "actor_role_id": role,
            "wait_minutes": start - now,
            "work_minutes": minutes,
            "human_ops": 1,
            "human_cost": None if hourly is None else minutes / 60 * hourly,
        }

    def _task(
        self,
        item: TaskWorkloadItem,
        arrival: float,
        route_draw: float,
        error_draw: float,
    ) -> Iterator[tuple[float, EventType, dict]]:
        """Suspend at each event so a future review cannot reserve a worker early."""
        now = arrival
        yield now, "task_created", {"outcome": "pending"}
        allocation = self.allocations.get(item.task_type)
        role = (allocation.role_id if allocation else None) or self.default_role
        ai = allocation is not None and (
            allocation.handler_type == "ai"
            or (allocation.handler_type == "hybrid" and route_draw < allocation.ai_share)
        )
        rework = ai and error_draw < item.ai_error_rate
        if ai and allocation is not None:
            now += item.base_ai_minutes
            cost = allocation.ai_unit_cost
            if cost is None:
                cost = self.config.unit_costs.default_ai_unit_cost
            yield (
                now,
                "ai_processed",
                {
                    "actor_type": "ai",
                    "work_minutes": item.base_ai_minutes,
                    "ai_cost": cost,
                    "outcome": "rework" if rework else "pending",
                },
            )
            if rework:
                yield now, "rework_triggered", {"outcome": "rework"}
                yield now, "handoff_to_human", {"outcome": "escalated", "actor_role_id": role}
        if not ai or rework:
            if not role or not self.pools.get(role):
                yield (
                    now,
                    "task_failed",
                    {"outcome": "failed", "metadata": {"reason": "无可用人工岗位"}},
                )
                return
            now, work = self._human_work(role, now, item.base_human_minutes)
            yield now, "human_processed", work
        for rule in self.reviews:
            if rule.trigger not in ("all", item.task_type, item.business_category) and not (
                ai and rule.trigger in ("ai_handled", f"ai_task:{item.task_type}")
            ):
                continue
            reviewer = rule.reviewer_role_id
            yield now, "review_queued", {"actor_role_id": reviewer, "metadata": {"rule": rule.name}}
            if not self.pools.get(reviewer):
                yield (
                    now,
                    "task_failed",
                    {"outcome": "failed", "metadata": {"reason": "无可用审核岗位"}},
                )
                return
            now, work = self._human_work(reviewer, now, item.review_minutes)
            yield now, "review_completed", work | {"metadata": {"rule": rule.name}}
        duration = now - arrival
        if self.timeout is not None and duration > self.timeout:
            yield (
                now,
                "task_failed",
                {
                    "outcome": "failed",
                    "metadata": {"reason": "任务超时", "total_duration_minutes": duration},
                },
            )
        else:
            yield (
                now,
                "task_completed",
                {
                    "outcome": "resolved",
                    "metadata": {"total_duration_minutes": duration},
                },
            )

    def events(self) -> Iterator[BusinessEvent]:
        # Horizon bounds arrivals only. Drain outstanding work to measure queue delays.
        rng = random.Random(self.config.seed)
        agenda = []
        tie = count()
        for item in self.config.workloads:
            for _ in range(item.count):
                arrival = rng.random() * self.config.horizon_minutes
                # Always consume both draws, even for human-only plans.
                task = self._task(item, arrival, rng.random(), rng.random())
                task_id = f"task-{len(agenda) + 1}"
                heapq.heappush(agenda, (arrival, next(tie), task_id, item, task, next(task)))

        seq = 0
        while agenda:
            now, _, task_id, item, task, (_, kind, fields) = heapq.heappop(agenda)
            seq += 1
            yield BusinessEvent(
                event_id=f"event-{seq}",
                seq=seq,
                timestamp_minutes=now,
                time_bucket=f"H{int(now // self.config.time_bucket_minutes):02d}",
                task_id=task_id,
                task_type=item.task_type,
                business_category=item.business_category,
                stage=kind.split("_", 1)[0],
                event_type=kind,
                **({"actor_type": "system"} | fields),
            )
            following = next(task, None)
            if following is not None:
                heapq.heappush(agenda, (following[0], next(tie), task_id, item, task, following))


class MockSimulationAdapter:
    name = "mock"

    def __init__(self, fail_plan_ids: set[str] | None = None, fail_run_ids: set[str] | None = None):
        self.fail_plan_ids = frozenset(fail_plan_ids or ())
        self.fail_run_ids = frozenset(fail_run_ids or ())

    @staticmethod
    def engine_run_id_for(run_id: str) -> str:
        return f"mock-{run_id}"

    def submit(self, request: SimulationRunRequest, run_dir: Path) -> EngineSubmission:
        config = compile_simulation_config(request)
        simulation = _Simulation(config)
        run_dir.mkdir(parents=True, exist_ok=True)
        replay = artifact(run_dir, "events.jsonl")
        status_path = artifact(run_dir, "status.json")
        artifact(run_dir, "compiled_config.json").write_text(
            config.model_dump_json(indent=2), encoding="utf-8"
        )
        submission = EngineSubmission(
            engine_run_id=self.engine_run_id_for(request.run_id),
            run_id=request.run_id,
            run_dir=str(run_dir),
            adapter_name=self.name,
        )
        report = EngineStatusReport(
            engine_run_id=submission.engine_run_id,
            status="running",
            run_dir=str(run_dir),
            started_at=datetime.now(UTC),
        )
        status_path.write_text(report.model_dump_json(), encoding="utf-8")
        if (
            request.plan.id in self.fail_plan_ids
            or request.run_id in self.fail_run_ids
            or request.plan.config.notes.get("mock_force_fail")
        ):
            report.status = "failed"
            report.failure_reason = f"Mock 故障注入：方案 {request.plan.id}，运行 {request.run_id}"
        else:
            with replay.open("w", encoding="utf-8") as output:
                for event in simulation.events():
                    output.write(event.model_dump_json() + "\n")
                    report.step_count = event.seq
                    report.simulation_time = event.timestamp_minutes
            report.status = "completed"
            report.replay_path = str(replay)
        report.finished_at = datetime.now(UTC)
        status_path.write_text(report.model_dump_json(), encoding="utf-8")
        return submission

    def get_status(self, submission: EngineSubmission) -> EngineStatusReport:
        return EngineStatusReport.model_validate_json(
            artifact(Path(submission.run_dir), "status.json").read_bytes()
        )

    def read_events(self, submission: EngineSubmission) -> list[BusinessEvent]:
        if self.get_status(submission).status != "completed":
            return []
        with artifact(Path(submission.run_dir), "events.jsonl").open(encoding="utf-8") as replay:
            return [BusinessEvent.model_validate_json(line) for line in replay]
