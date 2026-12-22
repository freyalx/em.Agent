"""Decision evidence, proposal ownership, native tools and transaction boundaries."""

import json
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace

import httpx
import pytest
from app.integrations.bottleneck_advisor import analyze_experiment_insights
from app.modules.assistant.bundles import build_plan_bundle_candidates, config_fingerprint
from app.modules.assistant.verification import verify_explanation
from app.modules.experiments.schemas import RetestCreateRequest
from app.modules.plans.service import PlanService
from app.modules.zpj_contracts import ValidationError
from test_workspace import (
    action,
    ask,
    chat,
    client,  # noqa: F401
    credentials,
    finished,
    model,
    ok,
    project,
    proposal,
    upload,
)


def test_warehouse_evidence():
    policy = {
        "roles": [{"id": "review"}, {"id": "staff"}],
        "capacities": {"review": 1, "staff": 2},
        "rules": [
            {
                "task_type": "普通出库单",
                "ai_allowed": True,
                "human_only": False,
                "role_id": "staff",
                "ai_reviewer_id": "review",
            },
            {
                "task_type": "易碎品出库单",
                "ai_allowed": False,
                "human_only": True,
                "role_id": "review",
            },
        ],
    }
    designs = build_plan_bundle_candidates(policy)["plans"]
    runs = []
    for i, (title, count, hand, duration, cost, wait) in enumerate(
        [("A", 0, 0, 13, 760, 0), ("B", 96, 12, 10, 355, 451), ("C", 52, 6, 8, 510, 72)]
    ):
        manual = 120 - count
        config = designs[i]["config"]
        assert config["task_allocations"][1]["handler_type"] == "human"
        assert designs[i]["guard_check"]["valid"]
        runs.append(
            {
                "run_id": title,
                "plan_title": title,
                "plan_version_id": title,
                "is_baseline": i == 0,
                "status": "completed",
                "config": config,
                "metrics": [
                    {"metric_key": k, "value": v}
                    for k, v in [
                        ("operating_cost", cost),
                        ("response_time_minutes", duration),
                        ("human_operations", manual + hand + count),
                    ]
                ],
                "stages": [{"stage": "review", "total_wait_minutes": wait}],
                "staffing": {"shift_budget": 1200 + count * 0.2, "shift_payroll": 1200},
                "events": {
                    "arrivals": {"普通出库单": 96, "易碎品出库单": 24},
                    "routed": {"普通出库单": count},
                    "human_minutes": (96 - count + hand) * 8 + count * 2 + 144,
                    "manual": manual,
                    "handoff": hand,
                    "review": count,
                    "other": 0,
                    "ai_charge": count * 0.2,
                    "human_cost": cost - count * 0.2,
                    "task_id": "ord-1",
                },
            }
        )
    result = analyze_experiment_insights(policy, runs, 42)
    picks = {m["goal"]: m["plan_title"] for m in result["decision_matrix"]}
    assert picks["最低运营成本"] == "B" and picks["最短办结时间"] == "C"
    assert len(picks) == 5
    b = result["human_ops_breakdown"][1]
    assert [b[k] for k in ("manual", "handoff", "review", "total", "verified")] == [
        24,
        12,
        96,
        132,
        True,
    ]
    c = next(
        r
        for r in result["allocation_actuals"]
        if r["plan_title"] == "C" and r["task_type"] == "普通出库单"
    )
    assert c["actual_share"] == 52 / 96 and c["target_share"] == 0.5
    assert {f["kind"] for f in result["key_findings"]} == {
        "time",
        "wait",
        "ops",
        "tradeoff",
    }
    for finding in result["key_findings"]:
        assert set(finding["evidence_ids"]) <= result["evidence_bank"].keys()
        retest = RetestCreateRequest.model_validate(finding["suggested_retest"])
        assert retest.compare_with_source
        expected = (
            "task_allocations.0.ai_share"
            if finding["kind"] == "ops"
            else "role_capacities.review"
        )
        assert retest.single_change.path == expected
    assert "未通过" in verify_explanation("99分钟 [E99]", result)
    assert "未通过" in verify_explanation("999分钟 [E1]", result)
    assert "未通过" in verify_explanation("760分钟 [E1]", result)
    assert "未通过" in verify_explanation("13[E1] 999.99[E3]", result)
    assert verify_explanation("13[E1] 10[E3]", result) == "13[E1] 10[E3]"
    assert verify_explanation("13分钟 [E1]", result) == "13分钟 [E1]"
    runs[1]["events"] = None
    partial = analyze_experiment_insights(policy, runs, 42)
    assert len(partial["human_ops_breakdown"]) == 2
    assert partial["cost_perspectives"][1]["released_hours"] is None


def confirmed(c):
    p = project(c)
    m = ok(c.post(p + "/models", json={"content": model(upload(c, p))}))["id"]
    ok(c.post("models/" + m + "/confirm", json={"expected_revision": 1}))
    return p, m, chat(c, p)


