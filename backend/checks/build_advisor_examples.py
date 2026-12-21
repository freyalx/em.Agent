"""Rebuild the two synthetic, de-identified examples using actual SDK event files."""

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from live_warehouse_full import ROOT, conditions


def build(case, tasks, roles, inputs):
    from app.integrations.agentsociety.local_adapter import LocalSocietyAdapter
    from app.integrations.agentsociety.metrics import compute_run_metrics
    from app.integrations.agentsociety.schemas import SimulationRunRequest
    from app.integrations.bottleneck_advisor import aggregate_events
    from app.modules.assistant.bundles import build_plan_bundle_candidates
    from app.modules.experiments.workload import ShiftWorkload

    model = {
        "roles": [{"id": r} for r in roles],
        "capacities": dict(zip(roles, (2, 1), strict=True)),
        "rules": [
            {
                "task_type": tasks[0],
                "role_id": roles[0],
                "ai_allowed": True,
                "ai_reviewer_id": roles[1],
            },
            {
                "task_type": tasks[1],
                "role_id": roles[1],
                "ai_allowed": False,
                "human_only": True,
            },
        ],
    }
    rows = []
    baseline = None
    for key, plan in zip(
        "ABC", build_plan_bundle_candidates(model)["plans"], strict=True
    ):
        cfg = plan["config"]
        now = datetime.now(UTC)
        request = SimulationRunRequest(
            project_id=case,
            experiment_id=case,
            run_id=key,
            is_baseline=key == "A",
            model={
                **model,
                "id": "v1",
                "version": 1,
                "status": "confirmed",
                "project_id": case,
                "workflow": {},
            },
            plan={
                "id": "plan-" + key,
                "project_id": case,
                "model_version_id": "v1",
                "series_id": key,
                "previous_version_id": None,
                "title": plan["title"],
                "status": "frozen",
                "version": 1,
                "revision": 1,
                "change_note": plan["change_note"],
                "created_at": now,
                "saved_at": now,
                "config": cfg,
            },
            snapshot=inputs,
        )
        run = request.snapshot
        adapter = LocalSocietyAdapter(os.environ["EM_SOCIETY_PYTHON"])
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            submitted = adapter.submit(request, work)
            events = list(adapter.read_events(submitted))
            proof = adapter.receipt(work)
            assert proof["version"] == "2.9.3" and len(events) == proof["events"]
        if baseline is None:
            baseline = events
        metrics = compute_run_metrics(
            events,
            unit_costs=run.unit_costs,
            baseline_events=baseline,
            is_baseline=key == "A",
        )
        labor = ShiftWorkload(run.horizon_minutes)
        for e in events:
            labor.add(e)
        reviews = [e for e in events if e.event_type == "review_completed"]
        rows.append(
            {
                "run_id": key,
                "plan_version_id": request.plan.id,
                "plan_title": plan["title"],
                "status": "completed",
                "is_baseline": key == "A",
                "config": cfg,
                "events": aggregate_events(events),
                "metrics": [
                    {"metric_key": m.metric_key, "value": m.value, "unit": m.unit}
                    for m in metrics
                    if m.business_category == m.time_bucket == "ALL"
                ],
                "stages": [
                    {
                        "stage": "review",
                        "total_wait_minutes": sum(e.wait_minutes for e in reviews),
                        "longest_wait_task_id": max(
                            reviews, key=lambda e: e.wait_minutes
                        ).task_id,
                    }
                ]
                if reviews
                else [],
                "staffing": labor.estimate(
                    sum(model["capacities"].values()), run.unit_costs
                ).model_dump(),
            }
        )
    path = (
        ROOT
        / "ecosystem_assets/sandbox_bottleneck_advisor/examples"
        / (case + "_comparison.json")
    )
    path.write_text(
        json.dumps(
            {"model": model, "runs": rows, "seed": inputs["seed"]},
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        + "\n",
        encoding="utf8",
    )


if __name__ == "__main__":
    build(
        "warehouse", ["普通出库单", "易碎品出库单"], ["clerk", "reviewer"], conditions()
    )
    support = conditions()
    tasks = ["门店设备诊断", "门店权限变更"]
    support["seed"] = 17
    for w, name, n in zip(support["workloads"], tasks, [80, 15], strict=True):
        w.update(task_type=name, business_category=name, count=n)
    build("support", tasks, ["engineer", "lead"], support)
