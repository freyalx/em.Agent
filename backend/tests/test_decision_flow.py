"""A real SDK, offline, public-API acceptance through both read and write barriers."""

import os
import time
from dataclasses import replace
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from app.core.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient
from test_workspace import action, ask, chat, ok, project


@pytest.mark.skipif(
    not os.getenv("TEST_SOCIETY_PYTHON"),
    reason="separate AgentSociety interpreter required",
)
@pytest.mark.parametrize("example", ["出库审核", "会议室预约"])
def test_decision_e2e(example, tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'app.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    cfg = Settings(
        engine="agentsociety",
        orchestrator="openjiuwen",
        llm_provider="offline",
        storage=tmp_path / "files",
        society_python=os.environ["TEST_SOCIETY_PYTHON"],
    )
    app = create_app(cfg)
    with TestClient(app, base_url="http://testserver/api/v1/") as c:
        p = project(c)
        docs = []
        for file in sorted((Path("examples") / example).iterdir()):
            docs.append(
                ok(
                    c.post(
                        p + "/documents", files={"file": (file.name, file.read_bytes())}
                    )
                )["id"]
            )
        m = ok(c.post(p + "/models", json={"extract": True, "document_ids": docs}))
        assert not m["issues"] and m["budget"]["requests"] == 0, m
        mid = m["id"]
        ok(c.post("models/" + mid + "/confirm", json={"expected_revision": 1}))
        q = chat(c, p)
        answer = ask(c, q, 3, "生成三套方案", model_id=mid)
        assert answer["context"]["budget"]["requests"] == 0
        assert answer["context"]["workload_basis"]
        assert len(answer["context"]["capacity_range"]) == 2
        assert (
            "最高岗位负荷"
            in answer["actions"][0]["proposed"]["plans"][1]["design_goal"]
        )
        assert answer["actions"][0]["changes"]
        card = action(answer) + "/apply"
        accepted = ok(c.post(card, json={}))
        assert ok(c.post(card, json={})) == accepted
        plans = accepted["target"]["plan_ids"]
        for key in plans:
            ok(c.post("plans/" + key + "/freeze", json={"expected_revision": 1}))
        conditions = ask(
            c, q, 4, "从资料读取条件", model_id=mid, comparison_plan_ids=plans
        )
        a = conditions["actions"][0]
        snap = ok(
            c.post(
                action(conditions) + "/apply",
                json={"expected_revision": a["base_revision"]},
            )
        )["target"]["id"]
        path = (
            "experiments/"
            + ok(
                c.post(
                    p + "/experiments",
                    json={
                        "model_version_id": mid,
                        "snapshot_id": snap,
                        "plan_version_ids": plans,
                        "baseline_plan_version_id": plans[0],
                    },
                )
            )["id"]
        )
        deadline = time.monotonic() + 220
        while time.monotonic() < deadline:
            result = ok(c.get(path))
            if result["status"] not in ("queued", "running"):
                break
            time.sleep(1)
        assert result["status"] == "completed", result
        report = ok(c.get(path + "/review"))
        assert report["status"] == "verified", report["feedback"]
        assert len(report["roles"]) == 5 and report["claims"]
        assert not report["remediation"]["recheck"] and report["rule_sources"]
        assert all(
            v["plan_version_id"] in plans and len(v["event_digest"]) == 64
            for v in report["runs"].values()
        )
        changed = ok(c.get(path + "/review?mode=changes"))
        assert {k for k, v in changed["checkpoints"].items() if not v["reused"]} == {
            "C6"
        }
        assert all(claim["direction"] != "equal" for claim in changed["claims"])
        print(
            example,
            [
                (round(r["human_minutes"]), round(r["shift_budget"], 2))
                for r in report["runs"].values()
            ],
        )
        saved = ok(
            c.post(
                path + "/reports",
                json={
                    "title": "复核摘要",
                    "run_ids": [r["id"] for r in result["runs"]],
                },
            )
        )
        assert "指标可复算" in str(saved)
        preview = ask(c, q, 4, "五角色评审", experiment_id=result["id"])
        assert (
            preview["context"]["budget"]["requests"] == 0
            and "确认五角色评审" in preview["text"]
        )
        assert not preview["actions"]
        args = {
            "step": 4,
            "client_id": "bad",
            "experiment_id": result["id"],
            "text": "确认五角色评审",
        }
        assert (
            c.post(
                q, json=args | {"comparison": {"business_category": "未知"}}
            ).status_code
            == 422
        )
        app.state.settings = replace(
            cfg, llm_provider="http", llm_model="test", llm_url="http://127.0.0.1:1"
        )
        calls = []

        def choose(settings, system, context, **kwargs):
            assert kwargs["choice"] and 0 < kwargs["timeout"] <= 60
            assert len(context["前序交付"]) == len(calls)
            calls.append(system)
            # Independent reviewer returns the second scenario for revision.
            if len(calls) == 5 and example == "会议室预约":
                yield '{"choice":"3"}'
            else:
                yield '{"choice":"1"}'

        monkeypatch.setattr("app.modules.assistant.team.complete", choose)
        monkeypatch.setenv("EM_TASK_MODEL_REQUESTS", "4")
        stopped = ask(c, q, 4, "确认五角色评审", experiment_id=result["id"])
        assert not calls and "预算" in stopped["text"]
        monkeypatch.setenv("EM_TASK_MODEL_REQUESTS", "5")
        reviewed = ask(c, q, 5, "确认五角色评审", experiment_id=result["id"])
        team = reviewed["context"]["team"]
        assert team["engine"] == "SwarmFlow" and team["skill"] == "decision-review-team"
        assert len(calls) == 5 and reviewed["context"]["budget"]["requests"] == 5
        assert len(team["handoffs"]) == 5 and not reviewed["actions"]
        assert team["metric"] == "wait_minutes"
        assert team["evidence_ids"] and all(
            k in report["evidence"] for k in team["evidence_ids"]
        )
        assert team["accepted"] is (example == "出库审核")
        if team["accepted"]:
            assert team["trial_decision"] == "budget_review"
            assert "确认增量预算" in reviewed["text"]
        else:
            assert "退回方案推演" in reviewed["text"] and "《" not in reviewed["text"]
        app.state.settings = cfg
        # Losing a replay must invalidate the cached success, including normal runs
        # with no historical calibration. Manual evidence remains accessible.
        from app.modules.experiments.replay import ReplayUnavailable

        def unavailable(*args):
            raise ReplayUnavailable("验收用回放缺失")

        monkeypatch.setattr(
            "app.modules.experiments.review.iter_run_events", unavailable
        )
        rejected = ok(c.get(path + "/review"))
        assert rejected["status"] == "returned" and not rejected["claims"]
        assert rejected["remediation"]["recheck"] == ["C4", "C5", "C6"]
        insights = ok(c.get(path + "/insights"))
        assert not insights["decision_matrix"]
        assert "回放缺失" in insights["key_findings"][0]["observation"]
        for message in ("推荐一个方案", "确认五角色评审"):
            stopped = ask(c, q, 4, message, experiment_id=result["id"])
            assert "回放缺失" in stopped["text"] and not stopped["actions"]
            assert stopped["context"]["budget"]["requests"] == 0
        blocked = ok(
            c.post(
                path + "/reports",
                json={
                    "title": "缺少依据",
                    "run_ids": [r["id"] for r in result["runs"]],
                },
            )
        )
        assert "已暂停自动推荐" in blocked["body"]
        assert "按决策目标推荐方案" not in blocked["body"]
        c.cookies.clear()
        ok(
            c.post(
                "auth/register",
                json={"email": "other@example.org", "password": "otherphrase"},
            )
        )
        assert c.get(path + "/review").status_code == 404
        assert c.post(q, json=args).status_code == 404
        entry = {
            "task_type": "测试",
            "arrived": "2025-01-01T10:00:00+08:00",
            "started": "2025-01-01T10:00:00+08:00",
            "finished": "2025-01-01T10:01:00+08:00",
        }
        assert (
            c.post(
                p + "/calibration",
                json={
                    "source": "脱敏",
                    "model_version_id": mid,
                    "baseline_plan_version_id": plans[0],
                    "validation_day": "2025-01-02",
                    "start_hour": 8,
                    "end_hour": 12,
                    "seed": 1,
                    "max_relative_error": 0.2,
                    "records": [entry, entry],
                },
            ).status_code
            == 404
        )
