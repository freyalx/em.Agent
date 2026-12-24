import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from app.integrations.agentsociety.local_adapter import LocalSocietyAdapter
from app.integrations.agentsociety.schemas import TaskWorkloadItem
from app.modules.zpj_contracts import ValidationError

from ecosystem_assets import plan_guard


def example(name="customer"):
    return json.loads(
        (Path(plan_guard.__file__).parents[1]/"examples"/(name+".json")).read_text(encoding="utf8")
    )


def test_portable_plan_guard():
    data = example()
    assert plan_guard.check_plan(**data) == {"valid": True, "issues": []}
    data["plan"]["review_rules"] = []
    assert "复核" in plan_guard.check_plan(**data)["issues"][0]
    data = example()
    data["plan"]["role_capacities"] = {"quality": 0}
    assert not plan_guard.check_plan(**data)["valid"]
    assert "仅允许人工" in plan_guard.check_plan(**example("warehouse"))["issues"][0]


@pytest.mark.parametrize("valid", [True, False])
def test_cli_without_platform(valid):
    payload = example("customer" if valid else "warehouse")
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "plan_guard"],
        input=json.dumps(payload),
        cwd=Path(plan_guard.__file__).parent.parent,
        capture_output=True,
        encoding="utf8",
        check=False,
    )
    assert result.returncode == int(not valid)
    assert json.loads(result.stdout)["valid"] is valid


@pytest.mark.parametrize(
    "bad", ["partial", "unordered", "duplicate", "wrong_task", "wrong_volume"]
)
def test_incomplete_replay_is_not_published(tmp_path, bad):
    row = {
        "timestamp_minutes": 2,
        "time_bucket": "H00",
        "task_id": "task-1",
        "task_type": "出库",
        "stage": "task",
        "business_category": "仓储",
        "actor_type": "system",
    }
    rows = [
        {**row, "event_id": "event-1", "seq": 1, "event_type": "task_created"},
        {**row, "event_id": "event-2", "seq": 2, "event_type": "task_completed"},
    ]
    if bad == "partial":
        rows.pop()
    elif bad == "unordered":
        rows[1]["timestamp_minutes"] = 1
    elif bad == "duplicate":
        rows[1]["event_type"] = "task_created"
    elif bad == "wrong_task":
        rows[1]["task_id"] = "task-2"
    (tmp_path / "events.pending").write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf8"
    )
    item = TaskWorkloadItem(
        task_type="出库",
        business_category="仓储",
        count=2 if bad == "wrong_volume" else 1,
        base_human_minutes=3,
        base_ai_minutes=1,
    )
    with pytest.raises(ValidationError):
        LocalSocietyAdapter.publish(tmp_path, [item], len(rows))
    assert not (tmp_path / "events.jsonl").exists()


def test_guard_in_real_workflow():
    pytest.importorskip("openjiuwen")
    from app.integrations.jiuwen import run_workflow

    results = []

    async def check():
        results.append(await plan_guard.as_tool().invoke(example("warehouse")))

    run_workflow(
        "guard_test",
        [
            ("guard", "规则", check),
            ("verify", "检查", lambda: results.append(results[0]["valid"])),
        ],
    )
    assert not results[1]


def test_invalid_proposal_never_becomes_a_card():
    pytest.importorskip("openjiuwen")
    from types import SimpleNamespace

    from app.integrations.jiuwen import assist
    from app.modules.assistant.schemas import Proposal

    data = example()
    reply = SimpleNamespace(context={}, text="")
    facts = dict(
        page=3,
        topic={},
        sources=[],
        model={"content": data["model"]},
        plan={"config": data["plan"]},
    )
    result = assist(
        SimpleNamespace(commit=lambda: None),
        reply,
        facts,
        lambda: Proposal(
            kind="patch_plan_config", value={"review_rules": []}, reason="删掉复核"
        ),
        lambda _: pytest.fail("must not create action"),
    )
    assert result is None and "未通过" in reply.text
    assert facts["rule_check"]["valid"]
    assert len(reply.context["workflow"]["steps"]) == 5


