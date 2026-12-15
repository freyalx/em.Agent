from types import SimpleNamespace

import pytest

from app.modules.assistant.context import selected_comparison
from app.modules.assistant.generation import local_reply
from app.modules.experiments.schemas import ComparisonQuery
from app.modules.experiments.workload import ShiftWorkload
from app.modules.zpj_contracts import ValidationError


def test_shift_does_not_bill_queue_or_hide_missing_price():
    stats = ShiftWorkload(60)
    for end, duration in [(45, 5), (65, 15), (130, 3)]:
        stats.add(
            SimpleNamespace(
                actor_type="human",
                event_type="review_completed",
                timestamp_minutes=end,
                work_minutes=duration,
            )
        )
    stats.add(SimpleNamespace(actor_type="ai", event_type="ai_processed", ai_cost=0.15))
    prices = SimpleNamespace(human_hourly_cost=55, currency="CNY")
    row = stats.estimate(2, prices)
    assert (row.scheduled_minutes, row.human_minutes, row.after_hours_minutes) == (
        120,
        23,
        8,
    )
    assert row.shift_budget == 110.15 and row.shift_payroll == 110
    prices.human_hourly_cost = None
    assert stats.estimate(2, prices).shift_budget is None
    prices.human_hourly_cost = 0
    assert stats.estimate(2, prices).shift_budget == 0.15
    stats.add(SimpleNamespace(actor_type="ai", event_type="ai_processed", ai_cost=None))
    assert stats.estimate(2, prices).shift_budget is None


def test_shift_is_for_whole_experiment_only(db, service, selection, worker):
    detail, requests = service.prepare_experiment(db, "project-a", selection)
    db.commit()
    worker.execute_experiment_sync(detail.id, requests)
    db.expire_all()
    full = service.get_comparison(db, detail.id, ComparisonQuery())
    assert full.stage_distribution and all(
        row.staffing for row in full.stage_distribution
    )
    category = full.available_business_categories[0]
    for q in (
        ComparisonQuery(business_category=category),
        ComparisonQuery(time_bucket=full.available_time_buckets[0]),
    ):
        part = service.get_comparison(db, detail.id, q)
        assert all(row.staffing is None for row in part.stage_distribution)
        context = selected_comparison(part.model_dump(mode="json"), q)
        assert all(row["metrics"] for row in context["summary"])
        assert all(
            m["business_category"] == (q.business_category or "ALL")
            and m["time_bucket"] == (q.time_bucket or "ALL")
            for row in context["summary"]
            for m in row["metrics"]
        )
    with pytest.raises(ValidationError):
        selected_comparison(
            full.model_dump(mode="json"),
            ComparisonQuery(business_category="不存在的任务"),
        )


def test_selected_denominator_and_baseline():
    pytest.importorskip("openjiuwen")
    from app.integrations.jiuwen import evidence_summary

    rows = []
    slices = []
    for key, value in (("A", 0.75), ("B", 1.0)):
        rows.append(
            dict(
                run_id=key,
                plan_title=key,
                is_baseline=key == "A",
                status="completed",
                metrics=[{"sample_count": 66}],
            )
        )
        slices.append(
            dict(
                run_id=key,
                metrics=[
                    dict(
                        metric_key="resolution_rate",
                        unit="ratio",
                        value=value,
                        sample_count=12,
                        business_category="来访",
                        time_bucket="H1",
                    ),
                    dict(
                        metric_key="human_operations",
                        unit="ops",
                        value=23,
                        sample_count=23,
                        business_category="来访",
                        time_bucket="H1",
                    ),
                    dict(
                        metric_key="operating_cost",
                        unit="CNY",
                        value=None,
                        sample_count=52,
                        business_category="来访",
                        time_bucket="H1",
                    ),
                    dict(
                        metric_key="resolution_rate",
                        unit="ratio",
                        value=1,
                        sample_count=54,
                        business_category="例会",
                        time_bucket="H1",
                    ),
                ],
            )
        )
    data = dict(
        summary=rows,
        category_breakdown=slices,
        available_business_categories=["例会", "来访"],
        available_time_buckets=["H1"],
    )
    q = ComparisonQuery(business_category="来访", time_bucket="H1")
    facts = dict(page=4, scope=q.model_dump(), comparison=selected_comparison(data, q))
    summary = evidence_summary(facts)
    assert summary["arrivals_by_run"] == {"A": 12, "B": 12}
    assert summary["changes_from_baseline"]["B"]["resolution_rate"] == {
        "change": 25,
        "unit": "百分点",
    }
    assert "operating_cost" not in summary["changes_from_baseline"]["B"]
    answer, _ = local_reply(facts)
    assert "来访" in answer and answer.count("12 单") == 2 and "66" not in answer
