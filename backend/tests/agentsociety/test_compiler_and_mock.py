import json
from statistics import mean

import pytest
from app.integrations.agentsociety.base import resolve_run_dir
from app.integrations.agentsociety.compiler import compile_simulation_config
from app.integrations.agentsociety.mock_adapter import MockSimulationAdapter
from app.modules.zpj_contracts import ConflictError, ValidationError

from . import scenario


@pytest.mark.parametrize(
    ("obj", "field", "value"),
    [
        ("plan", "status", "draft"),
        ("plan", "project_id", "other"),
        ("model", "project_id", "other"),
        ("plan", "model_version_id", "wrong"),
    ],
)
def test_compile_rejects_incompatible_plans(obj, field, value):
    request = scenario()
    setattr(getattr(request, obj), field, value)
    with pytest.raises(ConflictError) as caught:
        compile_simulation_config(request)
    assert caught.value.status_code == 409
    assert caught.value.body.code == "plan_version_mismatch"


def test_compilation_is_an_independent_snapshot():
    request = scenario("C")
    request.snapshot.extra_conditions["holiday"] = [1, 2]
    compiled = compile_simulation_config(request)
    assert compiled.roles == {"support": 2, "finance": 4}
    assert request.model.capacities["finance"] == 1
    assert compiled.plan_version_id == "C" and compiled.model_version_id == "refund-v1"
    assert compiled.allocations[0]["ai_share"] == 0.8
    assert compiled.review_rules[0]["reviewer_role_id"] == "finance"
    request.snapshot.extra_conditions["holiday"].append(3)
    request.snapshot.workloads[0].count = 0
    assert compiled.extra_conditions["holiday"] == [1, 2]
    assert compiled.workloads[0].count == 80


@pytest.mark.parametrize("bad", ["../escape", "a..b", ".", "", " ", "a/b", "a\\b", "a\x00b"])
def test_invalid_identifiers(tmp_path, bad):
    for index in range(3):
        ids = ["p", "e", "r"]
        ids[index] = bad
        with pytest.raises(ValidationError) as caught:
            resolve_run_dir(tmp_path, *ids)
        assert caught.value.status_code == 422


def test_symlinks_do_not_escape_or_alias_other_runs(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()
    assert resolve_run_dir(root, "p", "e", "r") == root / "p/e/r"
    (root / "p").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValidationError):
        resolve_run_dir(root, "p", "e", "r")
    target = root / "target"
    target.write_text("keep")
    (root / "events.jsonl").symlink_to(target)
    with pytest.raises(ValidationError):
        MockSimulationAdapter().submit(scenario(), root)
    assert target.read_text() == "keep"


def simulate(request, directory):
    adapter = MockSimulationAdapter()
    submission = adapter.submit(request, directory)
    status = adapter.get_status(submission)
    assert status.status == "completed" and status.started_at <= status.finished_at
    events = adapter.read_events(submission)
    assert status.step_count == len(events)
    return events


def test_deterministic_replay(tmp_path):
    request = scenario("B")
    events = simulate(request, tmp_path / "one")
    assert simulate(request, tmp_path / "two") == events
    assert (tmp_path / "one/events.jsonl").read_bytes() == (
        tmp_path / "two/events.jsonl"
    ).read_bytes()
    assert json.loads((tmp_path / "one/compiled_config.json").read_text())["seed"] == 42
    assert events != simulate(scenario("B", seed=43), tmp_path / "three")
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert len({e.event_id for e in events}) == len(events)
    assert [e.timestamp_minutes for e in events] == sorted(e.timestamp_minutes for e in events)
    created = {e.task_id: e.timestamp_minutes for e in events if e.event_type == "task_created"}
    assert len(created) == 80 and all(0 <= t < 120 for t in created.values())
    for event in events:
        assert event.time_bucket == f"H{int(event.timestamp_minutes // 60):02d}"
        if event.event_type == "task_completed":
            assert (
                event.metadata["total_duration_minutes"]
                == event.timestamp_minutes - created[event.task_id]
            )


