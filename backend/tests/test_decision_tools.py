import json
import os
from copy import deepcopy
from pathlib import Path

import pytest
from app.algorithms.allocation import read_table, screen
from app.algorithms.assurance import audit_run, historical_deviation, verify_claim
from app.algorithms.checkpoints import (
    Replay,
    attribute,
    candidate_denials,
    compare_versions,
    evaluate,
    plan_replay,
)
from app.algorithms.controls import Budget, Paused, assess_budget, decide, difference
from app.algorithms.policy import check_policy, classify, extract_policy
from app.core.config import Settings
from app.integrations.agentsociety.local_adapter import LocalSocietyAdapter
from app.integrations.agentsociety.schemas import InputSnapshotData
from app.integrations.llm.meter import measured, record_usage
from app.modules.assistant.verification import _verified

CASES = json.loads(
    Path("ecosystem_assets/tool_examples.json").read_text(encoding="utf8")
)


def example(fn):
    return deepcopy(CASES[fn]["cases"][0]["input"])


@pytest.mark.parametrize(
    "fn",
    [
        read_table,
        screen,
        extract_policy,
        verify_claim,
        audit_run,
        compare_versions,
        plan_replay,
        attribute,
        assess_budget,
        decide,
        difference,
    ],
)
def test_documented_contract(fn):
    for case in CASES[fn.__name__]["cases"]:
        if case["path"] == ["success"] and case["expected"] is False:
            with pytest.raises(ValueError):
                fn(**case["input"])
            continue
        result = fn(**case["input"])
        for key in case["path"][1:]:
            result = result[key]
        assert result == case["expected"]


@pytest.mark.parametrize(
    "profile",
    [
        {"ai_parallelism": True},
        {"ai_parallelism": 0},
        {"arrival_weights": [0, 0]},
        {"arrival_weights": [-1, 2]},
        {"arrival_weights": [1] * 289},
        {"arrival_weights": "0,1"},
        {"arrival_weights": [True]},
    ],
)
def test_invalid_execution_profiles(profile):
    with pytest.raises(ValueError):
        InputSnapshotData(seed=42, extra_conditions=profile)


@pytest.mark.skipif(not os.getenv("TEST_SOCIETY_PYTHON"), reason="separate SDK")
def test_real_peak_and_ai_queue(tmp_path):
    from agentsociety import scenario

    trial = scenario("B")
    trial.snapshot.extra_conditions = {
        "ai_parallelism": 1,
        "arrival_weights": [0, 0, 0, 1],
    }
    adapter = LocalSocietyAdapter(os.environ["TEST_SOCIETY_PYTHON"])
    directory = tmp_path / trial.project_id / trial.experiment_id / trial.run_id
    submit = adapter.submit(trial, directory)
    events = adapter.read_events(submit)
    assert (
        min(e.timestamp_minutes for e in events if e.event_type == "task_created") >= 90
    )
    assert sum(e.wait_minutes for e in events if e.event_type == "ai_processed") > 0
    assert sum(e.event_type == "review_completed" for e in events) == 80


@pytest.mark.skipif(not os.getenv("TEST_SOCIETY_PYTHON"), reason="separate SDK")
def test_calendar_reserved_work_and_overnight_service(tmp_path):
    from agentsociety import scenario

    trial = scenario()
    trial.model.rules = [
        {
            "task_type": "退款",
            "role_id": "support",
            "human_only": True,
            "ai_allowed": False,
        }
    ]
    trial.plan.config.role_capacities = {"support": 1}
    trial.snapshot.workloads[0].count = 4
    trial.snapshot.extra_conditions = {
        "arrival_weights": [1] + [0] * 119,
        "role_calendars": {
            "support": {
                "windows": [[0, 16], [60, 69], [1440, 1500]],
                "opening_load_minutes": 8,
            }
        },
    }
    adapter = LocalSocietyAdapter(os.environ["TEST_SOCIETY_PYTHON"])
    directory = tmp_path / trial.project_id / trial.experiment_id / trial.run_id
    events = [
        e.model_dump(mode="json")
        for e in adapter.read_events(adapter.submit(trial, directory))
    ]
    assert [
        e["timestamp_minutes"] for e in events if e["event_type"] == "human_processed"
    ] == [16, 68, 1448, 1456]
    data = audit_run(
        events,
        trial.model.model_dump(),
        trial.plan.config.model_dump(),
        trial.snapshot.model_dump(),
    )
    assert not data["issues"], data
    assert data["shift_payroll"] == 25 + 120 * sum(
        n for k, n in trial.model.capacities.items() if k != "support"
    )

    # A new reference is traceable, requires no second simulation, and is
    # invalidated by a changed seed, engine code, or damaged event log.
    from app.integrations.agentsociety.compiler import (
        compile_simulation_config,
        local_inputs,
    )
    from app.modules.zpj_contracts import ValidationError

    child = trial.model_copy(
        deep=True,
        update={
            "experiment_id": "child",
            "run_id": "reuse",
            "is_baseline": True,
            "reuse_baseline": (trial.experiment_id, trial.run_id),
        },
    )
    target = tmp_path / trial.project_id / "child" / "reuse"
    sub = adapter.submit(child, target)
    assert adapter.receipt(target)["reused_from_run_id"] == trial.run_id
    assert not (target / "sdk.log").exists()
    assert [e.model_dump(mode="json") for e in adapter.read_events(sub)] == events
    source = local_inputs(compile_simulation_config(trial))
    assert adapter.fingerprint(source) != adapter.fingerprint(
        source | {"seed": source["seed"] + 1}
    )
    (directory / "events.jsonl").write_text("{}\\n")
    child.run_id = "damaged"
    with pytest.raises(ValidationError, match="参照回放已改变"):
        adapter.submit(child, target.parent / "damaged")


