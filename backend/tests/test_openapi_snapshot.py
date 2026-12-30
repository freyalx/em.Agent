"""Run python backend/tests/test_openapi_snapshot.py to regenerate the handoff."""

import json
import sys
from pathlib import Path

from fastapi import FastAPI

sys.path[:0] = [str(Path(__file__).resolve().parents[i]) for i in (1, 2)]
from app.modules.experiments.router import router as experiments
from app.modules.plans.router import router as plans
from app.modules.reports.router import router as reports

del sys.path[:2]

SNAPSHOT = Path(__file__).resolve().parents[2] / "docs/api/openapi_zpj.json"
EXPECTED = {
    ("GET", "/api/v1/projects/{project_id}/plans"),
    ("POST", "/api/v1/projects/{project_id}/plans"),
    ("GET", "/api/v1/plans/{plan_id}"),
    ("PATCH", "/api/v1/plans/{plan_id}"),
    ("POST", "/api/v1/plans/{plan_id}/freeze"),
    ("GET", "/api/v1/plans/{plan_id}/export"),
    ("POST", "/api/v1/projects/{project_id}/snapshots"),
    ("GET", "/api/v1/projects/{project_id}/experiments"),
    ("POST", "/api/v1/projects/{project_id}/experiments"),
    ("GET", "/api/v1/experiments"),
    ("GET", "/api/v1/experiments/{experiment_id}"),
    ("GET", "/api/v1/experiments/{experiment_id}/comparison"),
    ("GET", "/api/v1/runs/{run_id}/events"),
    ("POST", "/api/v1/experiments/{experiment_id}/retests"),
    ("GET", "/api/v1/experiments/{experiment_id}/findings"),
    ("POST", "/api/v1/experiments/{experiment_id}/findings"),
    ("POST", "/api/v1/experiments/{experiment_id}/reports"),
    ("GET", "/api/v1/reports/{report_id}"),
    ("GET", "/api/v1/me/reports"),
}


def generate_openapi() -> dict:
    app = FastAPI(title="AI 入企沙盘 · 师兄侧业务接口", version="0.3.0-zpj")
    for router in (plans, experiments, reports):
        app.include_router(router)
    return app.openapi()


def serialize(spec: dict) -> str:
    return json.dumps(spec, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def test_snapshot_matches_live_routers():
    assert serialize(generate_openapi()).encode("utf-8") == SNAPSHOT.read_bytes()


def test_all_operations():
    paths = generate_openapi()["paths"]
    operations = {
        (method.upper(), path) for path, methods in paths.items() for method in methods
    }
    assert all(path.startswith("/api/v1/") for path in paths)
    assert len(operations) == 19
    assert operations == EXPECTED


def test_response_components():
    spec = generate_openapi()
    assert {
        "ErrorBody",
        "PlanDetail",
        "ExperimentDetail",
        "ExperimentComparisonResponse",
        "ReportDetail",
        "ReportPage",
    } <= spec["components"]["schemas"].keys()
    for path, status, component in [
        ("/api/v1/plans/{plan_id}", "200", "PlanDetail"),
        ("/api/v1/experiments/{experiment_id}", "200", "ExperimentDetail"),
        (
            "/api/v1/experiments/{experiment_id}/comparison",
            "200",
            "ExperimentComparisonResponse",
        ),
        ("/api/v1/me/reports", "200", "ReportPage"),
        ("/api/v1/reports/{report_id}", "200", "ReportDetail"),
        ("/api/v1/reports/{report_id}", "404", "ErrorBody"),
    ]:
        content = spec["paths"][path]["get"]["responses"][status]["content"]
        assert (
            content["application/json"]["schema"]["$ref"]
            == f"#/components/schemas/{component}"
        )


if __name__ == "__main__":
    SNAPSHOT.write_bytes(serialize(generate_openapi()).encode("utf-8"))