def test_review_queues_are_sensitive_to_scope_and_capacity(tmp_path):
    runs = {label: simulate(scenario(label), tmp_path / label) for label in "ABC"}
    limited = scenario("B")
    limited.plan.config.review_rules[0].trigger = "ai_handled"
    runs["limited"] = simulate(limited, tmp_path / "limited")

    def values(label, kind):
        return [e for e in runs[label] if e.event_type == kind]

    assert values("A", "task_created") != []
    assert all(
        [e.timestamp_minutes for e in values(label, "task_created")]
        == [e.timestamp_minutes for e in values("A", "task_created")]
        for label in runs
    )
    assert not values("A", "review_completed")
    assert len(values("limited", "review_completed")) == len(values("B", "ai_processed")) == 66
    assert len(values("B", "review_completed")) == len(values("C", "review_completed")) == 80
    waits = {
        k: mean(e.wait_minutes for e in values(k, "review_completed"))
        for k in ("B", "C", "limited")
    }
    assert waits["B"] > waits["limited"] > waits["C"]
    assert waits["C"] < 0.1 * waits["B"]
    assert len(values("B", "rework_triggered")) == len(values("C", "handoff_to_human")) == 8


def test_rework_and_free_ai_override(tmp_path):
    request = scenario("B")
    item = request.snapshot.workloads[0]
    item.count = 1
    item.ai_error_rate = 1
    allocation = request.plan.config.task_allocations[0]
    allocation.handler_type = "ai"
    allocation.ai_unit_cost = 0
    request.plan.config.review_rules[0].trigger = item.business_category
    events = simulate(request, tmp_path)
    assert [e.event_type for e in events] == [
        "task_created",
        "ai_processed",
        "rework_triggered",
        "handoff_to_human",
        "human_processed",
        "review_queued",
        "review_completed",
        "task_completed",
    ]
    assert events[1].ai_cost == 0 and events[4].human_cost == 8 and events[6].human_cost == 5
    assert events[-1].metadata["total_duration_minutes"] == pytest.approx(14)


def test_no_fallback_when_explicit_role_has_no_capacity(tmp_path):
    request = scenario()
    request.snapshot.workloads[0].count = 1
    request.plan.config.role_capacities["support"] = 0
    events = simulate(request, tmp_path)
    assert events[-1].event_type == "task_failed" and events[-1].outcome == "failed"
    request.plan.config.task_allocations.clear()
    fallback = simulate(request, tmp_path / "other")
    assert fallback[1].actor_role_id == "finance"


@pytest.mark.parametrize("mode", ["plan", "run", "note"])
def test_injected_failure_does_not_offer_a_replay(tmp_path, mode):
    req = scenario()
    req.plan.config.notes["mock_force_fail"] = mode == "note"
    adapter = MockSimulationAdapter(
        fail_plan_ids={"A"} if mode == "plan" else set(),
        fail_run_ids={"run-A"} if mode == "run" else set(),
    )
    submission = adapter.submit(req, tmp_path)
    report = adapter.get_status(submission)
    assert report.status == "failed" and report.failure_reason
    assert report.replay_path is None and not (tmp_path / "events.jsonl").exists()
    assert adapter.read_events(submission) == []


def test_short_job_reaches_review_before_earlier_slow_job(tmp_path):
    # The first arrival spends 20 minutes at a different station. A one-pass
    # simulation that reserves all stages at arrival would reverse this order.
    request = scenario("B", seed=1)
    request.snapshot.horizon_minutes = 1
    slow = request.snapshot.workloads[0]
    slow.count = 1
    slow.base_human_minutes = 20
    request.plan.config.task_allocations[0].handler_type = "human"
    request.plan.config.task_allocations[0].ai_share = 0
    request.snapshot.workloads.append(slow.model_copy(update={"base_human_minutes": 1}))
    events = simulate(request, tmp_path)
    assert [e.task_id for e in events if e.event_type == "task_created"] == ["task-1", "task-2"]
    reviews = [e for e in events if e.event_type == "review_completed"]
    assert [e.task_id for e in reviews] == ["task-2", "task-1"]
    assert all(e.wait_minutes == 0 for e in reviews)


def test_optional_rule_does_not_consume_capacity(tmp_path):
    request = scenario("B")
    request.plan.config.review_rules[0].required = False
    assert not any(e.event_type.startswith("review_") for e in simulate(request, tmp_path))
