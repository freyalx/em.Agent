import hashlib
import json
from types import SimpleNamespace

import pytest
from app.algorithms.allocation import COLUMNS, normalize_columns, priorities_for
from app.algorithms.checkpoints import digest
from app.algorithms.policy import classify
from app.core.config import Settings
from app.integrations.llm.client import ModelUnavailable
from app.integrations.llm.meter import task_budget
from app.modules.assistant.team import run_team
from app.modules.experiments.calibration import (
    CalibrationRequest,
    Observation,
    assess,
    check_manual,
    fit,
    link_recheck,
)
from app.modules.modeling.profile import confirmed_denials, policy_terms, skill_terms
from app.modules.zpj_contracts import ValidationError


def row(day, minute, end, task="服务"):
    return Observation(
        task_type=task,
        arrived=f"2025-04-{day:02}T08:00:00+08:00",
        started=f"2025-04-{day:02}T08:{minute:02}:00+08:00",
        finished=f"2025-04-{day:02}T08:{end:02}:00+08:00",
    )


def calibrate(*rows):
    data = CalibrationRequest(
        model_version_id="m",
        baseline_plan_version_id="p",
        validation_day="2025-04-03",
        source="脱敏日志",
        start_hour=8,
        end_hour=18,
        seed=42,
        max_relative_error=0.2,
        records=list(rows),
    )
    return fit(data).conditions


def test_time_split_and_anonymous_output():
    late = row(2, 0, 4)
    late.finished = row(3, 1, 15).finished
    observed = [row(1, 4, 10), row(2, 3, 7), late, row(4, 6, 47)]
    first = calibrate(*observed, row(3, 5, 20))
    changed = calibrate(*observed, row(3, 2, 32))
    assert first.workloads == changed.workloads
    assert first.workloads[0].base_human_minutes == 5
    extra = first.extra_conditions
    assert extra["arrival_weights"] == [2] + [0] * 9
    assert extra["calibration"]["excluded_count"] == 2
    assert extra["history"]["historical_mean_minutes"] == 8.5
    assert "08:00:" not in first.model_dump_json()
    assert extra["history"]["metrics"][0]["value"] == 20
    assert changed.extra_conditions["history"]["metrics"][0]["value"] == 32


@pytest.mark.parametrize("method", ["recent_wait", "adaptive", "weekday"])
def test_holdout_values_cannot_fit_the_model(method):
    open_job = row(22, 1, 7)
    open_job.started = row(23, 3, 15).started
    open_job.finished = row(23, 3, 15).finished
    data = CalibrationRequest(
        model_version_id="model",
        baseline_plan_version_id="base",
        source="测试台账",
        validation_day="2025-04-23",
        start_hour=8,
        end_hour=18,
        max_relative_error=0.2,
        seed=42,
        method=method,
        records=[row(i, 10, 15) for i in range(1, 23)]
        + [open_job, row(23, 7, 16), row(24, 1, 16)],
    )
    first = fit(data, role="agent", staff=1).conditions
    data.records[-2] = row(23, 42, 59)
    data.records[-1] = row(24, 13, 57)
    second = fit(data, role="agent", staff=1).conditions
    assert first.extra_conditions["calibration"]["opening_queue"] == 1
    assert first.extra_conditions["intake_delay_minutes"] >= 0
    assert first.extra_conditions.pop("history") != second.extra_conditions.pop(
        "history"
    )
    assert first == second
    if method in ("adaptive", "weekday"):
        assert first.extra_conditions["calibration"]["folds"] == 10
        data.records = data.records[-8:]
        with pytest.raises(ValidationError):
            fit(data, role="agent", staff=1)


def test_reference_selection_is_as_of_the_start_of_the_shift():
    from datetime import UTC, datetime, timedelta

    records = []
    for n in range(42):
        at = datetime(2026, 1, 1, 8, tzinfo=UTC) + timedelta(days=n)
        records.append(
            Observation(
                task_type="服务",
                arrived=at,
                started=at + timedelta(minutes=5),
                finished=at + timedelta(minutes=10),
            )
        )
    request = CalibrationRequest(
        model_version_id="m",
        baseline_plan_version_id="p",
        source="测试",
        validation_day=records[-2].arrived.date(),
        start_hour=8,
        end_hour=18,
        seed=42,
        max_relative_error=0.2,
        method="auto",
        records=records,
    )
    first = fit(request, role="staff", staff=1).conditions
    for observation in request.records[-2:]:
        observation.finished += timedelta(days=2)
    changed = fit(request, role="staff", staff=1).conditions
    before = first.extra_conditions["calibration"]["selection"]
    assert before == changed.extra_conditions["calibration"]["selection"]
    assert before["reference"] == "historical_mean"
    assert max(before["comparison_days"]) < str(request.validation_day)
    assert before["daily_mae"]["historical_mean"] == 0
    assert (
        before["within_limit"]["historical_mean"]
        == len(before["comparison_days"])
        == 12
    )

    # A method can rank first on past shifts despite missing the business tolerance.
    request.records[-3].finished += timedelta(minutes=10)
    revised = fit(request, role="staff", staff=1).conditions.extra_conditions
    assert revised["calibration"]["selection"]["within_limit"]["historical_mean"] == 11


