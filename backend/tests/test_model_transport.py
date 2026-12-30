"""Local wire test. No external provider or user credentials required."""

import json
import os
import subprocess
import sys
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import pytest
from app.integrations.llm.client import ModelUnavailable, complete
from app.modules.assistant.generation import parse_suggestion
from pydantic import ValidationError
from test_workspace import (  # noqa: F401
    action,
    ask,
    chat,
    client,
    finished,
    model,
    ok,
    project,
    proposal,
    upload,
)


def test_only_one_suggestion():
    raw = '{"kind":"edit_topic","reason":"按制度整理","value":{"scenario":"预约"}}'
    assert parse_suggestion(raw) == parse_suggestion(
        "```json\n" + raw + "\n```\n</suggestion>"
    )
    with pytest.raises(ValidationError):
        parse_suggestion(raw + raw)


def test_chat_http_json_sse_and_incomplete_response(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers["Authorization"], data["model"]))
            case = json.loads(data["messages"][1]["content"])["case"]
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "text/event-stream" if data["stream"] else "application/json",
            )
            self.end_headers()
            if not data["stream"]:
                self.wfile.write(
                    json.dumps(
                        {
                            "choices": [
                                {
                                    "message": {
                                        "content": "模型" if case == "ok" else None
                                    }
                                }
                            ]
                        }
                    ).encode()
                )
                return
            if case != "empty":
                for text in ["当前", "筛选"]:
                    event = {"choices": [{"delta": {"content": text}}]}
                    self.wfile.write(
                        (
                            "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                        ).encode()
                    )
            if case != "truncated":
                self.wfile.write(b"data: [DONE]\n\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            cfg = SimpleNamespace(
                provider="http",
                llm_url=f"http://127.0.0.1:{server.server_port}/chat/completions",
                llm_model="test",
                llm_key="local-only",
            )
            assert list(complete(cfg, "test", {"case": "ok"})) == ["模型"]
            assert list(complete(cfg, "test", {"case": "ok"}, stream=True)) == [
                "当前",
                "筛选",
            ]
            for stream, case in [
                (False, "missing"),
                (True, "truncated"),
                (True, "empty"),
            ]:
                with pytest.raises(ModelUnavailable):
                    list(complete(cfg, "test", {"case": case}, stream=stream))
            assert seen == [("/chat/completions", "Bearer local-only", "test")] * 5
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def wire(monkeypatch):
    """Actual TCP, HTTP headers and chunk boundaries, no transport monkeypatch."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    calls = []

    class Endpoint(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if (
                self.path != "/v1/chat/completions"
                or self.headers.get("Authorization") != "Bearer local-only"
                or data["model"] != "test"
            ):
                self.send_error(401)
                return
            facts = json.loads(data["messages"][1]["content"])
            calls.append((data["stream"], facts))
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "text/event-stream" if data["stream"] else "application/json",
            )
            self.end_headers()
            if not data["stream"]:
                content = (
                    model({"id": facts["sources"][0]["document_id"]})
                    if "schema" in facts
                    else {"count": 12}
                )
                self.wfile.write(
                    json.dumps(
                        {"choices": [{"message": {"content": json.dumps(content)}}]}
                    ).encode()
                )
                return
            if facts.get("bundle_requested"):
                chunks = [
                    "请确认<su",
                    "ggestion>",
                    json.dumps(
                        proposal("create_plan_bundle", facts["bundle_template"])
                    ),
                ]
            elif facts.get("saved_reports") and facts["question"] == "报告链接":
                latest = facts["saved_reports"][0]
                chunks = [latest["title"], latest["created_at"], latest["api_path"]]
            elif "insights" in facts:
                chunks = ["未验证的数值 99999 分钟 ", "[E99]"]
            else:
                chunks = ["O", "K"]
            for value in chunks:
                chunk = {"choices": [{"delta": {"content": value}}]}
                self.wfile.write(
                    ("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode()
                )
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1/chat/completions", calls
        finally:
            server.shutdown()
            thread.join()


def test_http_check_script(wire, tmp_path):
    pytest.importorskip("openjiuwen")
    url, calls = wire
    script = Path(__file__).resolve().parents[1] / "checks/check_http_llm.py"
    env = {
        **os.environ,
        "EM_LLM_URL": url,
        "EM_LLM_MODEL": "test",
        "EM_LLM_KEY": "local-only",
    }
    for key, code, label in [
        ("", 2, "缺少配置"),
        ("unprinted-test-credential", 1, "未通过"),
        ("local-only", 0, "openJiuwen 三方案建议卡"),
    ]:
        result = subprocess.run(
            [sys.executable, str(script)],
            cwd=tmp_path,
            env=env | {"EM_LLM_KEY": key},
            capture_output=True,
            text=True,
            check=False,
            timeout=90,
        )
        assert not key or key not in result.stdout + result.stderr
        assert result.returncode == code and label in result.stdout, result.stdout
    assert [stream for stream, _ in calls] == [False, True, True]


@pytest.fixture
def http_trial(client, wire):  # noqa: F811
    pytest.importorskip("openjiuwen")
    url, calls = wire
    c = client
    c.app.state.settings = replace(
        c.app.state.settings,
        llm_provider="http",
        llm_url=url,
        llm_key="local-only",
        llm_model="test",
        orchestrator="openjiuwen",
    )
    p = project(c)
    doc = upload(c, p)
    q = chat(c, p)
    m = ok(c.post(p + "/models", json={"extract": True, "document_ids": [doc["id"]]}))
    assert not m["issues"] and m["content"]["evidence"][0]["document_id"] == doc["id"]
    mid = m["id"]
    ok(c.post(f"models/{mid}/confirm", json={"expected_revision": m["revision"]}))
    state = {"stage_name": "方案共创", "available_actions": ["生成候选方案"]}
    reply = ask(c, q, 3, model_id=mid, request_plan_bundle=True, ui_state=state)
    assert reply["context"]["document_ids"] == [doc["id"]]
    assert calls[-1][1]["ui_state"] == state
    assert calls[-1][1]["attached_documents"] == [
        {"name": "规定.txt", "version": 1, "status": "ready"}
    ]
    assert reply["context"]["workflow"]["name"] == "plan_cocreate_flow"
    assert reply["actions"][0]["kind"] == "create_plan_bundle"
    assert ok(c.get(p + "/plans"))["total"] == 0
    ids = ok(c.post(action(reply) + "/apply", json={}))["target"]["plan_ids"]
    assert len(ids) == 3
    for key in ids:
        ok(c.post("plans/" + key + "/freeze", json={"expected_revision": 1}))
    task = {
        "task_type": "审核",
        "business_category": "费用",
        "count": 10,
        "base_human_minutes": 6,
        "base_ai_minutes": 1,
    }
    snap = ok(
        c.post(
            p + "/snapshots",
            json={
                "model_version_id": mid,
                "conditions": {"seed": 42, "workloads": [task]},
            },
        )
    )
    exp = ok(
        c.post(
            p + "/experiments",
            json={
                "model_version_id": mid,
                "snapshot_id": snap["id"],
                "plan_version_ids": ids,
                "baseline_plan_version_id": ids[0],
            },
        )
    )
    path = "experiments/" + exp["id"]
    finished(c, path)
    bank = ok(c.get(path + "/insights"))["evidence_bank"]
    return c, q, path, ids, bank, calls


def test_workspace_http_flows(http_trial):
    c, q, path, _, bank, calls = http_trial
    experiment_id = path.split("/")[-1]
    for step in (4, 5):
        answer = ask(c, q, step, experiment_id=experiment_id)
        trace = answer["context"]["workflow"]
        assert (
            trace["name"] == "decision_review_flow"
            and "analyze_experiment_insights" in trace["plan"]
        )
        assert "is_retest" not in calls[-1][1]
        assert bank and calls[-1][1]["insights"]["evidence_bank"] == bank
        assert "未通过核对" in answer["text"] and "E99" not in answer["text"]
        assert "确定性摘要" in trace["steps"][-1]["summary"]
    assert [stream for stream, _ in calls] == [False, True, True, True]


def test_retest_context_over_http(http_trial):
    c, q, path, ids, _, calls = http_trial
    change = {
        "path": "role_capacities.finance",
        "old_value": 1,
        "new_value": 2,
        "reason": "检验增加财务人员能否减少等待",
    }
    child = ok(
        c.post(
            path + "/retests",
            json={
                "base_plan_version_id": ids[1],
                "compare_with_source": True,
                "single_change": change,
            },
        )
    )
    finished(c, "experiments/" + child["id"])
    for step in (4, 5):
        ask(c, q, step, experiment_id=child["id"])
        assert calls[-1][1]["is_retest"] is True
        assert calls[-1][1]["single_change"] == change


def test_report_context_is_scoped_and_bounded(http_trial, monkeypatch):
    from app.modules.reports import service as reports

    frozen = reports.utcnow()
    monkeypatch.setattr(reports, "utcnow", lambda: frozen)
    c, q, path, ids, _, calls = http_trial
    experiment = ok(c.get(path))
    eid = experiment["id"]
    ask(c, q, 4, experiment_id=eid)
    assert calls[-1][1]["saved_reports"] == []
    assert calls[-1][1]["project_reports"] == []
    change = {
        "path": "role_capacities.finance",
        "old_value": 1,
        "new_value": 2,
        "reason": "验证复验报告归属",
    }
    child = ok(
        c.post(
            path + "/retests",
            json={
                "base_plan_version_id": ids[1],
                "compare_with_source": True,
                "single_change": change,
            },
        )
    )
    child_path = "experiments/" + child["id"]
    retest = finished(c, child_path)

    def save(url, trial, n):
        saved = []
        for i in range(n):
            payload = {
                "title": f"复盘 {i}",
                "run_ids": [trial["runs"][0]["id"]],
                "summary_text": "不应发送给模型的报告正文",
            }
            saved.append(ok(c.post(url + "/reports", json=payload))["id"])
        return saved[::-1]

    parent_ids = save(path, experiment, 6)
    child_ids = save(child_path, retest, 4)
    state = {"plan_display_names": {"协作试点": "AI 预审 100%"}}
    reply = ask(c, q, 5, "报告链接", experiment_id=eid, ui_state=state)
    facts = calls[-1][1]
    assert facts["ui_state"] == state
    assert reply["context"]["latest_report_id"] == parent_ids[0]
    assert "复盘 5" in reply["text"]
    assert facts["saved_reports"][0]["created_at"] in reply["text"]
    assert "/api/v1/reports/" + parent_ids[0] in reply["text"]
    assert [r["id"] for r in facts["saved_reports"]] == parent_ids[:5]
    assert [r["id"] for r in facts["project_reports"]] == child_ids[:3]
    for row in facts["saved_reports"] + facts["project_reports"]:
        assert set(row) == {"id", "title", "created_at", "api_path"}
        assert row["api_path"] == "/api/v1/reports/" + row["id"]
    assert "不应发送给模型的报告正文" not in json.dumps(facts, ensure_ascii=False)
    user = {"email": "isolated-reader@example.org", "password": "review-isolation"}
    ok(c.post("auth/register", json=user))
    other = ok(c.post("projects", json={"name": "其他账户"}))
    other_chat = chat(c, "projects/" + other["id"])
    before = len(calls)
    question = {
        "client_id": "cross-account",
        "step": 5,
        "text": "报告链接",
        "experiment_id": eid,
    }
    for uri in (q, other_chat):
        response = c.post(uri, json=question)
        assert response.status_code == 404
        assert parent_ids[0] not in response.text
    assert len(calls) == before
