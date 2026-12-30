"""Refresh the integrated snapshot with python backend/tests/test_workspace_openapi.py."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from app.main import app

SNAPSHOT = ROOT / "docs" / "api" / "openapi_workspace.json"


def document():
    return (
        json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode()


def test_public_api():
    spec = app.openapi()
    assert document() == SNAPSHOT.read_bytes()
    partner = json.loads((ROOT / "docs" / "api" / "openapi_zpj.json").read_bytes())
    routes = spec["paths"]
    for path, methods in partner["paths"].items():
        for method in methods:
            assert method in routes[path]
    assert sum(len(m) for p, m in routes.items() if p.startswith("/api/v1/")) == 55
    deletion = routes["/api/v1/projects/{project_id}"]["delete"]
    assert deletion.get("security", spec["security"]) == [{"SessionCookie": []}]
    assert "204" in deletion["responses"]
    pilot = routes["/api/v1/experiments/{experiment_id}/pilot-review"]
    assert set(pilot) == {"post"}
    assert pilot["post"].get("security", spec["security"]) == [{"SessionCookie": []}]
    calibration = routes["/api/v1/projects/{project_id}/calibration"]
    assert set(calibration) == {"post"}
    assert calibration["post"].get("security", spec["security"]) == [
        {"SessionCookie": []}
    ]
    review = routes["/api/v1/experiments/{experiment_id}/review"]
    assert set(review) == {"get"}
    assert review["get"].get("security", spec["security"]) == [{"SessionCookie": []}]
    assert spec["security"] == [{"SessionCookie": []}]
    assert routes["/api/v1/auth/register"]["post"]["security"] == []


if __name__ == "__main__":
    SNAPSHOT.write_bytes(document())
