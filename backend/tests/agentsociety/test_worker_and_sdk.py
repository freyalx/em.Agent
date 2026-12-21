import json
from concurrent.futures import Future
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from app.integrations.agentsociety import sdk_adapter
from app.integrations.agentsociety.mock_adapter import MockSimulationAdapter
from app.integrations.agentsociety.schemas import EngineStatusReport
from app.integrations.agentsociety.sdk_adapter import (
    AgentSocietySDKAdapter,
    extract_business_events_from_rows,
    map_pid_json_to_status,
)
from app.modules.zpj_contracts import ValidationError
from app.workers.runner import SimulationWorker, aggregate_experiment_status

from . import scenario


class MemoryStore:
    def __init__(self):
        self.running = {}
        self.completed = {}
        self.failed = {}
        self.metrics = {}
        self.history = []

    def mark_run_running(self, run_id, engine_run_id, run_dir, started_at):
        self.running[run_id] = (engine_run_id, run_dir, started_at)

    def mark_run_completed(self, run_id, replay_path, step_failures, finished_at):
        self.completed[run_id] = (replay_path, step_failures, finished_at)

    def mark_run_failed(self, run_id, failure_reason, finished_at):
        self.failed[run_id] = (failure_reason, finished_at)

    def save_run_metrics(self, run_id, metrics):
        self.metrics[run_id] = metrics

    def update_experiment_status(self, experiment_id, status, finished_at):
        self.history.append((experiment_id, status, finished_at))

    def overall(self, label):
        return {
            m.metric_key: m
            for m in self.metrics[f"run-{label}"]
            if m.time_bucket == m.business_category == "ALL"
        }


@pytest.fixture
def store():
    return MemoryStore()


@pytest.fixture
def worker(tmp_path, store):
    instance = SimulationWorker(MockSimulationAdapter(), store, tmp_path)
    try:
        yield instance
    finally:
        instance.shutdown()


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        (["running", "failed"], "running"),
        (["queued", "queued"], "queued"),
        (["queued", "completed"], "running"),
        (["queued", "failed"], "running"),
        (["completed", "completed"], "completed"),
        (["failed", "failed"], "failed"),
        (["completed", "failed"], "partial_failed"),
    ],
)
def test_aggregate(states, expected):
    assert aggregate_experiment_status(states) == expected


def test_publish_before_next_submission(worker, store, monkeypatch):
    seen = []
    submit = worker.adapter.submit

    def observe(request, directory):
        seen.append((list(store.completed), list(store.metrics), store.history[-1][1]))
        return submit(request, directory)

    monkeypatch.setattr(worker.adapter, "submit", observe)
    result = worker.execute_experiment_sync("exp", [scenario(k) for k in "BCA"])
    assert result.status == "completed"
    assert seen == [
        ([], [], "running"),
        (["run-A"], ["run-A"], "running"),
        (["run-A", "run-B"], ["run-A", "run-B"], "running"),
    ]


@pytest.mark.parametrize("background", [False, True])
def test_three_plan_execution(worker, store, background):
    requests = [scenario(label) for label in "BCA"]
    if background:
        future = worker.submit_experiment_async("exp", requests)
        assert isinstance(future, Future)
        result = future.result(timeout=5)
    else:
        result = worker.execute_experiment_sync("exp", requests)
    assert result.status == "completed" and not result.failure_reasons
    assert list(store.running) == ["run-A", "run-B", "run-C"]
    assert store.history == [("exp", "running", None), ("exp", "completed", result.finished_at)]
    assert result.finished_at.tzinfo is not None
    for label, values in {
        "A": (104.91703955, 1, 80, 1, 640),
        "B": (144.84059319, 1, 102, 0.9, 609),
        "C": (9.65888370, 1, 102, 0.9, 609),
    }.items():
        metrics = store.overall(label)
        assert [r.value for r in metrics.values()] == pytest.approx(values)
        assert Path(store.completed[f"run-{label}"][0]).is_file()


def test_async_snapshots_inputs_and_does_not_block(worker, store, monkeypatch):
    gate = Event()
    original = worker.adapter.submit

    def blocked(request, run_dir):
        assert gate.wait(timeout=3)
        return original(request, run_dir)

    monkeypatch.setattr(worker.adapter, "submit", blocked)
    request = scenario()
    future = worker.submit_experiment_async("exp", [request])
    try:
        assert not future.done()
        request.snapshot.workloads[0].count = 0
    finally:
        gate.set()
    assert future.result(timeout=5).status == "completed"
    assert store.overall("A")["human_operations"].value == 80


@pytest.mark.parametrize(
    ("failed", "expected"),
    [
        ("B", "partial_failed"),
        ("A", "partial_failed"),
        ("ABC", "failed"),
    ],
)
def test_failures_are_isolated(worker, store, failed, expected):
    worker.adapter = MockSimulationAdapter(fail_plan_ids=set(failed))
    result = worker.execute_experiment_sync("exp", [scenario(label) for label in "ABC"])
    assert result.status == expected == store.history[-1][1]
    assert set(result.failure_reasons) == set(store.failed) == {f"run-{k}" for k in failed}
    assert all("故障注入" in reason for reason in result.failure_reasons.values())
    assert (
        set(store.metrics) == set(store.completed) == {f"run-{k}" for k in set("ABC") - set(failed)}
    )
    for label in set("ABC") - set(failed):
        metrics = store.overall(label)
        relative = metrics.pop("relative_human_load")
        assert all(record.value is not None for record in metrics.values())
        if "A" in failed:
            assert relative.value is None and "基线" in relative.missing_reason
        else:
            assert relative.value is not None


