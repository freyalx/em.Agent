"""Opt-in isolated warehouse and meeting room regressions with real Codex, openJiuwen and AgentSociety."""

import os
import sys
import tempfile
import time
from argparse import ArgumentParser
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from app.core.config import Settings
from app.main import create_app

EXAMPLES = ROOT / "examples"


def ok(r):
    assert r.is_success, (r.status_code, r.text[:480])
    return r.json()


def check(c, scenario):
    if scenario == "rooms":
        name = "会议室预约"
        question = "会议室预约高峰能否让AI先核对例会申请，减少人工工作量？"
        excluded = ("出库", "仓储", "客服")
    else:
        name = "出库审核"
        question = "出库单引入 AI 预审，能否在满足仓库审核制度的前提下缩短办结时间？"
        excluded = ("会议室", "客服")
    folder = EXAMPLES / name
    policy = (folder / (name + "制度.txt")).read_text(encoding="utf8").strip()
    table = (folder / (name + "业务量.csv")).read_text(encoding="utf8").strip()
    tasks = [line.split(",") for line in table.splitlines()[1:]]
    eligible, manual = [row[0] for row in tasks]
    ok(
        c.post(
            "auth/register",
            json={"email": "stock@example.org", "password": uuid4().hex},
        )
    )
    project = ok(
        c.post(
            "projects", json={"name": name + "联调", "draft": {"question": question}}
        )
    )
    p = "projects/" + project["id"]
    docs = []
    for filename, data in [(name + "制度.txt", policy), (name + "业务量.csv", table)]:
        doc = ok(c.post(p + "/documents", files={"file": (filename, data.encode())}))
        assert doc["status"] == "ready"
        docs.append(doc["id"])
    conv = ok(c.put(p + "/assistant/conversation"))
    chat = f"conversations/{conv['id']}/messages"

    def ask(step, text, **target):
        response = ok(
            c.post(
                chat,
                json=dict(
                    step=step,
                    text=text,
                    client_id=uuid4().hex,
                    document_ids=docs,
                    **target,
                ),
            )
        )
        stream = c.get(f"messages/{response['reply_id']}/stream")
        reply = ok(c.get(chat))["items"][-1]
        print("ANSWER", step, reply["text"], flush=True)
        assert "event: workflow" in stream.text and "event: done" in stream.text
        trace = reply["context"]["workflow"]
        assert trace["provider"] == "openJiuwen" and trace["plan"] == [
            s["name"] for s in trace["steps"] if s["status"] == "done"
        ]
        assert not any(w in reply["text"] for w in excluded)
        return reply

    draft = ask(
        1,
        "按照本项目制度和业务量表整理课题。给我可采纳的建议，明确当前场景、目标、评估重点和限制。",
    )["actions"][0]
    topic = draft["proposed"]
    print("TOPIC", topic, flush=True)
    assert draft["kind"] == "edit_topic" and topic["goals"] and topic["evaluation"]
    assert manual[:2] in str(topic["constraints"]) and not any(
        w in str(topic) for w in excluded
    )
    assert not ok(c.get(p))["draft"]["goals"]
    ok(
        c.post(
            f"assistant-actions/{draft['id']}/apply",
            json={"expected_revision": project["revision"]},
        )
    )
    model = ok(c.post(p + "/models", json={"extract": True, "document_ids": docs}))
    body = model["content"]
    print("MODEL", body["summary"], body["capacities"], model["issues"], flush=True)
    assert not model["issues"]
    rules = {r["task_type"]: r for r in body["rules"]}
    assert set(rules) == {eligible, manual}
    person = rules[eligible]["role_id"]
    reviewer = rules[manual]["role_id"]
    assert body["capacities"] == {person: 2, reviewer: 1}
    assert rules[eligible]["ai_reviewer_id"] == reviewer
    assert rules[manual]["human_only"] and not rules[manual]["ai_allowed"]
    mid = model["id"]
    ok(c.post(f"models/{mid}/confirm", json={"expected_revision": model["revision"]}))
    versions = []
    for ai in (False, True):
        config = dict(
            task_allocations=[
                dict(
                    task_type=eligible,
                    role_id=person,
                    handler_type="ai" if ai else "human",
                    ai_share=int(ai),
                ),
                dict(task_type=manual, role_id=reviewer, handler_type="human"),
            ],
            review_rules=(
                [
                    dict(
                        name="AI 单据复核",
                        trigger="ai_handled",
                        reviewer_role_id=reviewer,
                    )
                ]
                if ai
                else []
            ),
        )
        plan = ok(
            c.post(
                p + "/plans",
                json={
                    "title": "AI 预审" if ai else "人工审核",
                    "config": config,
                    "model_version_id": mid,
                },
            )
        )
        if ai:
            response = ask(
                3,
                f"{manual}允许 AI 预审吗？请给出依据。只回答，不改方案。",
                plan_id=plan["id"],
            )
            assert not response["actions"] and any(
                w in response["text"]
                for w in ["禁止", "不允许", "不能", "仅限", "不得", "人工"]
            )
        versions.append(
            ok(
                c.post(
                    f"plans/{plan['id']}/freeze",
                    json={"expected_revision": plan["revision"]},
                )
            )["id"]
        )

    conditions = dict(
        seed=42,
        horizon_minutes=int(tasks[0][6]) * 60,
        unit_costs={
            "human_hourly_cost": float(tasks[0][7]),
            "default_ai_unit_cost": float(tasks[0][8]),
        },
        workloads=[
            dict(
                task_type=t[0],
                business_category=t[0],
                count=int(t[1]),
                base_human_minutes=float(t[2]),
                base_ai_minutes=float(t[3]) or float(t[2]),
                ai_error_rate=float(t[4]) / 100,
                review_minutes=float(t[5]),
            )
            for t in tasks
        ],
    )
    sid = ok(
        c.post(
            p + "/snapshots", json={"model_version_id": mid, "conditions": conditions}
        )
    )["id"]
    exp = ok(
        c.post(
            p + "/experiments",
            json=dict(
                model_version_id=mid,
                snapshot_id=sid,
                plan_version_ids=versions,
                baseline_plan_version_id=versions[0],
            ),
        )
    )
    uri = "experiments/" + exp["id"]
    timeout = time.monotonic() + 360
    while exp["status"] in ("running", "queued"):
        assert time.monotonic() < timeout
        time.sleep(1)
        exp = ok(c.get(uri))
    assert exp["status"] == "completed", exp["runs"]
    for run in exp["runs"]:
        proof = run["execution"]
        print("ENGINE", run["plan_title"], proof, flush=True)
        assert proof["engine"] == "agentsociety2" and proof["steps"] > 0
        assert ok(c.get("runs/" + run["id"] + "/events"))["total"] == proof["events"]
    result = ok(c.get(uri + "/comparison"))
    rows = result["summary"]
    charges = [r["staffing"] for r in result["stage_distribution"]]
    print("SHIFT", charges, flush=True)
    assert all(
        b["people"] == 3
        and b["shift_payroll"] == 3 * int(tasks[0][6]) * float(tasks[0][7])
        for b in charges
    )
    assert charges[0]["ai_charge"] == 0
    assert charges[1]["ai_charge"] == round(int(tasks[0][1]) * float(tasks[0][8]), 2)
    for item in rows:
        print(
            "RESULT",
            item["plan_title"],
            [(m["metric_key"], m["value"]) for m in item["metrics"]],
            flush=True,
        )
    reply = ask(
        4,
        "两组方案的平均办结时长分别是多少？只根据本轮的全部任务回答，并提醒我成本有什么限制。",
        experiment_id=exp["id"],
    )
    assert not reply["actions"]
    if scenario == "rooms":
        subset = ask(
            4,
            "按当前筛选，两个方案各有多少张申请？只报告当前类别与样本量。",
            experiment_id=exp["id"],
            comparison={"business_category": manual},
        )
        assert (
            manual in subset["text"]
            and "12" in subset["text"]
            and "66" not in subset["text"]
        )
        source = next(r for r in exp["runs"] if r["plan_version_id"] == versions[1])
        stages = next(
            s["stages"]
            for s in result["stage_distribution"]
            if s["run_id"] == source["id"]
        )
        print(
            "WAIT", [(s["stage"], s["total_wait_minutes"]) for s in stages], flush=True
        )
        assert any(
            s["stage"] == "review" and s["total_wait_minutes"] > 0 for s in stages
        )
        review = ask(
            5,
            "为什么人工工时减少了，办结反而慢了？请引用本轮复核等待数据，给出只把行政主管从1人增加为2人的复验卡，与当前 AI 预审方案相比。",
            experiment_id=exp["id"],
            run_id=source["id"],
            events={"stage": "review", "page_size": 8},
        )
        assert "复核" in review["text"] and len(review["actions"]) == 1
        action = review["actions"][0]
        spec = action["proposed"]
        change = spec["single_change"]
        assert (
            spec["base_plan_version_id"] == versions[1] and spec["compare_with_source"]
        )
        assert change["path"] == "role_capacities." + reviewer and (
            change["old_value"],
            change["new_value"],
        ) == (1, 2)
        assert ok(c.get(p + "/experiments"))["total"] == 1
        child = ok(
            c.post(
                f"assistant-actions/{action['id']}/apply", json={"confirm_start": True}
            )
        )["target"]["id"]
        followup = "experiments/" + child
        deadline = time.monotonic() + 360
        while time.monotonic() < deadline:
            final = ok(c.get(followup))
            if final["status"] not in ("queued", "running"):
                break
            time.sleep(1)
        assert (
            final["status"] == "completed"
            and final["parent_experiment_id"] == exp["id"]
        )
        assert (
            final["snapshot_id"] == exp["snapshot_id"]
            and final["baseline_plan_version_id"] == versions[1]
        )
        checked = ok(c.get(followup + "/comparison"))
        budgets = [stage["staffing"] for stage in checked["stage_distribution"]]
        print(
            "RETEST",
            [(b["people"], b["shift_budget"]) for b in budgets],
            [
                (m["value"])
                for r in checked["summary"]
                for m in r["metrics"]
                if m["metric_key"] == "response_time_minutes"
            ],
            flush=True,
        )
        assert [b["people"] for b in budgets] == [3, 4] and budgets[1][
            "shift_budget"
        ] - budgets[0]["shift_budget"] == 165
        report = ok(
            c.post(
                followup + "/reports",
                json={
                    "title": "主管复核排班复验",
                    "run_ids": [r["id"] for r in final["runs"]],
                },
            )
        )
        assert ok(c.get("me/reports"))["items"][0]["id"] == report["id"]
    print("PASS", scenario)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument(
        "--scenario", choices=["warehouse", "rooms"], default="warehouse"
    )
    args = parser.parse_args()
    if not os.environ.get("EM_SOCIETY_PYTHON"):
        raise SystemExit("Provide EM_SOCIETY_PYTHON first")
    with tempfile.TemporaryDirectory() as folder:
        os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(folder) / "test.db")
        command.upgrade(Config("alembic.ini"), "head")
        cfg = Settings(
            storage=Path(folder) / "files",
            secure_cookie=False,
            llm_provider="codex_cli",
            engine="agentsociety",
            orchestrator="openjiuwen",
        )
        with TestClient(
            create_app(cfg),
            base_url="http://127.0.0.1/api/v1/",
            client=("127.0.0.1", 41000),
        ) as client:
            check(client, args.scenario)
