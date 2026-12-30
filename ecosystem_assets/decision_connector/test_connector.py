"""Read-only MCP integration against a synthetic local HTTP server."""

import asyncio
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from uuid import uuid4

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from connector import ProjectReader, local_port, server, session


ROOT = Path(__file__).resolve().parent


def read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf8"))


def test_market_config():
    manifest = read_json("manifest.json")
    assert manifest["id"] == "decision-connector"
    assert manifest["package_type"] == "mcp" and manifest["version"] == "0.1.0"
    assert manifest["integration"] == {"type": "stdio-mcp", "file": "mcp.json"}
    assert manifest["credentials"] == {"type": "token", "file": "token-schema.json"}
    icon = (ROOT / manifest["icon"]).read_bytes()
    assert icon.startswith(b"\x89PNG\r\n\x1a\n")
    assert icon[16:24] == (256).to_bytes(4, "big") * 2
    servers = read_json("mcp.json")["mcpServers"]
    assert list(servers) == [server.name]
    config = servers[server.name]
    assert config["type"] == "stdio" and config["command"] == "python"
    assert config["args"] == ["-B", "-u", "connector.py"]
    keys = {"EM_SESSION", "EM_PROJECT_ID", "EM_LOCAL_PORT"}
    assert config["env"] == {key: "${" + key + "}" for key in keys}
    fields = read_json("token-schema.json")["fields"]
    assert len(fields) == len(keys) and {f["key"] for f in fields} == keys
    for field in fields:
        assert not {"default", "defaultValue", "value"}.intersection(field)
        assert field["required"] is (field["key"] != "EM_LOCAL_PORT")
        if field["key"] == "EM_SESSION":
            assert field["sensitive"] is True and field["type"] == "password"


def test_runtime_port(monkeypatch):
    monkeypatch.delenv("EM_LOCAL_PORT", raising=False)
    assert local_port() == 8000
    for value in ("", "${EM_LOCAL_PORT}"):
        monkeypatch.setenv("EM_LOCAL_PORT", value)
        assert local_port() == 8000
    for value in ("0", "65536", "invalid"):
        monkeypatch.setenv("EM_LOCAL_PORT", value)
        with pytest.raises(ValueError, match="EM_LOCAL_PORT"):
            local_port()


@pytest.mark.parametrize("key", ["EM_SESSION", "EM_PROJECT_ID"])
def test_unresolved_setting(monkeypatch, key):
    monkeypatch.setenv("EM_SESSION", uuid4().hex)
    for value in ("  ", "${" + key + "}"):
        monkeypatch.setenv(key, value)
        with pytest.raises(ValueError, match=f"缺少 {key}"):
            with session():
                pytest.fail("必填项未就绪时不应建立会话")


def test_mismatched_responses(monkeypatch):
    """Reject a mixed list or substituted result even after a valid lookup."""
    payloads = {
        "projects/demo/experiments": {"items": [{"project_id": "demo"}, {"project_id": "other"}]},
        "experiments/one": {"project_id": "demo"},
        "experiments/one/comparison": {"project_id": "other"},
        "experiments/one/review": {"experiment_id": "two"},
    }
    reader = ProjectReader(None, "demo")
    monkeypatch.setattr(reader, "get", payloads.__getitem__)
    with pytest.raises(ValueError, match="不属于当前项目"):
        reader.experiments()
    with pytest.raises(ValueError, match="不属于当前项目"):
        reader.comparison("one")
    with pytest.raises(ValueError, match="不属于当前实验"):
        reader.evidence("one")


@pytest.fixture
def local_server(monkeypatch):
    calls = []
    token = uuid4().hex

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            calls.append(self.path)
            if self.headers.get("Cookie") != f"em_session={token}":
                self.send_response(401)
                self.end_headers()
                return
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
    monkeypatch.setenv("EM_SESSION", token)
    project = read_json("examples/sample_calls.json")[0]["response"]["items"][0]["project_id"]
    monkeypatch.setenv("EM_PROJECT_ID", project)
    monkeypatch.setenv("EM_LOCAL_PORT", str(http.server_port))

    try:
        yield calls
    finally:
        http.shutdown()
        thread.join()
        http.server_close()


def test_connector(local_server):
    calls = local_server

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


def stdio_params():
    # Launch exactly the advertised command with this test environment's Python.
    config = read_json("mcp.json")["mcpServers"][server.name]
    env = {"PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]}
    for key, placeholder in config["env"].items():
        name = placeholder[2:-1]
        if name in os.environ:
            env[key] = os.environ[name]
    return StdioServerParameters(
        command=config["command"], args=config["args"], env=env, cwd=ROOT
    )


def test_published_calls_over_stdio(local_server, caplog):
    examples = read_json("examples/sample_calls.json")

    async def replay():
        async with stdio_client(stdio_params()) as streams, ClientSession(*streams) as client:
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
    assert "Failed to parse JSONRPC" not in caplog.text
    assert local_server[-1] == "/api/v1/experiments/other"
    assert "/api/v1/experiments/other/review" not in local_server


@pytest.mark.parametrize(
    "missing", ["EM_SESSION", "EM_PROJECT_ID", None], ids=["no-session", "no-project", "expired"]
)
def test_rejected_over_stdio(local_server, monkeypatch, missing):
    if missing:
        monkeypatch.delenv(missing)
        expected = f"缺少 {missing}"
    else:
        monkeypatch.setenv("EM_SESSION", uuid4().hex)
        expected = "会话已失效"

    async def replay():
        async with stdio_client(stdio_params()) as streams, ClientSession(*streams) as client:
            await client.initialize()
            result = await client.call_tool("list_experiments", {})
            assert result.isError and expected in result.content[0].text
            assert os.getenv("EM_SESSION", "unresolved") not in result.content[0].text

    asyncio.run(replay())
    assert local_server == ([] if missing else ["/api/v1/projects/demo/experiments"])