def test_only_compiled_inputs_reach_runner():
    from agentsociety import scenario
    from app.integrations.agentsociety.compiler import (
        compile_simulation_config,
        local_inputs,
    )
    from app.modules.zpj_contracts import ValidationError

    config = compile_simulation_config(scenario("B"))
    config.extra_conditions = {"private_note": "ignored", "ai_parallelism": 2}
    config.review_rules[0]["trigger"] = "ai_handled"
    data = local_inputs(config)
    assert data["extra_conditions"] == {"ai_parallelism": 2}
    assert not {"routes", "allocations", "review_rules"}.intersection(data)
    item = data["workloads"][0]
    assert item["ai_reviews"] and not item["human_reviews"]
    assert item["owner"] == "support" and item["share"] == 0.8
    config.review_rules[0]["trigger"] = "经理同意之后"
    with pytest.raises(ValidationError):
        local_inputs(config)


def test_bad_profile_in_suggestion():
    from app.modules.assistant.preparation import Scenario

    with pytest.raises(ValueError, match="到达权重"):
        Scenario.model_validate(
            example("screen")["scenario"] | {"arrival_weights": [0, 0]}
        )


def test_shared_capacity_includes_existing_work():
    data = example("screen")
    data["model"]["rules"].append(
        {"task_type": "异议", "role_id": "b", "ai_allowed": False}
    )
    data["scenario"]["tasks"].append(
        {"task_type": "异议", "count": 5, "human_minutes": 6}
    )
    assert screen(**data)["range"] == [0, 50]
    data["model"]["capacities"]["b"] = 2
    assert screen(**data)["range"] == [0, 100]
    data["scenario"]["tasks"][1]["count"] = 40
    with pytest.raises(ValueError, match="容量不足"):
        screen(**data)


def test_shared_workload_sources_do_not_double_count():
    data = example("read_table")
    copy = deepcopy(data["documents"][0])
    data["documents"].append(copy)
    copy["name"] = "同一批业务的摘录"
    result = read_table(**data)
    assert len(result["tasks"]) == 1 and "同值引用" in result["basis"]
    copy["fragments"][1]["text"] = copy["fragments"][1]["text"].replace(
        "核单 20", "核单 30"
    )
    with pytest.raises(ValueError, match="单量.*冲突"):
        read_table(**data)


def test_per_task_solver_does_not_hide_a_feasible_split():
    from app.modules.assistant.bundles import build_plan_bundle_candidates

    model = {
        "capacities": {"a": 1, "b": 1},
        "roles": [{"id": "a"}, {"id": "b"}],
        "rules": [
            {"task_type": "简件", "role_id": "a", "ai_allowed": True},
            {
                "task_type": "复杂件",
                "role_id": "b",
                "ai_allowed": True,
                "ai_reviewer_id": "b",
            },
        ],
    }
    scenario = example("screen")["scenario"]
    scenario.update(
        duration_minutes=60,
        tasks=[
            {
                "task_type": "简件",
                "count": 20,
                "human_minutes": 6,
                "ai_minutes": 1,
                "handoff_percent": 0,
                "review_minutes": None,
            },
            {
                "task_type": "复杂件",
                "count": 10,
                "human_minutes": 5,
                "ai_minutes": 1,
                "handoff_percent": 100,
                "review_minutes": 5,
            },
        ],
    )
    result = screen(model, scenario)
    for item in result["selected"]:
        pct = item["task_percent"]
        assert pct["简件"] >= 50 and pct["复杂件"] <= 20
        assert max(item["minutes"].values()) <= 60
    proposals = build_plan_bundle_candidates(model | {"allocation": result})
    for plan, pick in zip(proposals["plans"][1:], result["selected"], strict=True):
        assert {
            a["task_type"]: round(100 * a["ai_share"])
            for a in plan["config"]["task_allocations"]
        } == pick["task_percent"]


