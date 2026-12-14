"""Task outcomes use creation cohorts. Work and costs use actual event times."""

from collections import defaultdict
from math import fsum

from .schemas import BusinessEvent, MetricKey, MetricRecord, UnitCosts

Bucket = tuple[str, str]
ALL = ("ALL", "ALL")


def _groups(events: list[BusinessEvent]) -> dict[Bucket, list[BusinessEvent]]:
    groups = defaultdict(list)
    groups[ALL] = []
    for event in events:
        t, category = event.time_bucket, event.business_category
        for key in dict.fromkeys([ALL, (t, "ALL"), ("ALL", category), (t, category)]):
            groups[key].append(event)
    return groups


def _labor(events: list[BusinessEvent]) -> float:
    return fsum(e.work_minutes for e in events if e.actor_type == "human")


def _cost(events: list[BusinessEvent]) -> tuple[float | None, str | None]:
    if not events:
        return None, "缺少业务事件，无法计算运营成本"
    missing = []
    if any(
        e.human_cost is None
        and (
            e.event_type in ("human_processed", "review_completed")
            or (e.actor_type == "human" and (e.human_ops or e.work_minutes))
        )
        for e in events
    ):
        missing.append("人工单价")
    if any(
        e.ai_cost is None
        and (e.event_type == "ai_processed" or (e.actor_type == "ai" and e.work_minutes))
        for e in events
    ):
        missing.append("AI 单价")
    if missing:
        return None, "缺少" + "、".join(missing) + "，无法计算运营成本"
    return fsum(c for e in events for c in (e.human_cost, e.ai_cost) if c is not None), None


def compute_run_metrics(
    events: list[BusinessEvent],
    *,
    unit_costs: UnitCosts,
    baseline_events: list[BusinessEvent] | None = None,
    is_baseline: bool = False,
) -> list[MetricRecord]:
    groups = _groups(events)
    baseline = groups if is_baseline else _groups(baseline_events or [])
    completed = {e.task_id: e for e in events if e.event_type == "task_completed"}
    return [
        metric
        for bucket, rows in groups.items()
        for metric in _bucket_metrics(
            bucket, rows, completed, _labor(baseline.get(bucket, [])), unit_costs.currency
        )
    ]


def _bucket_metrics(
    bucket: Bucket,
    rows: list[BusinessEvent],
    completed: dict[str, BusinessEvent],
    denominator: float,
    currency: str,
) -> list[MetricRecord]:
    records = []

    def record(
        key: MetricKey, value: float | None, unit: str, n: int, basis: str, reason: str | None
    ):
        records.append(
            MetricRecord(
                metric_key=key,
                time_bucket=bucket[0],
                business_category=bucket[1],
                value=value,
                unit=unit,
                sample_count=n,
                calculation_basis=basis,
                missing_reason=reason if value is None else None,
            )
        )

    # Match across bucket boundaries, once per task, so late finishes do
    # not disappear or inflate the resolution rate of a later cohort.
    created = {e.task_id: e.timestamp_minutes for e in rows if e.event_type == "task_created"}
    done = [
        completed[k]
        for k, start in created.items()
        if k in completed and completed[k].timestamp_minutes >= start
    ]
    durations = [end.timestamp_minutes - created[end.task_id] for end in done]
    resolved = sum(end.outcome in ("resolved", None) for end in done)
    record(
        "response_time_minutes",
        fsum(durations) / len(done) if done else None,
        "minutes",
        len(done),
        "按创建时间归组，取办结时间减创建时间的均值",
        "缺少已办结任务事件，无法计算响应时长",
    )
    record(
        "resolution_rate",
        resolved / len(created) if created else None,
        "ratio",
        len(created),
        "按创建时间归组，已解决任务数 / 创建任务数",
        "有效任务分母为 0，无法计算解决率",
    )
    humans = [e for e in rows if e.actor_type == "human"]
    record(
        "human_operations",
        sum(e.human_ops for e in humans) if rows else None,
        "ops",
        len(humans),
        "切片内人工事件的操作次数之和",
        "缺少业务事件，无法统计人工操作量",
    )
    record(
        "relative_human_load",
        _labor(rows) / denominator if rows and denominator > 0 else None,
        "ratio",
        len(humans),
        "切片人工工作分钟数 / 基线同切片人工工作分钟数",
        "缺少有效基线人工负荷分母，无法计算相对负荷",
    )
    cost, reason = _cost(rows)
    record(
        "operating_cost",
        cost,
        currency,
        len(rows),
        "切片内人工成本与 AI 调用成本之和，不含排队等待",
        reason,
    )
    return records
