import pytest
from app.integrations.agentsociety.metrics import compute_run_metrics
from app.integrations.agentsociety.schemas import BusinessEvent, MetricRecord, UnitCosts
from pydantic import ValidationError


def event(seq, minute, task, category, kind, actor="system", **kwargs):
    return BusinessEvent(
        event_id=str(seq),
        seq=seq,
        timestamp_minutes=minute,
        time_bucket=f"H{minute // 60:02d}",
        task_id=task,
        task_type="退款",
        business_category=category,
        stage="受理",
        event_type=kind,
        actor_type=actor,
        **kwargs,
    )


@pytest.fixture
def events():
    return [
        event(1, 0, "1", "X", "task_created"),
        event(
            2, 5, "1", "X", "human_processed", "human", human_cost=5, human_ops=1, work_minutes=5
        ),
        event(3, 5, "1", "X", "task_completed", outcome="resolved"),
        event(4, 10, "2", "Y", "task_created"),
        event(5, 11, "2", "Y", "ai_processed", "ai", ai_cost=0.5, work_minutes=1),
        event(6, 11, "2", "Y", "task_failed", outcome="failed"),
        event(7, 60, "3", "X", "task_created"),
        event(
            8,
            75,
            "3",
            "X",
            "review_completed",
            "human",
            human_cost=10,
            human_ops=1,
            work_minutes=10,
            wait_minutes=5,
        ),
        event(9, 75, "3", "X", "task_completed", outcome="resolved"),
    ]


def summary(events, **kwargs):
    return {
        r.metric_key: r
        for r in compute_run_metrics(events, unit_costs=UnitCosts(), **kwargs)
        if r.time_bucket == r.business_category == "ALL"
    }


def test_hand_calculated_buckets(events):
    baseline = [e.model_copy(update={"work_minutes": 2 * e.work_minutes}) for e in events]
    metrics = compute_run_metrics(
        events, unit_costs=UnitCosts(currency="USD"), baseline_events=baseline
    )
    expected = {
        ("ALL", "ALL"): (10, 2 / 3, 2, 0.5, 15.5),
        ("ALL", "X"): (10, 1, 2, 0.5, 15),
        ("ALL", "Y"): (None, 0, 0, None, 0.5),
        ("H00", "ALL"): (5, 0.5, 1, 0.5, 5.5),
        ("H01", "ALL"): (15, 1, 1, 0.5, 10),
        ("H00", "X"): (5, 1, 1, 0.5, 5),
        ("H00", "Y"): (None, 0, 0, None, 0.5),
        ("H01", "X"): (15, 1, 1, 0.5, 10),
    }
    assert len(metrics) == len(expected) * 5
    for key, values in expected.items():
        rows = [r for r in metrics if (r.time_bucket, r.business_category) == key]
        assert tuple(r.value for r in rows) == values
        assert [r.unit for r in rows] == ["minutes", "ratio", "ops", "ratio", "USD"]
        assert all(
            r.calculation_basis and (r.missing_reason is None) == (r.value is not None)
            for r in rows
        )
    overall = summary(events, is_baseline=True)
    assert overall["relative_human_load"].value == 1
    assert overall["response_time_minutes"].sample_count == 2
    assert overall["resolution_rate"].sample_count == 3


def test_cross_bucket_completion_uses_creation_cohort():
    events = [
        event(1, 59, "1", "X", "task_created"),
        event(2, 62, "1", "X", "task_completed", outcome="resolved"),
    ]
    rows = compute_run_metrics(events, unit_costs=UnitCosts())
    assert [
        r.value
        for r in rows
        if r.metric_key == "response_time_minutes" and r.business_category == "ALL"
    ] == [3, 3, None]
    assert [
        r.value for r in rows if r.metric_key == "resolution_rate" and r.business_category == "ALL"
    ] == [1, 1, None]


def test_empty_replay_has_five_missing_reasons():
    rows = compute_run_metrics([], unit_costs=UnitCosts())
    assert len(rows) == 5 and all(
        r.value is None and r.missing_reason.strip() and r.sample_count == 0 for r in rows
    )
    assert [r.missing_reason for r in rows][:4] == [
        "缺少已办结任务事件，无法计算响应时长",
        "有效任务分母为 0，无法计算解决率",
        "缺少业务事件，无法统计人工操作量",
        "缺少有效基线人工负荷分母，无法计算相对负荷",
    ]


@pytest.mark.parametrize(
    ("index", "field", "reason"),
    [
        (1, "human_cost", "人工单价"),
        (4, "ai_cost", "AI 单价"),
        (7, "human_cost", "人工单价"),
    ],
)
def test_incomplete_cost_is_not_a_partial_sum(events, index, field, reason):
    setattr(events[index], field, None)
    row = summary(events)["operating_cost"]
    assert row.value is None and reason in row.missing_reason


def test_real_zero_is_distinct_from_missing(events):
    for e in events:
        if e.ai_cost is not None:
            e.ai_cost = 0
        if e.human_cost is not None:
            e.human_cost = 0
    assert summary(events)["operating_cost"].value == 0
    ai_only = events[3:6]
    for baseline in [None, [], ai_only]:
        row = summary(events, baseline_events=baseline)["relative_human_load"]
        assert row.value is None and "基线" in row.missing_reason
    assert summary(ai_only, is_baseline=True)["relative_human_load"].value is None
    assert summary(ai_only, baseline_events=events)["relative_human_load"].value == 0


@pytest.mark.parametrize(("value", "reason"), [(None, None), (None, "  "), (0, "缺失"), (1, "")])
def test_metric_invariants(value, reason):
    with pytest.raises(ValidationError):
        MetricRecord(
            metric_key="human_operations",
            time_bucket="ALL",
            business_category="ALL",
            value=value,
            unit="ops",
            sample_count=1,
            calculation_basis="求和",
            missing_reason=reason,
        )
