"""Two synthetic reviewers on a disposable local competition instance (no credentials logged)."""

import argparse
import json
import time
from datetime import datetime, timezone
from uuid import uuid4

import httpx


def ok(r):
    r.raise_for_status()
    return r.json()


def seed(url):
    c = httpx.Client(base_url=url + "/api/v1/", timeout=20, trust_env=False)
    ok(
        c.post(
            "auth/register",
            json={"email": uuid4().hex + "@example.org", "password": uuid4().hex},
        )
    )
    p = "projects/" + ok(c.post("projects", json={"name": "验收 · 出库核对"}))["id"]
    doc = ok(
        c.post(
            p + "/documents", files={"file": ("制度.txt", "仓管员逐单核对".encode())}
        )
    )
    model = {
        "roles": [{"id": "staff", "name": "仓管员"}],
        "capacities": {"staff": 1},
        "workflow": {"steps": ["出库核对"]},
        "rules": [
            {
                "id": "one",
                "task_type": "出库",
                "role_id": "staff",
                "description": "仓管员逐单核对",
                "human_only": True,
                "ai_allowed": False,
            }
        ],
        "evidence": [
            {
                "document_id": doc["id"],
                "locator": "第1行",
                "quote": "仓管员逐单核对",
                "rule_id": "one",
            }
        ],
    }
    m = ok(c.post(p + "/models", json={"content": model}))["id"]
    ok(c.post("models/" + m + "/confirm", json={"expected_revision": 1}))
    plans = []
    for n in (1, 2):
        item = ok(
            c.post(
                p + "/plans",
                json={
                    "model_version_id": m,
                    "title": f"{n}人",
                    "config": {
                        "role_capacities": {"staff": n},
                        "task_allocations": [
                            {
                                "task_type": "出库",
                                "role_id": "staff",
                                "handler_type": "human",
                            }
                        ],
                    },
                },
            )
        )
        plans.append(
            ok(
                c.post(
                    "plans/" + item["id"] + "/freeze",
                    json={"expected_revision": item["revision"]},
                )
            )["id"]
        )
    snap = ok(
        c.post(
            p + "/snapshots",
            json={
                "model_version_id": m,
                "conditions": {
                    "seed": 3,
                    "horizon_minutes": 10,
                    "workloads": [
                        {
                            "task_type": "出库",
                            "business_category": "仓储",
                            "count": 12,
                            "base_human_minutes": 3,
                            "base_ai_minutes": 1,
                        }
                    ],
                },
            },
        )
    )
    return (
        c,
        p,
        {
            "model_version_id": m,
            "snapshot_id": snap["id"],
            "plan_version_ids": plans,
            "baseline_plan_version_id": plans[0],
        },
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18122)
    ap.add_argument("--seconds", type=int, default=1800)
    args = ap.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    actors = [seed(url), seed(url)]
    started = time.monotonic()
    pending = {}
    rounds = 0
    checks = 0
    previous = 0
    while True:
        elapsed = time.monotonic() - started
        if elapsed - previous > 40:
            raise RuntimeError("检测间隔超过 40 秒，无法证明连续运行。请检查电脑是否休眠。")
        previous = elapsed
        i = checks % 2
        c, p, body = actors[i]
        health = ok(c.get(url + "/health"))
        assert (
            health["orchestrator"] == "openjiuwen"
            and health["engine"] == "agentsociety"
        )
        assert ok(c.get("projects"))["total"] == 1
        assert c.get(actors[1 - i][1]).status_code == 404
        assert len(ok(c.get(p + "/plans"))["items"]) == 2
        if (
            elapsed < args.seconds
            and elapsed >= rounds * 480
            and i == rounds % 2
            and i not in pending
        ):
            exp = ok(c.post(p + "/experiments", json=body))
            pending[i] = ("experiments/" + exp["id"], elapsed)
            rounds += 1
        if i in pending:
            path, ts = pending[i]
            result = ok(c.get(path))
            assert elapsed - ts < 270 and result["status"] not in (
                "failed",
                "partial_failed",
            ), result["status"]
            if result["status"] == "completed":
                assert len(ok(c.get(path + "/comparison"))["summary"]) == 2
                for r in result["runs"]:
                    assert ok(c.get("runs/" + r["id"] + "/events"))["total"] == 36
                del pending[i]
        checks += 1
        print(
            json.dumps(
                dict(
                    at=datetime.now(timezone.utc).isoformat(),
                    elapsed=round(elapsed, 2),
                    checks=checks,
                    runs=rounds * 2,
                    pending=len(pending),
                )
            ),
            flush=True,
        )
        if elapsed >= args.seconds and not pending:
            break
        time.sleep(12)


if __name__ == "__main__":
    main()
