"""Refresh the integrated snapshot with python backend/tests/test_workspace_openapi.py."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "backend"))
from app.main import app

SNAPSHOT = ROOT / "docs" / "openapi_workspace.json"


def document():
    return (
        json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode()


def test_public_api():
    spec = app.openapi()
    assert document() == SNAPSHOT.read_bytes()
    partner = json.loads((ROOT / "docs" / "openapi_zpj.json").read_bytes())
    routes = spec["paths"]
    for path, methods in partner["paths"].items():
        for method in methods:
            assert method in routes[path]
    assert sum(len(m) for p, m in routes.items() if p.startswith("/api/v1/")) == 46
    assert spec["security"] == [{"SessionCookie": []}]
    assert routes["/api/v1/auth/register"]["post"]["security"] == []


if __name__ == "__main__":
    SNAPSHOT.write_bytes(document())