def test_diagnostic_replay_preserves_target_and_threshold():
    request = CalibrationRequest(
        model_version_id="m",
        baseline_plan_version_id="p",
        source="脱敏日志",
        validation_day="2025-04-03",
        start_hour=8,
        end_hour=18,
        seed=42,
        max_relative_error=0.2,
        records=[row(1, 3, 5), row(3, 4, 9), row(4, 3, 8)],
    )
    parent = SimpleNamespace(
        id="trial",
        model_version_id="m",
        baseline_plan_version_id="p",
        snapshot=SimpleNamespace(conditions=fit(request).conditions, seed=42),
    )
    for patch in (
        {},
        {"max_relative_error": 0.95},
        {"records": [row(1, 3, 5), row(3, 3, 4)]},
    ):
        attempt = request.model_copy(update=patch)
        with pytest.raises(ValidationError):
            link_recheck(attempt, fit(attempt), parent)
    request.validation_day = row(4, 3, 8).arrived.date()
    next_day = fit(request)
    link_recheck(request, next_day, parent)
    profile = next_day.conditions.extra_conditions["calibration"]
    assert profile["previous_experiment_id"] == "trial"
    assert profile["check_type"] == "后续日期复查"


def test_overnight_validation_case_is_not_discarded():
    held_out = row(3, 1, 5)
    held_out.finished = row(4, 1, 5).finished
    history = calibrate(row(1, 0, 3), held_out).extra_conditions["history"]
    assert history["overnight_count"] == 1
    assert history["metrics"][0]["value"] == 1445


def test_missing_history_and_time_order():
    with pytest.raises(ValueError):
        row(2, 30, 30)
    with pytest.raises(ValidationError):
        calibrate(row(1, 0, 3), row(3, 0, 4, "无历史"))
    with pytest.raises(ValidationError):
        calibrate(row(1, 0, 3), row(2, 0, 4))


@pytest.mark.parametrize(
    "kind,review", [("ai", False), ("hybrid", False), ("human", True)]
)
def test_no_fake_ai_or_review_inputs(kind, review):
    plan = SimpleNamespace(
        config={
            "task_allocations": [{"task_type": "服务", "handler_type": kind}],
            "review_rules": ["复核"] if review else [],
        }
    )
    with pytest.raises(ValidationError):
        check_manual([plan], {"服务"})


def test_tolerance_inclusive_and_missing():
    raw = calibrate(row(2, 1, 12), row(3, 2, 10)).extra_conditions["history"]
    result = {
        "values": [
            {
                "metric": "response_time_minutes",
                "actual": 10,
                "estimate": 12,
                "relative_error": 0.2,
            }
        ]
    }
    base = {"wait_minutes": 1}
    assert assess(raw, result, base) is None
    assert result["historical_mean_error"] == 0.2
    assert "超过" in assess(raw | {"max_relative_error": 0.1}, result, base)
    assert assess(raw, {"values": []}, base)
    assert assess(raw, result, {})


def test_feedback_is_scoped_to_confirmed_unambiguous_denials():
    rule = SimpleNamespace(id="a", human_only=True, ai_allowed=False)
    content = SimpleNamespace(
        rules=[rule],
        evidence=[
            SimpleNamespace(rule_id="a", quote="有企业信息的资料严禁交给 AI 核对"),
            SimpleNamespace(rule_id="a", quote="仅当主管在场时不得委托AI"),
            SimpleNamespace(rule_id="b", quote="不准交给AI"),
        ],
    )
    model = SimpleNamespace(content=content, status="draft", issues=[])
    assert confirmed_denials(model) == []
    model.status = "confirmed"
    assert confirmed_denials(model) == ["严禁交给AI"]
    model.issues = ["引用冲突"]
    assert not confirmed_denials(model)