def test_portable_experiment_and_trial_brief():
    from app.algorithms.decision import design_trial, pilot_brief

    data = example("design_trial")
    assert design_trial(**data)["runs"] == 2
    assert not design_trial(**(data | {"max_runs": 1}))["valid"]
    data["arms"][1]["seed"] = 0
    assert not design_trial(**data)["valid"]
    data = example("pilot_brief")
    assert pilot_brief(**data)["decision"] == "pilot_candidate"
    data["evidence"]["B/shift_budget"]["value"] += 10
    assert pilot_brief(**data)["decision"] == "budget_review"
    del data["evidence"]["A/resolution_rate"]
    assert pilot_brief(**data)["decision"] == "hold"
    data["evidence"]["B/wait_minutes"]["scope"] = "次日"
    with pytest.raises(ValueError):
        pilot_brief(**data)


def test_incomplete_sheet_and_conflict():
    data = example("read_table")
    rows = data["documents"][0]["fragments"]
    rows.append(rows[1])
    with pytest.raises(ValueError, match="重复"):
        read_table(**data)
    rows.pop()
    rows[1]["text"] = "核单 20 2"
    with pytest.raises(ValueError, match="缺项"):
        read_table(**data)
    m = extract_policy(**example("extract_policy"))
    m["evidence"][0]["quote"] = "禁止使用AI"
    m["workflow"] = {
        "steps": ["甲", "乙"],
        "edges": [{"source": "甲", "target": "乙"}, {"source": "乙", "target": "甲"}],
    }
    assert len(check_policy(m)) == 2


@pytest.mark.parametrize(
    "quote, mismatch",
    [
        ("普通咨询由坐席答复，高额赔付由主管复核。", False),
        ("高额赔付由主管复核；普通咨询由坐席答复。", False),
        ("普通咨询由坐席答复，由主管逐单复核。", True),
        ("普通咨询、高额赔付由主管复核。", True),
        ("普通咨询由坐席答复，高额赔付由主管复核，全部由主管复核。", True),
        ("高额赔付由主管复核。", True),
    ],
)
def test_reviewer_scope_in_shared_evidence(quote, mismatch):
    model = extract_policy(
        [
            {
                "document_id": "d",
                "locator": "1",
                "quote": "坐席3人，负责普通咨询。允许AI处理。",
            },
            {
                "document_id": "d",
                "locator": "2",
                "quote": "主管2人，负责高额赔付。禁止AI处理。",
            },
        ]
    )
    model["evidence"][0]["quote"] = quote
    assert check_policy(model) == (["普通咨询 的复核岗位与原文不一致"] if mismatch else [])


def test_reviewer_scope_does_not_drop_overlapping_task_names():
    model = extract_policy(
        [
            {
                "document_id": "d",
                "locator": "1",
                "quote": "坐席3人，负责咨询。允许AI处理。",
            },
            {
                "document_id": "d",
                "locator": "2",
                "quote": "主管2人，负责退款咨询。禁止AI处理。",
            },
        ]
    )
    model["evidence"][0]["quote"] = "退款咨询由主管复核。"
    assert check_policy(model) == ["咨询 的复核岗位与原文不一致"]


def test_policy_exceptions_and_cross_document_conflicts():
    data = example("extract_policy")
    model = extract_policy(**data)
    rule = model["rules"][0]
    evidence = model["evidence"][0]
    for text in ("除涉密件外允许AI处理", "若已获批则允许AI预审"):
        evidence["quote"] = text
        assert classify(text) == "unknown"
        assert any("适用条件" in e for e in check_policy(model))
    rule["manual_basis"] = "仅用于已获批的普通件"
    assert not check_policy(model)
    model["rules"].append(
        rule | {"id": "other", "ai_allowed": False, "human_only": True}
    )
    assert any("权限冲突" in e for e in check_policy(model))