def test_config_fingerprint_ignores_order_and_labels():
    model = {"capacities": {"staff": 2, "review": 1}}
    config = {
        "task_allocations": [
            {"task_type": t, "handler_type": "hybrid", "role_id": "staff", "ai_share": 0.5}
            for t in ("a", "b")
        ],
        "review_rules": [
            {"name": t, "trigger": "ai_task:" + t, "reviewer_role_id": "review"}
            for t in ("a", "b")
        ],
    }
    expected = config_fingerprint(model, config)
    config["role_capacities"] = {"staff": 2}
    config["task_allocations"].reverse()
    config["review_rules"].reverse()
    config["review_rules"][0]["name"] = "改名"
    assert config_fingerprint(model, config) == expected
    for field, change in [
        ("task_allocations", {"ai_share": 0.51}),
        ("task_allocations", {"role_id": "review"}),
        ("review_rules", {"required": False}),
        ("review_rules", {"trigger": "all"}),
    ]:
        other = deepcopy(config)
        other[field][0].update(change)
        assert config_fingerprint(model, other) != expected
    config["role_capacities"]["staff"] = 3
    assert config_fingerprint(model, config) != expected


def test_bundle_skips_existing_configs_at_apply_time(client):  # noqa: F811
    c = client
    p, m, q = confirmed(c)
    args = {"request_plan_bundle": True, "model_id": m}
    reply = ask(c, q, 3, **args)
    config = reply["actions"][0]["proposed"]["plans"][0]["config"]
    config["role_capacities"] = {}
    base = ok(
        c.post(
            p + "/plans",
            json={"model_version_id": m, "title": "已有人工基线", "config": config},
        )
    )
    ok(c.post("plans/" + base["id"] + "/freeze", json={"expected_revision": 1}))
    url = action(reply) + "/apply"
    receipt = ok(c.post(url, json={}))
    assert ok(c.post(url, json={})) == receipt
    ids = receipt["target"]["plan_ids"]
    assert len(ids) == 2 and base["id"] not in ids
    assert [
        ok(c.get("plans/" + i))["config"]["task_allocations"][0]["ai_share"]
        for i in ids
    ] == [1, 0.5]
    repeated = c.post(action(ask(c, q, 3, **args)) + "/apply", json={})
    assert repeated.status_code == 409
    assert repeated.json()["message"] == "已有相同配置方案，无需重复创建"
    assert ok(c.get(p + "/plans"))["total"] == 3


def test_bundle_atomic_and_insights(client, monkeypatch):  # noqa: F811
    c = client
    p, m, q = confirmed(c)
    args = {"request_plan_bundle": True, "model_id": m}
    reply = ask(c, q, 3, **args)
    key = action(reply)
    draft = reply["actions"][0]["proposed"]
    assert len(draft["plans"]) == 3 and all(
        p["guard_check"]["valid"] for p in draft["plans"]
    )
    assert not ok(c.get(p + "/plans"))["total"]
    bad = deepcopy(draft)
    bad["plans"][1]["config"]["role_capacities"]["finance"] = 0
    bad["plans"][1]["config"]["task_allocations"][0]["handler_type"] = "human"
    assert (
        c.post(
            q,
            json={
                "step": 3,
                "text": "生成",
                "client_id": "bad",
                "model_id": m,
                "proposal": proposal("create_plan_bundle", bad),
            },
        ).status_code
        == 422
    )
    assert c.patch(key, json={"edited_value": bad}).status_code == 422
    draft["plans"][0]["title"] = "可编辑人工基线"
    ok(c.patch(key, json={"edited_value": draft}))
    original = PlanService.create_plan
    calls = []

    def abort_second(*args):
        if calls:
            raise ValidationError(message="测试第二次写入失败")
        calls.append(True)
        return original(*args)

    with monkeypatch.context() as mp:
        mp.setattr(PlanService, "create_plan", abort_second)
        assert c.post(key + "/apply", json={}).status_code == 422
    assert not ok(c.get(p + "/plans"))["total"]
    receipt = ok(c.post(key + "/apply", json={}))
    assert receipt == ok(c.post(key + "/apply", json={}))
    assert receipt["target"]["type"] == "plan_bundle"
    ids = receipt["target"]["plan_ids"]
    assert len(ids) == ok(c.get(p + "/plans"))["total"] == 3
    assert ok(c.get("plans/" + ids[0]))["title"] == "可编辑人工基线"
    for k in ids:
        assert ok(c.get("plans/" + k))["status"] == "draft"
        ok(c.post("plans/" + k + "/freeze", json={"expected_revision": 1}))
    snap = ok(
        c.post(
            p + "/snapshots",
            json={
                "model_version_id": m,
                "conditions": {
                    "seed": 42,
                    "workloads": [
                        {
                            "task_type": "审核",
                            "business_category": "费用",
                            "count": 6,
                            "base_human_minutes": 5,
                            "base_ai_minutes": 1,
                        }
                    ],
                },
            },
        )
    )
    exp = ok(
        c.post(
            p + "/experiments",
            json={
                "model_version_id": m,
                "plan_version_ids": ids,
                "baseline_plan_version_id": ids[0],
                "snapshot_id": snap["id"],
            },
        )
    )
    path = "experiments/" + exp["id"]
    completed = finished(c, path)
    uri = path + "/insights"
    data = ok(c.get(uri))
    assert len(data["allocation_actuals"]) == len(data["human_ops_breakdown"]) == 3
    assert len(data["evidence_bank"]) == 6
    assert all(x["verified"] for x in data["human_ops_breakdown"])
    assert all(
        x["shift_budget"] is None
        for x in ok(c.get(uri + "?business_category=费用"))["cost_perspectives"]
    )
    assert c.get(uri + "?business_category=不存在").status_code == 422
    if c.app.state.settings.orchestrator == "openjiuwen":
        messages = ask(c, q, 4, experiment_id=exp["id"])
        assert any(
            s["name"] == "analyze_experiment_insights"
            for s in messages["context"]["workflow"]["steps"]
        )
    report = ok(
        c.post(
            path + "/reports",
            json={"title": "试点决策", "run_ids": [r["id"] for r in completed["runs"]]},
        )
    )
    assert all(
        t in report["body"]
        for t in ("关键发现摘要", "成本三口径说明", "按决策目标推荐方案")
    )

    @contextmanager
    def decision_endpoint(method, url, **kwargs):
        payload = kwargs["json"]
        assert payload["stream"]
        facts = json.loads(payload["messages"][1]["content"])
        assert facts["insights"]["evidence_bank"] == data["evidence_bank"]
        invalid = "本轮耗时 99999 分钟 [E99]"
        body = (
            "data: "
            + json.dumps({"choices": [{"delta": {"content": invalid}}]})
            + "\n\ndata: [DONE]\n\n"
        )
        yield httpx.Response(200, request=httpx.Request(method, url), text=body)

    monkeypatch.setattr(httpx, "stream", decision_endpoint)
    c.app.state.settings = replace(
        c.app.state.settings,
        llm_provider="http",
        llm_url="http://model.invalid",
        llm_model="test",
    )
    answer = ask(c, q, 5, experiment_id=exp["id"])
    assert "未通过核对" in answer["text"] and "E99" not in answer["text"]
    c.post("auth/logout")
    assert c.get(uri).status_code == 401
    ok(c.post("auth/register", json={**credentials, "email": "outsider@example.org"}))
    assert c.get(uri).status_code == 404
    assert c.post(key + "/apply", json={}).status_code == 404


