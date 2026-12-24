"""Aggregate one replay in a single pass. Full-shift pricing requires an unfiltered run."""

from collections import defaultdict
from dataclasses import dataclass, field

from app.integrations.agentsociety.schemas import BusinessEvent, UnitCosts

from .models import Run
from .replay import ReplayUnavailable, iter_run_events
from .schemas import ComparisonQuery, StaffingEstimate, StageWorkloadItem


@dataclass
class _Stage:
    count: int = 0
    samples: int = 0
    maximum: float = 0
    waiting_task: str | None = None
    wait: float = 0
    work: float = 0
    ops: int = 0
    roles: set[str] = field(default_factory=set)

    def add(self, event: BusinessEvent) -> None:
        self.count += 1
        # A queue entry and its completion describe one wait, not two.
        self.samples += event.event_type != "review_queued"
        self.wait += event.wait_minutes
        if event.wait_minutes > self.maximum:
            self.maximum = event.wait_minutes
            self.waiting_task = event.task_id
        self.work += event.work_minutes
        self.ops += event.human_ops
        if event.actor_role_id:
            self.roles.add(event.actor_role_id)

    def item(self, stage: str) -> StageWorkloadItem:
        return StageWorkloadItem(
            stage=stage,
            event_count=self.count,
            total_wait_minutes=self.wait,
            avg_wait_minutes=self.wait / self.samples if self.samples else 0,
            total_work_minutes=self.work,
            human_ops=self.ops,
            actor_roles=sorted(self.roles),
            longest_wait_task_id=self.waiting_task,
            longest_wait_minutes=self.maximum,
        )


@dataclass
class ShiftWorkload:
    horizon: int
    human_minutes: float = 0
    after_hours: float = 0
    ai_charge: float | None = 0

    def add(self, event: BusinessEvent) -> None:
        if event.actor_type == "human":
            self.human_minutes += event.work_minutes
            # Processing events are stamped at completion. Count only the
            # portion after the boundary, never the time spent in a queue.
            self.after_hours += min(
                event.work_minutes, max(0, event.timestamp_minutes - self.horizon)
            )
        if event.event_type == "ai_processed" and self.ai_charge is not None:
            self.ai_charge = (
                None if event.ai_cost is None else self.ai_charge + event.ai_cost
            )

    def estimate(
        self, people: int, prices: UnitCosts, scheduled: int | None = None
    ) -> StaffingEstimate:
        if scheduled is None:
            scheduled = people * self.horizon
        rate = prices.human_hourly_cost
        payroll = None if rate is None else scheduled * rate / 60
        total = (
            None
            if payroll is None or self.ai_charge is None
            else payroll + self.ai_charge
        )
        return StaffingEstimate(
            people=people,
            scheduled_minutes=scheduled,
            human_minutes=round(self.human_minutes, 6),
            after_hours_minutes=round(self.after_hours, 6),
            shift_payroll=None if payroll is None else round(payroll, 2),
            ai_charge=None if self.ai_charge is None else round(self.ai_charge, 2),
            shift_budget=None if total is None else round(total, 2),
            currency=prices.currency,
        )


def summarize_stages(
    project_id: str,
    run: Run,
    query: ComparisonQuery,
    staffing: ShiftWorkload | None = None,
) -> tuple[list[StageWorkloadItem], str | None]:
    stages = defaultdict(_Stage)
    try:
        for event in iter_run_events(project_id, run):
            if query.time_bucket not in (None, "ALL", event.time_bucket):
                continue
            if query.business_category not in (None, "ALL", event.business_category):
                continue
            stages[event.stage].add(event)
            if staffing is not None:
                staffing.add(event)
    except ReplayUnavailable as exc:
        return [], str(exc)
    if not stages:
        return [], "当前筛选范围内没有业务事件"
    return [stages[key].item(key) for key in sorted(stages)], None
