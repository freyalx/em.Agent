"""Run all seven warehouse checks from the repository root in a disposable database."""

import csv
import json
import os
import time
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from isolated import ROOT, ask, ok, workspace
from sqlalchemy import select


def record(step, **fields):
    print(
        json.dumps({"step": step, **fields}, ensure_ascii=False, allow_nan=False),
        flush=True,
    )


def account():
    return {"email": uuid4().hex + "@example.org", "password": uuid4().hex}


def setup(c):
    credentials = account()
    ok(c.post("auth/register", json=credentials))
    c.post("auth/logout").raise_for_status()
    ok(c.post("auth/login", json=credentials))
    project = ok(
        c.post(
            "projects",
            json={
                "name": "出库审核验收",
                "draft": {
                    "question": "现有人员编制下，引入AI预审能否缩短出库单办结时间？"
                },
            },
        )
    )
    p = "projects/" + project["id"]
    folder = ROOT / "examples" / "出库审核"
    docs = {}
    for name in ("出库审核制度.txt", "出库审核业务量.csv"):
        doc = ok(
            c.post(
                p + "/documents", files={"file": (name, (folder / name).read_bytes())}
            )
        )
        assert doc["status"] == "ready"
        docs[doc["id"]] = name
    chat = (
        "conversations/" + ok(c.put(p + "/assistant/conversation"))["id"] + "/messages"
    )
    record(1, documents=list(docs.values()))
    return p, chat, docs


def extract(c, p, chat, docs):
    from app.modules.modeling.models import EvidenceRef

    # Let the actual project assistant select sources. Extraction accepts explicit IDs.
    reply = ask(c, chat, 2, "请简述已挂载资料中的两种出库单及其岗位，暂不修改。")
    ids = reply["context"]["document_ids"]
    assert set(ids) == set(docs)
    item = ok(c.post(p + "/models", json={"extract": True, "document_ids": ids}))
    assert not item["issues"], item["issues"]
    mid = item["id"]
    body = item["content"]
    rules = {r["task_type"]: r for r in body["rules"]}
    manual, eligible = rules["易碎品出库单"], rules["普通出库单"]
    reviewer = manual["role_id"]
    assert manual["human_only"] and not manual["ai_allowed"]
    assert eligible["ai_allowed"] and eligible["ai_reviewer_id"] == reviewer
    assert body["capacities"] == {reviewer: 1, eligible["role_id"]: 2}
    fragments = {key: ok(c.get(f"documents/{key}/fragments"))["items"] for key in ids}
    with c.app.state.sessions() as db:
        refs = db.scalars(select(EvidenceRef).where(EvidenceRef.model_id == mid)).all()
        assert refs and len(refs) == len(body["evidence"])
        assert {r.rule_id for r in refs} == {r["id"] for r in rules.values()}
        for ref in refs:
            assert ref.quote and any(
                row["locator"] == ref.locator and ref.quote in row["text"]
                for row in fragments[ref.document_id]
            )
        sources = [(docs[r.document_id], r.locator) for r in refs]
    ok(c.post(f"models/{mid}/confirm", json={"expected_revision": item["revision"]}))
    record(
        2,
        attached=len(ids),
        evidence_refs=len(refs),
        sources=sources,
        staff=body["capacities"],
    )
    return mid, body, reviewer


def plans(c, p, chat, mid, body):
    from app.integrations.plan_guard import check_plan

    reply = ask(
        c,
        chat,
        3,
        "按模板生成三套候选方案，保留题设比例与岗位，供我确认。",
        model_id=mid,
        request_plan_bundle=True,
    )
    trace = reply["context"]["workflow"]
    assert trace["name"] == "plan_cocreate_flow" and trace["version"] == "0.1.22"
    assert (
        "build_plan_bundle_candidates" in trace["plan"]
        and "check_business_plan · 建议配置" in trace["plan"]
    )
    (card,) = reply["actions"]
    assert card["kind"] == "create_plan_bundle" and card["status"] == "pending"
    candidates = card["proposed"]["plans"]
    assert len(candidates) == 3 and ok(c.get(p + "/plans"))["total"] == 0
    for candidate in candidates:
        assert (
            candidate["guard_check"]["valid"]
            and check_plan(body, candidate["config"])["valid"]
        )
    receipt = ok(c.post(f"assistant-actions/{card['id']}/apply", json={}))
    versions = {}
    for key in receipt["target"]["plan_ids"]:
        path = "plans/" + key
        plan = ok(c.get(path))
        assert plan["status"] == "draft"
        config = plan["config"]
        assert check_plan(body, config)["valid"]
        shares = {a["task_type"]: a["ai_share"] for a in config["task_allocations"]}
        assert shares["易碎品出库单"] == 0
        frozen = ok(
            c.post(path + "/freeze", json={"expected_revision": plan["revision"]})
        )
        assert frozen["status"] == "frozen"
        versions[shares["普通出库单"]] = frozen["id"]
    assert set(versions) == {0, 1, 0.5}
    record(
        3,
        workflow=trace["name"],
        version=trace["version"],
        steps=trace["steps"],
        shares=list(versions),
    )
    return versions