def test_native_bundle_http(client, monkeypatch):  # noqa: F811
    pytest.importorskip("openjiuwen")
    from openjiuwen.core.foundation.tool import LocalFunction

    c = client
    p, m, q = confirmed(c)
    calls = []
    original = LocalFunction.invoke

    async def record(self, inputs, **kw):
        calls.append(set(inputs))
        return await original(self, inputs, **kw)

    monkeypatch.setattr(LocalFunction, "invoke", record)
    c.app.state.settings = replace(
        c.app.state.settings,
        llm_provider="http",
        llm_url="http://model.invalid",
        llm_model="test",
        orchestrator="openjiuwen",
    )

    @contextmanager
    def endpoint(method, url, **kwargs):
        payload = kwargs["json"]
        assert payload["stream"]
        facts = json.loads(payload["messages"][1]["content"])
        value = facts["bundle_template"]
        text = "请确认<suggestion>" + json.dumps(proposal("create_plan_bundle", value))
        body = (
            "data: "
            + json.dumps({"choices": [{"delta": {"content": text}}]})
            + "\n\ndata: [DONE]\n\n"
        )
        yield httpx.Response(200, request=httpx.Request(method, url), text=body)

    monkeypatch.setattr(httpx, "stream", endpoint)
    reply = ask(c, q, 3, model_id=m, request_plan_bundle=True)
    assert reply["actions"][0]["kind"] == "create_plan_bundle"
    assert calls == [{"model"}] + [{"model", "plan"}] * 3
    trace = reply["context"]["workflow"]
    assert trace["name"] == "plan_cocreate_flow"
    stream = c.get("messages/" + reply["id"] + "/stream").text
    assert stream.count("event: workflow") == 2 * len(trace["steps"])
    assert [s["status"] for s in trace["transitions"]] == ["running", "done"] * len(
        trace["steps"]
    )
    assert {s["type"] for s in trace["steps"]} == {"tool", "llm", "verifier"}
    assert all(
        s["duration_ms"] >= 0 and s["summary"] and s["status"] == "done"
        for s in trace["steps"]
    )
    assert not ok(c.get(p + "/plans"))["total"]


def test_orchestrator_detection(monkeypatch):
    from app.core import config

    monkeypatch.delenv("EM_ORCHESTRATOR", raising=False)
    monkeypatch.setattr(config, "find_spec", lambda name: None)
    assert config.Settings().orchestrator == "direct"
    monkeypatch.setattr(config, "find_spec", lambda name: object())
    assert config.Settings().orchestrator == "openjiuwen"
    monkeypatch.setenv("EM_ORCHESTRATOR", "direct")
    assert config.Settings().orchestrator == "direct"