@pytest.mark.skipif(
    not os.getenv("TEST_SOCIETY_PYTHON"),
    reason="separate AgentSociety interpreter required",
)
def test_native_sdk_and_replay(tmp_path):
    from types import SimpleNamespace

    from agentsociety import scenario
    from app.modules.experiments.replay import iter_run_events

    adapter = LocalSocietyAdapter(os.environ["TEST_SOCIETY_PYTHON"])
    waits = []
    for label in ("B", "C"):
        request = scenario(label)
        directory = (
            tmp_path / request.project_id / request.experiment_id / request.run_id
        )
        sub = adapter.submit(request, directory)
        status = adapter.get_status(sub)
        events = adapter.read_events(sub)
        saved = SimpleNamespace(
            id=request.run_id,
            status="completed",
            run_dir=str(directory),
            experiment_id=request.experiment_id,
            replay_path=status.replay_path,
            engine_run_id=sub.engine_run_id,
        )
        assert events == list(iter_run_events(request.project_id, saved))
        from app.modules.experiments.replay import execution_info

        proof = execution_info(request.project_id, saved)
        assert proof.engine == "agentsociety2" and proof.events == len(events)
        assert proof.steps == status.step_count
        assert status.step_count > 1 and (directory / "SOCIETY_STEP.json").exists()
        assert sum(e.event_type == "task_completed" for e in events) == 80
        assert len([e for e in events if e.event_type == "review_completed"]) == 80
        waits.append(sum(e.wait_minutes for e in events if e.stage == "review"))
    assert waits[0] > waits[1] >= 0


def test_guard_rejects_ambiguous_rules():
    d = example("warehouse")
    row = d["plan"]["task_allocations"][0]
    row["task_type"] += " "
    row["ai_share"] = 0.2
    d["plan"]["task_allocations"].append(dict(row))
    errors = plan_guard.check_plan(**d)["issues"]
    assert all(
        any(k in msg for msg in errors) for k in ("仅允许人工", "分工重复", "全量 AI")
    )


def test_empty_plan_patch():
    from app.modules.assistant.actions import validate

    with pytest.raises(ValidationError):
        validate("patch_plan_config", {})


def test_real_engine_failure_does_not_produce_fallback(tmp_path):
    from agentsociety import scenario

    runner = LocalSocietyAdapter(str(tmp_path / "nonexistent-python"))
    job = scenario("B")
    with pytest.raises(ValidationError) as exc:
        runner.submit(job, tmp_path / "missing")
    assert exc.value.body.code == "sdk_unavailable"
    job.plan.config.task_allocations = []
    with pytest.raises(ValidationError) as exc:
        runner.submit(job, tmp_path / "empty")
    assert exc.value.body.code == "missing_allocation"
    assert not list(tmp_path.rglob("events.jsonl"))


def test_source_is_per_run_and_unverified_sources_are_unknown(tmp_path):
    from types import SimpleNamespace

    from app.modules.experiments.replay import execution_info

    directory = tmp_path / "project" / "trial" / "sample"
    directory.mkdir(parents=True)
    events = directory / "events.jsonl"
    events.touch()
    receipt = directory / "execution.json"
    run = SimpleNamespace(
        id="sample",
        status="completed",
        experiment_id="trial",
        run_dir=str(directory),
        replay_path=str(events),
        engine_run_id="sample",
    )
    assert execution_info("project", run) is None
    document = dict(
        engine="agentsociety2", run_id="sample", version="2.9.3", steps=3, events=5
    )
    receipt.write_text(json.dumps(document))
    assert execution_info("project", run).steps == 3
    assert execution_info("different", run) is None
    for changes in [
        {"run_id": "unrelated"},
        {"steps": None},
        {"events": -1},
        {"version": "a\n### bad"},
        {"engine": "custom"},
    ]:
        receipt.write_text(json.dumps(document | changes))
        assert execution_info("project", run) is None
    receipt.write_text("unfinished")
    assert execution_info("project", run) is None
    run.engine_run_id = "mock-sample"
    assert execution_info("project", run).engine == "mock"
    run.status = "failed"
    assert execution_info("project", run) is None