def conditions():
    with (ROOT / "examples/出库审核/出库审核业务量.csv").open(
        encoding="utf-8-sig"
    ) as stream:
        rows = list(csv.DictReader(stream))
    return {
        "seed": 42,
        "horizon_minutes": int(rows[0]["到达小时"]) * 60,
        "unit_costs": {
            "human_hourly_cost": float(rows[0]["人工时薪"]),
            "default_ai_unit_cost": float(rows[0]["AI单价"]),
        },
        "workloads": [
            {
                "task_type": t["任务类型"],
                "business_category": t["任务类型"],
                "count": int(t["单量"]),
                "base_human_minutes": float(t["人工分钟"]),
                "base_ai_minutes": float(t["AI分钟"]) or float(t["人工分钟"]),
                "ai_error_rate": float(t["转人工百分比"]) / 100,
                "review_minutes": float(t["复核分钟"]),
            }
            for t in rows
        ],
    }


def finish(c, exp, snapshot, step):
    from app.modules.experiments.models import Run

    path = "experiments/" + exp["id"]
    start = time.monotonic()
    while exp["status"] in ("running", "queued"):
        if time.monotonic() - start > 420:
            raise TimeoutError("仿真未按时结束")
        time.sleep(1)
        exp = ok(c.get(path))
    assert exp["snapshot_id"] == snapshot and exp["status"] == "completed"
    receipts = {}
    with c.app.state.sessions() as db:
        for run in exp["runs"]:
            rid = run["id"]
            row = db.get(Run, rid)
            root = Path(row.run_dir)
            proof = json.loads((root / "execution.json").read_text())
            assert proof["engine"] == "agentsociety2" and proof["version"] == "2.9.3"
            assert proof["run_id"] == rid and proof["steps"] > 0
            assert all(proof[k] == v for k, v in run["execution"].items())
            assert (
                proof["events"]
                == len((root / "events.jsonl").read_bytes().splitlines())
                == ok(c.get(f"runs/{rid}/events"))["total"]
            )
            receipts[run["plan_title"]] = proof
    record(
        step,
        snapshot=snapshot,
        experiment=exp["id"],
        seconds=round(time.monotonic() - start, 2),
        receipts=receipts,
    )
    return exp, path


def inspect_runs(c, exp, path, step):
    insights = ok(c.get(path + "/insights"))
    ops = {r["run_id"]: r for r in insights["human_ops_breakdown"]}
    costs = {r["run_id"]: r for r in insights["cost_perspectives"]}
    values = {}
    for run in exp["runs"]:
        rid = run["id"]
        response = c.get(f"runs/{rid}/timeline")
        data = ok(response)
        frames = data["frames"]
        assert (
            len(frames) == 24
            and data["execution"]["events"] == run["execution"]["events"]
        )
        total = frames[-1]["cumulative_metrics"]
        row = next(
            e
            for e in insights["evidence_bank"].values()
            if e["source"] == "comparison" and e["run_id"] == rid
        )
        human = ops[rid]
        assert (
            human["verified"]
            and sum(human[k] for k in ("manual", "handoff", "review", "other"))
            == total["human_ops"]
            == row["metrics"]["human_operations"]
        )
        assert all(
            costs[rid][k] is not None
            for k in ("operating_cost", "shift_budget", "released_hours")
        )
        assert (
            total["completed_tasks"] == 120
            and round(total["avg_response_minutes"], 6)
            == row["metrics"]["response_time_minutes"]
        )
        assert abs(total["cumulative_review_wait"] - row["wait_minutes"]) < 1e-6
        values[run["plan_version_id"]] = total
        record(
            step,
            title=run["plan_title"],
            frames=len(frames),
            bytes=len(response.content),
            totals=total,
            ops=human,
            cost=costs[rid],
        )
    return insights, values