def test_ledger_unknown_price_retries_and_cap():
    ledger = Budget(max_requests=2, max_retries=1, max_tokens=20)
    ledger.start("分析", "M", "one", token_bound=10)
    ledger.finish(tokens=5, failed=True)
    ledger.start("分析", "M", "one", token_bound=15)
    ledger.finish(tokens=12)
    assert ledger.summary()["tokens"] == 17
    assert ledger.summary()["cost"] is None
    with pytest.raises(Paused):
        ledger.start("分析", "M", "two", token_bound=1)
    for settings in ({"seconds": 0}, {"max_cost": 1}):
        with pytest.raises(Paused):
            Budget(**settings).start("检查", "M", "one")
    ledger = Budget(max_requests=3)
    with measured(ledger, Settings(llm_provider="codex_cli"), "提取", "test"):
        pass
    assert ledger.summary()["cost"] is None and ledger.summary()["tokens"] is None
    with measured(
        ledger,
        Settings(llm_provider="http", llm_model="X", llm_url="test"),
        "检查",
        "second",
    ):
        record_usage({"usage": {"total_tokens": 320}})
    assert ledger.summary()["calls"][1]["tokens"] == 320
    with pytest.raises(Paused, match="重复"):
        ledger.start("检查", "X", "second")


def test_approval_edit_reject_and_stale():
    data = example("decide")
    assert decide(**data, edits={"title": "丙"})["value"]["title"] == "丙"
    assert not decide(**(data | {"decision": "reject"}))["write"]
    with pytest.raises(ValueError):
        decide(**(data | {"revision": 2}))
    assert difference({}, {"a/b": None})[0]["path"] == "/a~1b"


def test_history_requires_matching_baseline_and_units():
    data = example("audit_run")
    actual = audit_run(**data)
    history = {
        "source": "历史台账",
        "plan_version_id": "p",
        "counts": {"核单": 1},
        "horizon_minutes": 60,
        "metrics": [{"metric": "response_time_minutes", "unit": "minutes", "value": 2}],
    }
    assert (
        historical_deviation(history, actual, data["snapshot"], "p")["values"][0][
            "relative_error"
        ]
        == 0.5
    )
    assert (
        historical_deviation(history, actual, data["snapshot"], "b")["status"]
        == "incompatible"
    )
    history["metrics"][0]["unit"] = "hours"
    assert (
        historical_deviation(history, actual, data["snapshot"], "p")["status"]
        == "incompatible"
    )
    assert (
        historical_deviation(None, actual, data["snapshot"], "p")["status"]
        == "hypothetical"
    )


def test_claim_object_unit_scope_and_comparison():
    data = example("verify_claim")
    item = data["bank"]["A"]
    for key in ("subject", "metric", "scope", "unit", "value"):
        assert key in verify_claim(data["claim"] | {key: None}, data["bank"])
    data["bank"]["B"] = item | {"subject": "城南", "value": 300}
    data["claim"].update(direction="higher", reference_id="B", reference_subject="城南")
    assert verify_claim(**data) == ["direction"]
    bank = {
        "E1": {
            "run_id": "a",
            "plan_title": "甲方案",
            "ai_charge": 20,
            "shift_budget": 50,
        },
        "E2": {"run_id": "b", "plan_title": "乙方案", "ai_charge": 50},
    }
    assert _verified("甲方案整班预算50元[E1]", bank)
    assert not _verified("甲方案AI费用50元[E1]", bank)
    assert not _verified("甲方案AI费用50元[E2]", bank)


def test_separate_replay_branches_do_not_touch_other_projects():
    store = {}

    def run(project, revision):
        replay = Replay(project, store)
        replay.run("parse", "1", "题录", [], lambda: ["A"])
        replay.run("cite", revision, "引用", ["parse"], lambda: ["A1"])
        replay.run("index", "1", "索引", ["parse"], lambda: {"A": 1})
        replay.run("write", "1", "文献", ["cite", "index"], lambda: "摘要")
        return {k for k, v in replay.records.items() if v["reused"]}

    assert not run("first", "1")
    assert run("first", "2") == {"parse", "index"}
    assert not run("second", "2")


