"""Bucket canonical business events, including work drained after arrivals stop."""

from bisect import bisect_left
from collections import Counter
from typing import Literal

from pydantic import Field, JsonValue, NonNegativeFloat

from ..zpj_contracts import Schema
from .replay import ReplayUnavailable, execution_receipt, iter_run_events
from .schemas import ExecutionInfo


class TimelineAudit(ExecutionInfo):
    scheduler: Literal["local", "sdk_batch", "mock"] | None = None
    actors: int | None = Field(default=None, ge=0, strict=True)
    elapsed_seconds: NonNegativeFloat | None = Field(default=None, allow_inf_nan=False)


class TimelineRole(Schema):
    id: str
    name: str
    capacity: int | None
    is_ai: bool


class TimelineNode(Schema):
    waiting_queue: int = 0
    in_progress: int = 0
    completed_total: int = 0
    handoff_total: int = 0


class TimelineFlow(Schema):
    source: str
    target: str
    count: int


class TimelineTotals(Schema):
    completed_tasks: int = 0
    avg_response_minutes: float | None = None
    cumulative_review_wait: float = 0
    human_ops: int = 0
    ai_handled: int = 0
    handoff_count: int = 0


class TimelineEvent(Schema):
    timestamp_minutes: float
    task_id: str
    task_type: str
    event_type: str
    stage: str
    actor_role_id: str | None
    wait_minutes: float
    work_minutes: float
    outcome: str | None


class TimelineFrame(Schema):
    index: int
    start_minute: float
    end_minute: float
    label: str
    node_states: dict[str, TimelineNode]
    edge_flows: list[TimelineFlow]
    cumulative_metrics: TimelineTotals
    recent_events: list[TimelineEvent]


class Timeline(Schema):
    run_id: str
    plan_title: str
    horizon_minutes: float
    execution: TimelineAudit | None
    roles: list[TimelineRole]
    frames: list[TimelineFrame]
    workflow: dict[str, JsonValue] | None = None


def clock(minutes):
    h, m = divmod(round(minutes), 60)
    return f"{h:02}:{m:02}"


def read_audit(project, run, count) -> TimelineAudit | None:
    receipt = execution_receipt(project, run)
    if not receipt:
        return None
    if receipt["engine"] == "mock":
        return TimelineAudit(engine="mock", scheduler="mock", events=count)
    try:
        audit = TimelineAudit.model_validate(
            {k: receipt[k] for k in TimelineAudit.model_fields if k in receipt}
        )
    except ValueError:
        return None
    if count != audit.events:
        raise ReplayUnavailable("回放与执行记录的事件数不符")
    return audit


def build_timeline(project, run, plan, model, horizon, buckets) -> Timeline:
    # First pass bounds the axis without retaining the full event stream.
    count = 0
    for event in iter_run_events(project, run):
        count += 1
        horizon = max(horizon, event.timestamp_minutes)
    if not count:
        raise ReplayUnavailable("回放没有事件")
    audit = read_audit(project, run, count)

    ends = [horizon * (i + 1) / buckets for i in range(buckets)]
    ends[-1] = horizon
    # Deltas at queue entry, work start and finish. Adjacent frames share no events.
    deltas = [Counter() for _ in ends]
    flows = [Counter() for _ in ends]
    recent = [[] for _ in ends]
    # Only event cards are sampled. Keep the response compact at 60 buckets.
    limit = min(12, 180 // buckets)
    arrivals = {}
    last = {}
    names = {r["id"]: r.get("name") or r["id"] for r in model.roles}
    staff = model.capacities | plan.config.get("role_capacities", {})
    roles = {}
    ai = "@ai"
    while ai in staff:
        ai += "_"

    seen = 0
    for e in iter_run_events(project, run):
        seen += 1
        task, kind, t = e.task_id, e.event_type, e.timestamp_minutes
        i = bisect_left(ends, t)
        if i >= buckets:
            raise ReplayUnavailable("回放读取期间发生变化")
        sample = recent[i]
        sample.append(TimelineEvent.model_validate(e, from_attributes=True))
        if len(sample) > limit:
            sample.pop(0)
        delta = deltas[i]
        delta["human_ops"] += e.human_ops
        if kind == "task_created":
            arrivals[task] = t
            last[task] = ("entry", t)
            continue
        if task not in arrivals or t < last[task][1]:
            raise ReplayUnavailable("事件缺少来单或时序异常")
        source, entered = last[task]
        if kind in ("ai_processed", "human_processed", "review_completed"):
            role = ai if kind == "ai_processed" else e.actor_role_id
            if not role:
                raise ReplayUnavailable("处理事件缺少岗位")
            if role not in roles:
                roles[role] = TimelineRole(
                    id=role,
                    name="AI 预审服务" if role == ai else names.get(role, role),
                    capacity=None if role == ai else staff.get(role),
                    is_ai=role == ai,
                )
            # The runner stamps processing events at finish. For human work
            # the preceding processing end (or arrival) is the queue entry.
            queued = bisect_left(ends, entered)
            start = bisect_left(ends, min(t, entered + e.wait_minutes))
            target = "role:" + role
            flows[queued][source, target] += 1
            deltas[queued][role, "waiting_queue"] += 1
            deltas[start][role, "waiting_queue"] -= 1
            deltas[start][role, "in_progress"] += 1
            delta[role, "in_progress"] -= 1
            delta[role, "completed_total"] += 1
            last[task] = (target, t)
            if kind == "ai_processed":
                delta["ai_handled"] += 1
            if kind == "review_completed":
                delta["cumulative_review_wait"] += e.wait_minutes
        elif kind == "handoff_to_human":
            delta["handoff_count"] += 1
            delta[ai, "handoff_total"] += 1
        elif kind in ("task_completed", "task_failed"):
            if kind == "task_completed":
                flows[i][source, "exit"] += 1
                delta["completed_tasks"] += 1
                delta["duration"] += t - arrivals[task]
            del last[task], arrivals[task]
    if seen != count:
        raise ReplayUnavailable("回放读取期间发生变化")
    if arrivals:
        raise ReplayUnavailable("回放缺少结束事件")
    frames = fold_frames(ends, deltas, roles, flows, recent)
    return Timeline(
        run_id=run.id,
        plan_title=plan.title,
        horizon_minutes=horizon,
        execution=audit,
        roles=list(roles.values()),
        frames=frames,
    )


def fold_frames(ends, deltas, roles, flows, recent) -> list[TimelineFrame]:
    frames = []
    total = Counter()
    start = 0
    for i, end in enumerate(ends):
        total.update(deltas[i])
        done = total["completed_tasks"]
        frames.append(
            TimelineFrame(
                index=i,
                start_minute=start,
                end_minute=end,
                label=f"第 {i + 1} 时段 · {clock(start)}–{clock(end)}",
                node_states={
                    r: TimelineNode(
                        **{k: total[r, k] for k in TimelineNode.model_fields}
                    )
                    for r in roles
                },
                edge_flows=[
                    TimelineFlow(source=a, target=b, count=n)
                    for (a, b), n in flows[i].items()
                ],
                cumulative_metrics=TimelineTotals(
                    completed_tasks=done,
                    avg_response_minutes=total["duration"] / done if done else None,
                    cumulative_review_wait=total["cumulative_review_wait"],
                    human_ops=total["human_ops"],
                    ai_handled=total["ai_handled"],
                    handoff_count=total["handoff_count"],
                ),
                recent_events=recent[i],
            )
        )
        start = end
    return frames