def check(c):
    p, chat, docs = setup(c)
    mid, body, reviewer = extract(c, p, chat, docs)
    versions = plans(c, p, chat, mid, body)
    sid = ok(
        c.post(
            p + "/snapshots", json={"model_version_id": mid, "conditions": conditions()}
        )
    )["id"]
    experiment = ok(
        c.post(
            p + "/experiments",
            json={
                "model_version_id": mid,
                "snapshot_id": sid,
                "plan_version_ids": list(versions.values()),
                "baseline_plan_version_id": versions[0],
            },
        )
    )
    parent, path = finish(c, experiment, sid, 4)
    assert {r["plan_version_id"] for r in parent["runs"]} == set(versions.values())
    info, original = inspect_runs(c, parent, path, 5)
    kinds = {f["kind"] for f in info["key_findings"]}
    assert {"time", "wait", "ops", "tradeoff"} <= kinds
    assert all(
        set(f["evidence_ids"]) <= info["evidence_bank"].keys()
        for f in info["key_findings"]
    )
    record(
        5,
        findings=sorted(kinds),
        evidence=len(info["evidence_bank"]),
        recommendations=[(r["goal"], r["plan_title"]) for r in info["decision_matrix"]],
    )
    payload = next(
        f["suggested_retest"] for f in info["key_findings"] if f["kind"] == "wait"
    )
    change = payload["single_change"]
    source = payload["base_plan_version_id"]
    assert source == versions[1] and payload["compare_with_source"]
    assert change["path"] == "role_capacities." + reviewer and (
        change["old_value"],
        change["new_value"],
    ) == (1, 2)
    assert ok(c.get(p + "/experiments"))["total"] == 1
    child, follow = finish(c, ok(c.post(path + "/retests", json=payload)), sid, 6)
    assert (
        child["parent_experiment_id"] == parent["id"]
        and child["baseline_plan_version_id"] == source
    )
    assert len(child["runs"]) == 2
    configs = [
        ok(c.get("plans/" + r["plan_version_id"]))["config"] for r in child["runs"]
    ]
    assert [cfg["role_capacities"].pop(reviewer) for cfg in configs] == [
        1,
        2,
    ] and configs[0] == configs[1]
    _, values = inspect_runs(c, child, follow, 6)
    assert values.pop(source) == original[source]
    (after,) = values.values()
    record(6, change=change, before=original[source], after=after)
    report = ok(
        c.post(
            follow + "/reports",
            json={
                "title": "出库审核单因素复验",
                "run_ids": [r["id"] for r in child["runs"]],
                "summary_text": change["reason"],
            },
        )
    )
    detail = "reports/" + report["id"]
    assert all(
        k in report["body"]
        for k in (
            "AgentSociety 2.9.3",
            "关键发现摘要",
            "成本三口径说明",
            "按决策目标推荐方案",
        )
    )
    assert ok(c.get("me/reports"))["items"][0]["id"] == report["id"]
    assert ok(c.get(detail)) == report
    paths = [p, p + "/plans", p + "/experiments", chat, "models/" + mid, detail]
    paths.extend(f"documents/{doc}/fragments" for doc in docs)
    for exp, uri in [(parent, path), (child, follow)]:
        paths.extend(
            uri + suffix for suffix in ("", "/comparison", "/insights", "/findings")
        )
        for run in exp["runs"]:
            paths.extend(
                [
                    "plans/" + run["plan_version_id"],
                    "runs/" + run["id"] + "/timeline",
                    "runs/" + run["id"] + "/events",
                ]
            )
    c.post("auth/logout").raise_for_status()
    ok(c.post("auth/register", json=account()))
    assert ok(c.get("me/reports"))["total"] == 0
    for target in set(paths):
        assert c.get(target).status_code == 404, target
    record(
        7,
        report_chars=len(report["body"]),
        report_sha256=sha256(report["body"].encode()).hexdigest(),
        isolated_paths=len(set(paths)),
        status="PASS",
    )


if __name__ == "__main__":
    if not __debug__ or not os.getenv("EM_SOCIETY_PYTHON"):
        raise SystemExit("请配置 EM_SOCIETY_PYTHON 且不要禁用断言")
    with workspace("codex_cli", "agentsociety") as client:
        check(client)
