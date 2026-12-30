"""One temporary project from registration to a confirmed retest, with real SDK receipts."""

import argparse
import json
import os
import sys
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient


def ok(response):
    if not response.is_success:
        raise RuntimeError(response.url.path, response.status_code, response.text[:300])
    return response.json()


def journey(client, app, port):
    c = client
    account = {"email": uuid4().hex + "@example.org", "password": uuid4().hex}
    ok(c.post("auth/register", json=account))
    c.cookies.clear()
    ok(c.post("auth/login", json=account))
    question = "如何减少出库审核等待，同时控制人工负担和预算？"
    p = (
        "projects/"
        + ok(
            c.post(
                "projects",
                json={
                    "name": "出库审核试点",
                    "draft": {
                        "question": question,
                        "scenario": "仓库出库",
                        "constraints": ["易碎品人工办理，AI 经手后逐单复核"],
                    },
                },
            )
        )["id"]
    )
    chat = (
        "conversations/" + ok(c.put(p + "/assistant/conversation"))["id"] + "/messages"
    )
    requests = 0

    def ask(step, text, **args):
        nonlocal requests
        reply = ok(
            c.post(chat, json=dict(client_id=uuid4().hex, step=step, text=text, **args))
        )["reply_id"]
        stream = c.get(f"messages/{reply}/stream")
        assert "event: done" in stream.text
        msg = ok(c.get(chat))["items"][-1]
        assert msg["status"] == "done", msg["text"]
        requests += msg["context"]["budget"]["requests"]
        return msg

    def apply(msg, *, confirm=False):
        assert msg["actions"], msg["text"]
        card = msg["actions"][0]
        action = "assistant-actions/" + card["id"] + "/apply"
        payload = (
            {"expected_revision": card["base_revision"]}
            if card["base_revision"] is not None
            else {}
        )
        if confirm:
            assert c.post(action, json=payload).status_code == 422
            assert ok(c.get(p + "/experiments"))["total"] == 1
            payload["confirm_start"] = True
        receipt = ok(c.post(action, json=payload))
        assert receipt == ok(c.post(action, json=payload))
        return receipt["target"]

    def collect(eid):
        path = "experiments/" + eid
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            exp = ok(c.get(path))
            if exp["status"] not in ("queued", "running"):
                break
            time.sleep(1)
        assert exp["status"] == "completed", exp["status"]
        assert all(r["execution"]["engine"] == "agentsociety2" for r in exp["runs"])
        check = ok(c.get(path + "/review"))
        assert check["status"] == "verified", check["feedback"]
        assert check["design"]["valid"] and check["briefs"]
        changed = ok(c.get(path + "/review?mode=changes"))
        assert all(changed["checkpoints"]["C" + str(i)]["reused"] for i in range(6))
        return exp, check

    apply(ask(1, "整理课题"))
    topic = ok(c.get(p))["draft"]
    assert (
        topic["question"] == question and topic["evaluation"] and topic["constraints"]
    )
    docs = [
        ok(c.post(p + "/documents", files={"file": (file.name, file.read_bytes())}))[
            "id"
        ]
        for file in sorted(Path("examples/出库审核").iterdir())
    ]
    model = ok(c.post(p + "/models", json={"extract": True, "document_ids": docs}))
    mid = model["id"]
    assert (
        model["content"]["evidence"]
        and not model["issues"]
        and model["budget"]["requests"] == 0
    )
    ask(2, "核对制度和权限", model_id=mid)
    ok(c.post("models/" + mid + "/confirm", json={"expected_revision": 1}))
    options = ask(3, "生成三套方案", model_id=mid)
    plans = apply(options)["plan_ids"]
    for plan in plans:
        ok(c.post("plans/" + plan + "/freeze", json={"expected_revision": 1}))
    sid = apply(ask(4, "从资料读取条件", model_id=mid, comparison_plan_ids=plans))["id"]
    eid = ok(
        c.post(
            p + "/experiments",
            json={
                "model_version_id": mid,
                "snapshot_id": sid,
                "plan_version_ids": plans,
                "baseline_plan_version_id": plans[0],
            },
        )
    )["id"]
    exp, initial = collect(eid)
    rankings = ok(c.get(f"experiments/{eid}/insights"))["decision_matrix"]
    assert rankings and all(
        "确认增量预算" in choice["pilot"]
        for choice in rankings
        if choice["run_id"] != next(r["id"] for r in exp["runs"] if r["is_baseline"])
    )
    # Synthetic records exercise the field-data boundary. They cannot authorize a rollout.
    pilot_path = f"experiments/{eid}/pilot-review"
    snapshot = exp["snapshot"]["conditions"]

    def ledger(number, wait, cost):
        return {
            "batch": f"演练-{number}",
            "plan_version_id": plans[number],
            "horizon_minutes": snapshot["horizon_minutes"],
            "currency": "CNY",
            "payroll": 1200,
            "ai_charge": cost,
            "items": [
                {
                    "task_type": t["task_type"],
                    "resolved": True,
                    "wait_minutes": wait,
                    "total_minutes": wait + 5,
                    "human_minutes": 5,
                    "review_wait_minutes": 0,
                    "human_operations": 1,
                }
                for t in snapshot["workloads"]
                for _ in range(t["count"])
            ],
        }

    pair = {
        "source": "exercise",
        "approved_shift_budget": 1205,
        "control": ledger(0, 6, 0),
        "pilot": ledger(1, 3, 10),
    }
    field = ok(c.post(pilot_path, json=pair))
    assert field["status"] == "exercise" and "超过批准上限" in field["summary"]
    assert [v["observed"] for v in field["comparisons"]] == [6, 3]
    pair["pilot"]["items"].pop()
    assert c.post(pilot_path, json=pair).status_code == 422
    ask(4, "比较三个方案", experiment_id=eid)
    assert not ask(4, "五角色评审", experiment_id=eid)["actions"]
    team = None
    if port:
        cfg = app.state.settings
        app.state.settings = replace(
            cfg,
            llm_provider="http",
            llm_url=f"http://127.0.0.1:{port}/v1/chat/completions",
            llm_model="qwen3.5:4b",
            llm_key="",
        )
        try:
            result = ask(4, "确认五角色评审", experiment_id=eid)
            team = result["context"]["team"]
            assert team["engine"] == "SwarmFlow" and len(team["handoffs"]) == 5
            team = {
                k: team[k]
                for k in ("engine", "accepted", "handoffs", "trial_decision")
                if k in team
            }
            team["answer"] = result["text"]
            if team.get("trial_decision") == "budget_review":
                assert "整班预算" in team["answer"] and "确认增量预算" in team["answer"]
        finally:
            app.state.settings = cfg
    test = ask(5, "复验复核瓶颈", experiment_id=eid)
    child = apply(test, confirm=True)["id"]
    retest, review = collect(child)
    assert retest["parent_experiment_id"] == eid and retest["snapshot_id"] == sid
    assert len(retest["runs"]) == 2 and len(exp["runs"]) == 3
    reference = next(r for r in retest["runs"] if r["is_baseline"])
    source = next(
        r for r in exp["runs"] if r["plan_version_id"] == reference["plan_version_id"]
    )
    assert reference["execution"]["reused_from_run_id"] == source["id"]
    assert (
        review["runs"][reference["id"]]["event_digest"]
        == initial["runs"][source["id"]]["event_digest"]
    )
    assert all(
        not r["execution"].get("reused_from_run_id")
        for r in retest["runs"]
        if not r["is_baseline"]
    )
    assert ok(c.get(p + "/experiments"))["total"] == 2
    feedback = ask(5, "是否支持原假设", experiment_id=child)
    assert not feedback["actions"] and review["retest_result"] in feedback["text"], (
        feedback["text"]
    )
    saved = ok(
        c.post(
            f"experiments/{child}/reports",
            json={
                "title": "复核容量试点",
                "run_ids": [r["id"] for r in retest["runs"]],
            },
        )
    )
    assert review["retest_result"] in saved["body"] and "试点判断" in saved["body"]
    assert ok(c.get("reports/" + saved["id"]))["body"] == saved["body"]
    assert requests == (5 if port else 0)
    return {
        "topic": topic,
        "sources": len(docs),
        "rules": len(model["content"]["rules"]),
        "plans": [r["plan_title"] for r in exp["runs"]],
        "primary_metric": initial["design"]["objective"],
        "pilot_exercise": field["summary"],
        "missing_item_rejected": True,
        "measured": {
            r["plan_title"]: {
                key: initial["runs"][r["id"]][key]
                for key in (
                    "wait_minutes",
                    "response_time_minutes",
                    "resolution_rate",
                    "human_minutes",
                    "operating_cost",
                    "shift_budget",
                )
            }
            for r in exp["runs"]
        },
        "briefs": [b["reason"] for b in initial["briefs"]],
        "ranking_limits": [choice["pilot"] for choice in rankings],
        "retested_plan": next(
            r["plan_title"] for r in retest["runs"] if r["is_baseline"]
        ),
        "team": team,
        "SDK_runs": sum(
            not r["execution"].get("reused_from_run_id")
            for r in exp["runs"] + retest["runs"]
        ),
        "reference_reused": bool(reference["execution"].get("reused_from_run_id")),
        "confirmation_checked": True,
        "same_snapshot": True,
        "result": review["retest_result"],
        "advice": review["briefs"][0]["reason"],
        "report_reopened": True,
        "model_requests": requests,
    }


