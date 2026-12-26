import asyncio
import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

from sandbox_bottleneck_advisor import analyze_experiment_insights, as_tool
from sandbox_bottleneck_advisor.contract import Comparison

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf8"))


@pytest.fixture
def result():
    return analyze_experiment_insights(**load("examples/warehouse_comparison.json"))


@pytest.mark.parametrize("case", ["warehouse", "support"])
def test_cli_and_contract(case):
    payload = load(f"examples/{case}_comparison.json")
    schema = load("schemas/input.json")
    assert Comparison.model_json_schema() == schema
    jsonschema.validate(payload, schema)
    cli = subprocess.run(
        [sys.executable, "-m", "sandbox_bottleneck_advisor"],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=False,
        cwd=ROOT,
    )
    assert cli.returncode == 0, cli.stderr
    result = json.loads(cli.stdout)
    assert result == analyze_experiment_insights(**payload)
    jsonschema.validate(result, load("schemas/output.json"))
    assert all(row["verified"] for row in result["human_ops_breakdown"])
    for key in (
        "key_findings",
        "allocation_actuals",
        "human_ops_breakdown",
        "cost_perspectives",
        "decision_matrix",
    ):
        assert all(
            set(row["evidence_ids"]) <= result["evidence_bank"].keys()
            for row in result[key]
        )


@pytest.mark.parametrize("rate", [0.65, None])
def test_never_reward_unfinished_work(rate):
    data = load("examples/warehouse_comparison.json")
    for run in data["runs"][1:]:
        next(m for m in run["metrics"] if m["metric_key"] == "resolution_rate")["value"] = rate
    matrix = analyze_experiment_insights(**data)["decision_matrix"]
    assert matrix and all(x["run_id"] == "A" for x in matrix)
    assert all("解决率" in note for x in matrix for note in x["alternatives"])


def test_ranking_does_not_approve_more_spending(result):
    picks = [x for x in result["decision_matrix"] if x["run_id"] != "A"]
    assert picks and all("确认增量预算" in x["pilot"] for x in picks)
    assert all("E1" in x["evidence_ids"] for x in picks)


def test_findings_and_single_change(result):
    findings = {f["kind"]: f for f in result["key_findings"]}
    assert set(findings) == {"time", "wait", "ops", "tradeoff"}
    spec = findings["wait"]["suggested_retest"]
    assert spec["compare_with_source"] and spec["base_plan_version_id"] == "plan-B"
    change = spec["single_change"]
    assert (change["path"], change["old_value"], change["new_value"]) == (
        "role_capacities.reviewer",
        1,
        2,
    )
    assert list(result["evidence_bank"]) == [f"E{i}" for i in range(1, 7)]


def test_operations_and_split(result):
    row = result["human_ops_breakdown"][1]
    assert [row[k] for k in ("manual", "handoff", "review", "other", "total")] == [
        24,
        12,
        96,
        0,
        132,
    ]
    row = next(
        r
        for r in result["allocation_actuals"]
        if r["run_id"] == "C" and r["task_type"] == "普通出库单"
    )
    assert row["target_share"] == 0.5 and row["actual_share"] == 52 / 96


def test_costs(result):
    row = result["cost_perspectives"][1]
    assert row["operating_cost"] == pytest.approx(379.2)
    assert row["shift_budget"] == pytest.approx(1219.2)
    assert row["released_hours"] == 8


def test_reject_mixed_batch():
    payload = load("examples/support_comparison.json")
    payload["runs"][0]["events"]["arrivals"]["门店设备诊断"] += 1
    assert payload == load("examples/invalid_mismatch.json")
    with pytest.raises(ValueError, match="同批次"):
        Comparison.model_validate(payload, strict=True)
    cli = subprocess.run(
        [sys.executable, "-m", "sandbox_bottleneck_advisor"],
        cwd=ROOT, input=json.dumps(payload), text=True, capture_output=True, check=False,
    )
    assert cli.returncode == 1 and not cli.stdout and "来单" in json.loads(cli.stderr)["error"]


def test_tool():
    from openjiuwen.core.foundation.tool import LocalFunction

    fn = as_tool()
    assert isinstance(fn, LocalFunction)
    for case in ("warehouse", "support"):
        payload = load(f"examples/{case}_comparison.json")
        Comparison.model_validate(payload, strict=True)
        assert asyncio.run(fn.invoke(payload)) == analyze_experiment_insights(**payload)
