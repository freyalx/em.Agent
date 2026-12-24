"""Read-only MCP integration against a synthetic local HTTP server."""

import asyncio
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from connector import server


def test_connector(monkeypatch):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            calls.append(self.path)
            assert self.headers["Cookie"] == "em_session=synthetic"
            data = {
                "projects/demo/experiments": {"total": 1},
                "models/m": {
                    "project_id": "demo",
                    "content": {"capacities": {"staff": 2}},
                    "plan_checks": {"p": {"config": {"role_capacities": {}}}},
                },
                "experiments/one": {
                    "project_id": "demo",
                    "model_version_id": "m",
                    "status": "completed",
                    "runs": [{"plan_version_id": "p"}],
                },
                "experiments/other": {"project_id": "private"},
                "experiments/one/comparison": {"summary": []},
                "experiments/one/review": {"status": "verified"},
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(data[self.path.removeprefix("/api/v1/")]).encode()
            )

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("EM_SESSION", "synthetic")
    monkeypatch.setenv("EM_PROJECT_ID", "demo")
    monkeypatch.setenv("EM_LOCAL_PORT", str(http.server_port))

    async def run():
        assert len(await server.list_tools()) == 5
        for name, payload in [
            ("list_experiments", {}),
            ("get_business_model", {"model_id": "m"}),
            ("get_comparison", {"experiment_id": "one"}),
            ("get_evidence", {"experiment_id": "one"}),
        ]:
            assert await server.call_tool(name, payload)
        output = await server.call_tool(
            "prepare_retest",
            {"experiment_id": "one", "plan_id": "p", "role_id": "staff", "capacity": 3},
        )
        assert "requires_confirmation" in str(output) and "draft" in str(output)
        with pytest.raises(Exception, match="不属于当前项目"):
            await server.call_tool("get_evidence", {"experiment_id": "other"})
        with pytest.raises(Exception, match="无效编号"):
            await server.call_tool("get_comparison", {"experiment_id": "../private"})

    try:
        asyncio.run(run())
        assert calls[-1] == "/api/v1/experiments/other"
        assert not any("private" in url for url in calls)
    finally:
        http.shutdown()
        thread.join()
        http.server_close()