@pytest.mark.skipif(not os.getenv("TEST_SOCIETY_PYTHON"), reason="separate SDK")
@pytest.mark.parametrize("last_error", [0, 1])
def test_rework_limits_and_review(tmp_path, last_error):
    from agentsociety import scenario

    trial = scenario("B")
    trial.model.rules = [
        {
            "task_type": "退款",
            "role_id": "support",
            "ai_allowed": True,
            "ai_reviewer_id": "finance",
        }
    ]
    item = trial.snapshot.workloads[0]
    item.count = 4
    item.ai_error_rate = 1
    item.retry_error_rates = [1, last_error]
    trial.plan.config.task_allocations[0].ai_share = 1
    trial.plan.config.task_allocations[0].handler_type = "ai"
    trial.snapshot.extra_conditions = {"ai_parallelism": 1}
    adapter = LocalSocietyAdapter(os.environ["TEST_SOCIETY_PYTHON"])
    directory = tmp_path / trial.project_id / trial.experiment_id / trial.run_id
    events = [
        e.model_dump(mode="json")
        for e in adapter.read_events(adapter.submit(trial, directory))
    ]
    types = [e["event_type"] for e in events]
    assert types.count("ai_processed") == 12
    assert types.count("human_processed") == 4 * last_error
    assert types.count("review_completed") == 4

    def check():
        return audit_run(
            events,
            trial.model.model_dump(),
            trial.plan.config.model_dump(),
            trial.snapshot.model_dump(),
        )

    data = check()
    assert not data["issues"], data
    assert data["ai_charge"] == 6
    assert data["human_minutes"] == 20 + 32 * last_error
    item.retry_error_rates = []
    assert "AI 返工次数或触发条件不符" in check()["issues"]


def test_shift_coverage_must_be_consistent():
    from app.algorithms.allocation import staffed_minutes
    from app.integrations.agentsociety.schemas import RoleCalendar

    for invalid in ([1], [True, 1], [0, 2], [2, 1, 2]):
        with pytest.raises(ValueError):
            RoleCalendar(windows=[(0, 20), (30, 60)], staffing=invalid)
    calendar = {"windows": [[0, 20], [30, 60]], "staffing": [2, 1]}
    assert staffed_minutes(calendar, 2, 45) == 55
    with pytest.raises(ValueError):
        staffed_minutes(calendar, 1, 45)


@pytest.mark.skipif(not os.getenv("TEST_SOCIETY_PYTHON"), reason="separate SDK")
def test_staffing_changes_queue_payroll_and_audit(tmp_path):
    from agentsociety import scenario

    trial = scenario()
    trial.model.rules = [
        {
            "task_type": "退款",
            "role_id": "support",
            "human_only": True,
            "ai_allowed": False,
        }
    ]
    trial.plan.config.role_capacities = {"support": 2}
    trial.snapshot.workloads[0].count = 5
    # One person clears eight minutes of opening work. Two share the peak,
    # then only one can work after the break.
    calendar = {
        "windows": [[0, 16], [20, 28], [40, 60]],
        "staffing": [1, 2, 1],
        "opening_load_minutes": 8,
    }
    trial.snapshot.extra_conditions = {
        "arrival_weights": [1] + [0] * 119,
        "role_calendars": {"support": calendar},
    }
    adapter = LocalSocietyAdapter(os.environ["TEST_SOCIETY_PYTHON"])
    directory = tmp_path / trial.project_id / trial.experiment_id / trial.run_id
    events = [
        e.model_dump(mode="json")
        for e in adapter.read_events(adapter.submit(trial, directory))
    ]
    assert [
        r["timestamp_minutes"] for r in events if r["event_type"] == "human_processed"
    ] == [16, 28, 28, 48, 56]

    def check():
        return audit_run(
            events,
            trial.model.model_dump(),
            trial.plan.config.model_dump(),
            trial.snapshot.model_dump(),
        )

    data = check()
    assert not data["issues"], data
    assert data["shift_payroll"] == 52 + 120 * sum(
        n for k, n in trial.model.capacities.items() if k != "support"
    )
    calendar["staffing"][1] = 1
    assert "同一时刻岗位占用超过排班人数" in check()["issues"]


def test_candidate_isolated_and_regressions_blocked():
    data = json.loads(
        Path("ecosystem_assets/policy-reader/evaluation.json").read_text(
            encoding="utf8"
        )
    )
    terms = candidate_denials(
        [c | {"reproduced": True, "mismatch": True} for c in data["training"]]
    )
    assert len(terms) == 2
    assert evaluate(data["validation"], classify, lambda x: classify(x, terms))[
        "eligible_for_review"
    ]
    assert not evaluate(data["validation"], classify, lambda x: "allow")[
        "eligible_for_review"
    ]
    assert classify("特殊批次严禁交给AI核对") == "unknown"
    assert attribute({"exception": True}) == "修复程序或接口"


