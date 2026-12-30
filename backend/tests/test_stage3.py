"""Exercise the workspace-only route against persisted runner events."""

import json
import math
from pathlib import Path

import pytest
from app.modules.experiments.models import Run
from test_workspace import (  # noqa: F401
    action,
    ask,
    chat,
    client,
    credentials,
    finished,
    model,
    ok,
    project,
    upload,
)


def test_timeline(client):  # noqa: F811
    c = client
    p = project(c)
    q = chat(c, p)
    content = model(upload(c, p))
    content["roles"].append({"id": "reviewer", "name": "复核员"})
    content["capacities"]["reviewer"] = 1
    content["rules"][0]["ai_reviewer_id"] = "reviewer"
    m = ok(c.post(p + "/models", json={"content": content}))["id"]
    ok(c.post("models/" + m + "/confirm", json={"expected_revision": 1}))
    reply = ask(c, q, 3, request_plan_bundle=True, model_id=m)
    ids = ok(c.post(action(reply) + "/apply", json={}))["target"]["plan_ids"]
    for k in ids:
        ok(c.post(f"plans/{k}/freeze", json={"expected_revision": 1}))
    workload = {
        "task_type": "审核",
        "business_category": "费用",
        "count": 45,
        "base_human_minutes": 4,
        "base_ai_minutes": 1,
        "ai_error_rate": 0.4,
    }
    snap = ok(
        c.post(
            p + "/snapshots",
            json={
                "model_version_id": m,
                "conditions": {
                    "seed": 42,
                    "horizon_minutes": 20,
                    "workloads": [workload],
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
    runs = finished(c, "experiments/" + exp["id"])["runs"]
    answer = ask(c, q, 4, experiment_id=exp["id"])
    waits = []
    for run in runs:
        rid = run["id"]
        path = f"runs/{rid}/timeline"
        response = c.get(path + "?include_workflow=true")
        data = ok(response)
        assert data["workflow"] == answer["context"].get("workflow")
        assert data["plan_title"] == run["plan_title"] and data["run_id"] == rid
        assert len(data["frames"]) == 24 and len(response.content) < 80000
        with c.app.state.sessions() as db:
            rows = [
                json.loads(line)
                for line in Path(db.get(Run, rid).replay_path).read_text().splitlines()
            ]
        assert data["execution"]["events"] == len(rows)
        assert data["execution"]["scheduler"] == "mock"
        assert data["horizon_minutes"] == max(20, rows[-1]["timestamp_minutes"])
        begin = 0
        for i, frame in enumerate(data["frames"]):
            end = frame["end_minute"]
            assert frame["index"] == i and frame["start_minute"] == begin < end
            assert len(frame["recent_events"]) <= 12
            assert all(
                begin <= e["timestamp_minutes"] <= end for e in frame["recent_events"]
            )
            begin = end
            events = [r for r in rows if r["timestamp_minutes"] <= end]
            mtr = frame["cumulative_metrics"]
            arrivals = {
                r["task_id"]: r["timestamp_minutes"]
                for r in events
                if r["event_type"] == "task_created"
            }
            times = [
                r["timestamp_minutes"] - arrivals[r["task_id"]]
                for r in events
                if r["event_type"] == "task_completed"
            ]
            assert mtr["completed_tasks"] == len(times)
            assert mtr["avg_response_minutes"] == (
                pytest.approx(sum(times) / len(times)) if times else None
            )
            assert mtr["cumulative_review_wait"] == pytest.approx(
                sum(
                    e["wait_minutes"]
                    for e in events
                    if e["event_type"] == "review_completed"
                )
            )
            assert mtr["human_ops"] == sum(e["human_ops"] for e in events)
            assert mtr["ai_handled"] == sum(
                e["event_type"] == "ai_processed" for e in events
            )
            assert mtr["handoff_count"] == sum(
                e["event_type"] == "handoff_to_human" for e in events
            )
            for record in [mtr, *frame["node_states"].values()]:
                assert all(
                    v is None or math.isfinite(v) and v >= 0 for v in record.values()
                )
            work = [e for e in rows if e["event_type"] == "human_processed"]
            if "reviewer" in frame["node_states"]:
                reviewer = frame["node_states"]["reviewer"]
                assert reviewer["waiting_queue"] == sum(
                    e["timestamp_minutes"] - e["work_minutes"] - e["wait_minutes"]
                    <= end
                    < e["timestamp_minutes"] - e["work_minutes"]
                    for e in rows
                    if e["event_type"] == "review_completed"
                )
            node = frame["node_states"]["finance"]
            assert node["waiting_queue"] == sum(
                e["timestamp_minutes"] - e["work_minutes"] - e["wait_minutes"]
                <= end
                < e["timestamp_minutes"] - e["work_minutes"]
                for e in work
            )
            assert node["in_progress"] == sum(
                e["timestamp_minutes"] - e["work_minutes"]
                <= end
                < e["timestamp_minutes"]
                for e in work
            )
        assert (
            sum(
                edge["count"]
                for f in data["frames"]
                for edge in f["edge_flows"]
                if edge["target"] == "exit"
            )
            == 45
        )
        waits.append(mtr["cumulative_review_wait"])
    assert min(waits) == 0 < max(waits)
    for n in (10, 60):
        assert len(ok(c.get(path + f"?buckets={n}"))["frames"]) == n
    for n in (9, 61, "bad"):
        assert c.get(path + f"?buckets={n}").status_code == 422
    with c.app.state.sessions.begin() as db:
        db.get(Run, rid).status = "running"
    assert c.get(path).status_code == 409
    c.cookies.clear()
    assert c.get(path).status_code == 401
    ok(c.post("auth/register", json=credentials | {"email": "other@example.org"}))
    assert c.get(path).status_code == c.get("runs/unknown/timeline").status_code == 404