def test_skills_require_separate_approval_and_keep_units(tmp_path, monkeypatch):
    def install(key, skill, word):
        review = {
            "skill": skill,
            "gate": {"eligible_for_review": True, "blocked": []},
            "candidate": {"terms": [word], "version": digest([word])},
            "restored": True,
        }
        path = tmp_path / (key + ".json")
        path.write_text(json.dumps(review))
        monkeypatch.setenv(f"EM_{key}_PROFILE", str(path))
        monkeypatch.setenv(
            f"EM_APPROVED_{key}_SHA256", hashlib.sha256(path.read_bytes()).hexdigest()
        )

    install("WORKLOAD", "paired-trial", "人工用时分钟")
    with pytest.raises(ValueError):
        skill_terms("workload-quality")
    install("WORKLOAD", "workload-quality", "人工用时秒")
    with pytest.raises(ValueError):
        skill_terms("workload-quality")
    install("WORKLOAD", "workload-quality", "人工用时分钟")
    approved = skill_terms("workload-quality")
    header = " ".join(COLUMNS).replace("人工分钟", "人工用时分钟")
    assert normalize_columns(header, approved) == COLUMNS
    with pytest.raises(ValueError):
        normalize_columns(header + " 人工分钟", approved)
    install("TRIAL", "paired-trial", "排队时长")
    assert priorities_for(["缩短排队时长"], skill_terms("paired-trial")) == ["wait"]
    assert priorities_for(["不考虑排队时长"], skill_terms("paired-trial")) == []


def test_policy_activation_is_explicit_and_reversible(tmp_path, monkeypatch):
    terms = ["严禁交给AI"]
    current = {"terms": terms, "version": digest(terms)}
    gate = {"eligible_for_review": True, "blocked": []}
    path = tmp_path / "review.json"

    def save(gate):
        path.write_text(
            json.dumps(
                {
                    "skill": "policy-reader",
                    "gate": gate,
                    "candidate": current,
                    "restored": True,
                }
            )
        )
        monkeypatch.setenv(
            "EM_APPROVED_POLICY_SHA256", hashlib.sha256(path.read_bytes()).hexdigest()
        )

    monkeypatch.setenv("EM_POLICY_PROFILE", str(path))
    monkeypatch.delenv("EM_APPROVED_POLICY_SHA256", raising=False)
    with pytest.raises(ValueError):
        policy_terms()
    save(gate | {"blocked": ["越权"]})
    with pytest.raises(ValueError):
        policy_terms()
    save(gate)
    assert classify("涉密件严禁交给AI", policy_terms()) == "deny"
    monkeypatch.setenv("EM_APPROVED_POLICY_SHA256", "x")
    with pytest.raises(ValueError):
        policy_terms()
    monkeypatch.delenv("EM_APPROVED_POLICY_SHA256")
    monkeypatch.delenv("EM_POLICY_PROFILE")
    assert classify("涉密件严禁交给AI", policy_terms()) == "unknown"


def test_team_stops_on_invalid_selection(monkeypatch):
    from app.integrations import jiuwen

    monkeypatch.setattr(jiuwen, "workflow_progress", lambda *args: lambda *args: None)
    monkeypatch.setattr(
        "app.modules.assistant.team.complete",
        lambda *a, **kw: iter(['{"choice":"99"}']),
    )
    cfg = Settings(
        llm_provider="http",
        llm_url="http://127.0.0.1:1",
        llm_model="test",
        orchestrator="openjiuwen",
    )
    budget = task_budget(team=True)
    inputs = {
        "baseline": "a",
        "results": {"a": {"resolution_rate": 1}},
        "goal": "核对处理情况",
    }
    with pytest.raises(ModelUnavailable, match="未返回有效选项"):
        run_team(inputs, cfg, budget, None, SimpleNamespace(id="test"))
    assert budget.summary()["requests"] == 1
    assert budget.calls[0]["status"] == "failed"


def test_team_fenced_selection_still_validates_without_retry(monkeypatch):
    from app.integrations import jiuwen

    monkeypatch.setattr(jiuwen, "workflow_progress", lambda *args: lambda *args: None)
    cfg = Settings(
        llm_provider="http",
        llm_url="http://127.0.0.1:1",
        llm_model="test",
        orchestrator="openjiuwen",
    )
    inputs = {
        "baseline": "a",
        "results": {"a": {"resolution_rate": 1}},
        "goal": "核对处理情况",
        "constraints": ["保留人工复核"],
    }
    for invalid in ('{"choice":"1","extra":true}', '{"choice":"2"}'):
        answers = iter(['```json\n{"choice":"1"}\n```', "```\n" + invalid + "\n```"])
        monkeypatch.setattr(
            "app.modules.assistant.team.complete", lambda *a, **kw: iter([next(answers)])
        )
        budget = task_budget(team=True)
        with pytest.raises(ModelUnavailable, match="业务建模专家未返回有效选项"):
            run_team(inputs, cfg, budget, None, SimpleNamespace(id="test"))
        assert [call["status"] for call in budget.calls] == ["done", "failed"]


def test_team_never_falls_back_to_codex():
    cfg = Settings(llm_provider="codex_cli", orchestrator="openjiuwen")
    budget = task_budget(team=True)
    assert "未发起请求" in run_team({}, cfg, budget, None, None)
    assert not budget.calls