def test_detect_resource_overlap_and_calendar_violations():
    data = example("audit_run")
    data["snapshot"]["workloads"][0]["count"] = 2
    data["snapshot"]["extra_conditions"] = {
        "ai_parallelism": 1,
        "role_calendars": {
            "b": {"windows": [[0, 2], [61, 100]], "opening_load_minutes": 2}
        },
    }
    events = data["events"]
    data["events"] = sorted(
        events + [e | {"task_id": "second"} for e in events],
        key=lambda e: e["timestamp_minutes"],
    )
    for i, event in enumerate(data["events"], 1):
        event["seq"] = i
    issues = audit_run(**data)["issues"]
    assert {
        "AI 并发超过上限",
        "同一时刻岗位占用超过排班人数",
        "人工处理跨越停工时段",
        "期初积压尚未清空就处理新任务",
    } <= issues.keys()


def test_invalid_calendar_and_per_task_clock():
    with pytest.raises(ValueError, match="重叠"):
        InputSnapshotData(
            seed=0,
            extra_conditions={
                "role_calendars": {"a": {"windows": [[0, 200], [100, 140]]}}
            },
        )
    data = example("audit_run")
    data["events"][1]["wait_minutes"] = 7
    assert "逐单等待、工作时长与事件时间不符" in audit_run(**data)["issues"]


def test_unauthorized_charge_and_wrong_review():
    data = example("audit_run")
    data["events"][1]["ai_cost"] = 3
    data["events"][3]["actor_role_id"] = "a"
    data["model"]["rules"][0]["ai_allowed"] = False
    report = audit_run(**data)
    assert {
        "实际分流违反权限或方案",
        "事件费用与单价不符",
        "强制复核缺失或岗位不符",
    } <= report["issues"].keys()
    assert report["shift_budget"] == 120.1 and report["operating_cost"] == 2.1


@pytest.mark.parametrize(
    "quote",
    ["审核员共1人，负责核单。禁止AI处理。", "补充规定：核单禁止AI处理。", "所有任务仅限人工。"],
)
def test_policy_supplements_block_recommendations(quote):
    data = example("extract_policy")
    data["sources"].append({"document_id": "p2", "locator": "第2行", "quote": quote})
    model = extract_policy(**data)
    assert model["unresolved"]
    assert not any(r["ai_allowed"] for r in model["rules"])
    if "核单" in quote:
        assert any(e["quote"] == quote for e in model["evidence"])
    with pytest.raises(ValueError, match="待确认"):
        screen(model, example("screen")["scenario"])


def test_zero_staff_and_duplicate_rules_are_not_silent():
    data = example("extract_policy")
    data["sources"][0]["quote"] = "审核员共0人，负责核单。允许AI预审。"
    model = extract_policy(**data)
    assert model["unresolved"] and not model["rules"][0]["ai_allowed"]
    payload = example("screen")
    payload["model"]["rules"] *= 2
    with pytest.raises(ValueError, match="逐一对应"):
        screen(**payload)


@pytest.mark.parametrize("expected,actual", [(False, 0), (True, 1), ({"x": [True]}, {"x": [1]})])
def test_protect_typed_critical_outcomes(expected, actual):
    data = example("compare_versions")
    data["cases"][0]["expected"] = data["before"]["A"] = expected
    data["after"]["A"] = actual
    result = compare_versions(**data)
    assert not result["eligible_for_review"] and result["blocked"] == ["A"]
    assert difference([expected], [actual])[0]["op"] == "replace"


@pytest.mark.parametrize("old,new", [(None, None), (True, 1), (1, True), ("", ""), (" ", " "), (-1, -1)])
def test_no_invalid_revision_can_authorize_writes(old, new):
    data = example("decide") | {"revision": old, "current": new}
    with pytest.raises(ValueError):
        decide(**data)
    assert not decide(**data, receipt={"id": "done"})["write"]


def test_no_incomplete_comparisons_or_implicit_approval():
    data = example("compare_versions")
    del data["after"]["A"]
    with pytest.raises(ValueError, match="同一组"):
        compare_versions(**data)
    assert attribute({"reviewed": "false", "reproduced": True, "mismatch": True}) == "人工核对"
