"""Read-only MCP integration against a synthetic local HTTP server."""

import asyncio
import json
import sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from connector import server


@pytest.fixture
def local_server(monkeypatch):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            calls.append(self.path)
            assert self.headers["Cookie"] == "em_session=synthetic"
            data = {
                "projects/demo/experiments": {
                    "items": [{"id": "one", "project_id": "demo", "model_version_id": "m", "status": "completed"}],
                    "total": 1, "page": 1, "page_size": 20,
                },
                "models/m": {
                    "project_id": "demo",
                    "content": {"capacities": {"staff": 2}},
                    "plan_checks": {"p": {"config": {"role_capacities": {}}, "valid": True, "issues": []}},
                },
                "experiments/one": {
                    "project_id": "demo",
                    "model_version_id": "m",
                    "status": "completed",
                    "runs": [{"plan_version_id": "p"}],
                },
                "experiments/other": {"project_id": "private"},
                "experiments/one/comparison": {
                    "experiment_id": "one", "project_id": "demo", "summary": [], "stage_distribution": [],
                },
                "experiments/one/review": {
                    "experiment_id": "one", "status": "verified", "feedback": [], "rule_sources": [],
                },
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

    try:
        yield calls, http.server_port
    finally:
        http.shutdown()
        thread.join()
        http.server_close()


def test_connector(local_server):
    calls, _ = local_server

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

    asyncio.run(run())
    assert calls[-1] == "/api/v1/experiments/other"
    assert not any("private" in url for url in calls)


def test_published_calls_over_stdio(local_server):
    calls, port = local_server
    root = Path(__file__).resolve().parent
    examples = json.loads((root / "examples/sample_calls.json").read_text(encoding="utf8"))
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", str(root / "connector.py")],
        env={"EM_SESSION": "synthetic", "EM_PROJECT_ID": "demo", "EM_LOCAL_PORT": str(port)},
    )

    async def replay():
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            assert len(examples) == 6 and len(tools) == 5
            assert {t.name for t in tools} == {
                row["request"]["name"] for row in examples if "response" in row
            }
            for row in examples:
                result = await client.call_tool(**row["request"])
                if "error" in row:
                    assert result.isError and row["error"] in result.content[0].text
                else:
                    assert not result.isError
                    assert json.loads(result.content[0].text) == row["response"]

    asyncio.run(replay())
    assert calls[-1] == "/api/v1/experiments/other"
    assert "/api/v1/experiments/other/review" not in calls