def test_compiler_exception_is_isolated(worker, store):
    broken = scenario("B")
    broken.plan.status = "draft"
    result = worker.execute_experiment_sync("exp", [broken, scenario("C")])
    assert result.status == "partial_failed"
    assert "定版" in result.failure_reasons["run-B"]
    assert store.overall("C")["relative_human_load"].value is None


@pytest.mark.parametrize("missing", ["human_hourly_cost", "default_ai_unit_cost"])
def test_mock_cost_missing_from_snapshot(worker, store, missing):
    request = scenario("B")
    setattr(request.snapshot.unit_costs, missing, None)
    worker.execute_experiment_sync("exp", [request])
    cost = store.overall("B")["operating_cost"]
    assert cost.value is None and "单价" in cost.missing_reason


def test_timeout_and_step_failures(worker, store, monkeypatch):
    def status(sub):
        return EngineStatusReport(
            engine_run_id=sub.engine_run_id,
            run_dir=sub.run_dir,
            status="running" if sub.run_id == "run-A" else "completed",
            step_failures=["s2"],
        )

    worker.timeout_seconds = 0
    monkeypatch.setattr(worker.adapter, "get_status", status)
    result = worker.execute_experiment_sync("exp", [scenario(), scenario("B")])
    assert result.status == "partial_failed" and "超时" in result.failure_reasons["run-A"]
    assert store.completed["run-B"][1] == ["s2"]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("running", "running"),
        ("completed", "completed"),
        ("completed_with_errors", "completed"),
        ("failed", "failed"),
    ],
)
def test_pid_json(tmp_path, source, expected):
    payload = {
        "pid": 23,
        "experiment_id": "run-B",
        "status": source,
        "step_count": 10,
        "simulation_time": "2026-01-01T00:10:00+00:00",
        "start_time": "2026-01-01T00:00:00+00:00",
    }
    if source == "failed":
        payload["error"] = "引擎中止"
    if source == "completed_with_errors":
        payload["step_failures"] = ["s1", "s5"]
    report = map_pid_json_to_status(payload, tmp_path)
    assert report.status == expected and report.engine_run_id == "run-B"
    assert report.started_at.tzinfo and report.step_count == 10
    if source == "failed":
        assert report.failure_reason == "引擎中止"
    if source == "completed_with_errors":
        assert report.step_failures == ["s1", "s5"]
        payload["step_failures"] = 2
        assert map_pid_json_to_status(payload, tmp_path).step_failures == ["2"]


def test_replay_requires_explicit_business_fields(tmp_path):
    rows = [{"step": 5, "agent_id": 1, "lng": 118, "lat": 32}, {"event_type": "task_created"}]
    assert extract_business_events_from_rows(rows) == []
    adapter = MockSimulationAdapter()
    event = adapter.read_events(adapter.submit(scenario(), tmp_path))[0]
    assert extract_business_events_from_rows(rows + [event.model_dump() | {"step": 2}]) == [event]
    assert extract_business_events_from_rows([{"business_event": event.model_dump()}]) == [event]


def test_missing_sdk_still_writes_compilation(tmp_path, monkeypatch):
    monkeypatch.setattr(sdk_adapter, "find_spec", lambda name: None)
    with pytest.raises(ValidationError) as caught:
        AgentSocietySDKAdapter().submit(scenario(), tmp_path)
    assert caught.value.body.code == "sdk_unavailable" and "agentsociety" in str(caught.value)
    init = json.loads((tmp_path / "init_config.json").read_text())
    steps = json.loads((tmp_path / "steps.yaml").read_text())
    assert init["roles"]["support"] == 2 and init["seed"] == 42
    assert steps["steps"] == [{"type": "run", "num_steps": 120, "tick": 60}]