@contextmanager
def database(folder, postgres):
    if not postgres:
        yield f"sqlite:///{folder}/journey.db"
        return
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    from sqlalchemy.schema import CreateSchema, DropSchema

    target = make_url(os.environ["TEST_POSTGRES_URL"])
    if target.get_backend_name() != "postgresql":
        raise ValueError("请指定独立的 PostgreSQL 测试库")
    target = target.set(drivername="postgresql+psycopg")
    admin = create_engine(target)
    schema = "journey_" + uuid4().hex
    with admin.begin() as conn:
        conn.execute(CreateSchema(schema))
    try:
        scoped = target.update_query_dict({"options": f"-csearch_path={schema}"})
        yield scoped.render_as_string(hide_password=False)
    finally:
        with admin.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True))
        admin.dispose()


def main():
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root / "backend"), str(root)]
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--postgres",
        action="store_true",
        help="在 TEST_POSTGRES_URL 的临时 schema 中执行",
    )
    parser.add_argument("--local-qwen-port", type=int)
    args = parser.parse_args()
    with TemporaryDirectory() as d, database(d, args.postgres) as url:
        os.environ.update(
            DATABASE_URL=url,
            EM_LLM_PROVIDER="offline",
            EM_CODEX_BIN="/bin/false",
        )
        from app.core.config import Settings
        from app.main import create_app

        command.upgrade(Config("alembic.ini"), "head")
        app = create_app(
            Settings(
                engine="agentsociety",
                orchestrator="openjiuwen",
                llm_provider="offline",
                storage=Path(d) / "files",
            )
        )
        with TestClient(app, base_url="http://testserver/api/v1/") as client:
            print(
                json.dumps(
                    journey(client, app, args.local_qwen_port), ensure_ascii=False
                )
            )


if __name__ == "__main__":
    main()