def test_sdk_cli_boundary_without_real_engine(worker, store, monkeypatch):
    monkeypatch.setattr(sdk_adapter, "find_spec", lambda name: True)

    def cli(args, *, timeout, check):
        assert args[1:3] == ["-m", "agentsociety2.society.cli"]
        directory = Path(args[args.index("--run-dir") + 1])
        (directory / "pid.json").write_text(
            json.dumps(
                {
                    "status": "completed_with_errors",
                    "step_failures": ["agent 1"],
                }
            )
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(sdk_adapter.subprocess, "run", cli)
    worker.adapter = AgentSocietySDKAdapter(lambda cfg: {"agents": [{}], "env_modules": [{}]})
    result = worker.execute_experiment_sync("exp", [scenario()])
    assert result.status == "completed" and store.completed["run-A"][1] == ["agent 1"]
    assert all(m.value is None and m.missing_reason for m in store.overall("A").values())


def test_reject_mixed_conditions_before_store_writes(worker, store):
    with pytest.raises(ValidationError):
        worker.execute_experiment_sync("exp", [scenario(), scenario("C", seed=99)])
    with pytest.raises(ValidationError):
        worker.execute_experiment_sync("exp", [scenario(), scenario()])
    with pytest.raises(ValidationError):
        worker.execute_experiment_sync("other", [scenario()])
    assert not store.history and not store.running


def test_metric_store_failure_does_not_supply_baseline(worker, store, monkeypatch):
    save = store.save_run_metrics

    def fail_a(run_id, metrics):
        if run_id == "run-A":
            raise RuntimeError("基线指标保存失败")
        save(run_id, metrics)

    monkeypatch.setattr(store, "save_run_metrics", fail_a)
    result = worker.execute_experiment_sync("exp", [scenario(), scenario("C")])
    assert result.status == "partial_failed"
    assert result.failure_reasons["run-A"] == "基线指标保存失败"
    assert store.overall("C")["relative_human_load"].value is None


def test_poll_until_terminal(worker, store, monkeypatch):
    states = iter(["queued", "running", "completed"])

    def poll(sub):
        return EngineStatusReport(
            engine_run_id=sub.engine_run_id,
            run_dir=sub.run_dir,
            status=next(states),
        )

    worker.poll_interval = 0
    monkeypatch.setattr(worker.adapter, "get_status", poll)
    monkeypatch.setattr(worker.adapter, "read_events", lambda _: [])
    assert worker.execute_experiment_sync("exp", [scenario()]).status == "completed"
    assert all(row.value is None for row in store.overall("A").values())


def test_unconfigured_sdk_never_starts_external_process(tmp_path, monkeypatch):
    monkeypatch.setattr(sdk_adapter, "find_spec", lambda name: True)
    monkeypatch.setattr(
        sdk_adapter.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected CLI call")
    )
    with pytest.raises(ValidationError) as caught:
        AgentSocietySDKAdapter().submit(scenario(), tmp_path)
    assert caught.value.body.code == "sdk_binding_missing"


def test_timeout_preserves_incurred_cost_and_work(worker, store):
    request = scenario()
    request.snapshot.extra_conditions["task_timeout_minutes"] = 7
    result = worker.execute_experiment_sync("exp", [request])
    assert result.status == "completed"
    metrics = store.overall("A")
    assert metrics["resolution_rate"].value == 0
    assert metrics["response_time_minutes"].value is None
    assert metrics["operating_cost"].value == 640
    assert metrics["human_operations"].value == 80


def test_failed_run_store_error_is_reported_without_stopping_siblings(worker, store, monkeypatch):
    def broken(*args):
        raise OSError("store")

    monkeypatch.setattr(store, "mark_run_failed", broken)
    worker.adapter = MockSimulationAdapter(fail_plan_ids={"A"})
    result = worker.execute_experiment_sync("exp", [scenario(), scenario("C")])
    assert result.status == "partial_failed"
    assert "失败状态未保存" in result.failure_reasons["run-A"]
    assert store.overall("C")["human_operations"].value == 102


def test_sdk_reuse_rejected_before_overwrite(tmp_path):
    (tmp_path / "pid.json").write_text("{}")
    init_path = tmp_path / "init_config.json"
    init_path.write_text("original")
    with pytest.raises(ValidationError) as caught:
        AgentSocietySDKAdapter().submit(scenario(), tmp_path)
    assert caught.value.body.code == "sdk_run_exists"
    assert init_path.read_text() == "original"


def test_replay_reader_filters_datasets_and_closes(tmp_path, monkeypatch):
    import sys

    mock = MockSimulationAdapter()
    submission = mock.submit(scenario(), tmp_path)
    expected = mock.read_events(submission)[0]
    (tmp_path / "replay").mkdir()
    closed = []

    class Reader:
        def __init__(self, directory):
            assert directory == tmp_path / "replay"

        def load_dataset_catalog(self):
            return [
                {"columns": [{"column_name": "lng"}]},
                {"columns": [{"column_name": "event_type"}]},
            ]

        def fetch_dataset_rows(self, dataset):
            assert dataset["columns"][0]["column_name"] == "event_type"
            return {"rows": [expected.model_dump()]}

        def close(self):
            closed.append(True)

    monkeypatch.setitem(
        sys.modules, "agentsociety2.storage.replay_reader", SimpleNamespace(ReplayReader=Reader)
    )
    assert AgentSocietySDKAdapter().read_events(submission) == [expected]
    assert closed == [True]


def test_blocking_adapter_publishes_running_before_execution(worker, store, monkeypatch):
    original = worker.adapter.submit

    def submit(request, run_dir):
        engine_id, directory, started = store.running[request.run_id]
        assert engine_id == "mock-run-A" and Path(directory) == run_dir
        assert started.tzinfo is not None
        return original(request, run_dir)

    monkeypatch.setattr(worker.adapter, "submit", submit)
    assert worker.execute_experiment_sync("exp", [scenario()]).status == "completed"
