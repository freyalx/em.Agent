"""Public API tests using migrated databases, real login and the project worker."""

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from app.core.config import Settings
from app.core.dependencies import get_db
from app.integrations.llm import codex_cli
from app.main import create_app
from app.modules.assistant.models import Action, Conversation, Message
from app.modules.experiments.models import Experiment, InputSnapshot, Run, RunMetric
from app.modules.modeling.models import EvidenceRef, ModelVersion
from app.modules.plans.models import PlanVersion
from app.modules.projects.models import Document, Project
from app.modules.projects.service import clear_project_files
from app.modules.reports.models import Finding, Report
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.schema import CreateSchema, DropSchema


def test_database_outage_returns_safe_error():
    app = create_app()

    def unavailable():
        raise OperationalError("private query", {}, OSError("private connection"))

    app.dependency_overrides[get_db] = unavailable
    api = TestClient(app, base_url="http://testserver/api/v1/")
    for response in (
        api.get("me"),
        api.get("me/reports"),
        api.get("reports/example"),
        api.post("experiments/example/reports", json={"title": "复盘", "run_ids": ["r"]}),
    ):
        assert response.status_code == 503
        assert response.json() == {
            "code": "database_unavailable",
            "message": "数据库暂时不可用，请稍后重试",
            "detail": None,
        }


@pytest.fixture(params=["sqlite", "postgres"])
def client(request, tmp_path, monkeypatch):
    if request.param == "postgres":
        url = os.getenv("TEST_POSTGRES_URL")
        if not url:
            pytest.skip("需要专用 TEST_POSTGRES_URL")
        target = make_url(url).set(drivername="postgresql+psycopg")
        admin = create_engine(target)
        schema = "workspace_" + uuid4().hex
        with admin.begin() as c:
            c.execute(CreateSchema(schema))
        url = target.update_query_dict(
            {"options": f"-csearch_path={schema}"}
        ).render_as_string(hide_password=False)
    else:
        admin = None
        url = f"sqlite:///{tmp_path / 'app.db'}"
    try:
        monkeypatch.setenv("DATABASE_URL", url)
        command.upgrade(Config("alembic.ini"), "head")
        app = create_app(
            Settings(
                storage=tmp_path / "files",
                llm_provider="auto",
                llm_url="",
                llm_key="",
                llm_model="",
                engine="mock",
                secure_cookie=False,
            )
        )
        with TestClient(app, base_url="http://testserver/api/v1/") as api:
            with app.state.sessions() as session:
                assert len(inspect(session.get_bind()).get_table_names()) == 17
            yield api
    finally:
        if admin:
            with admin.begin() as c:
                c.execute(DropSchema(schema, cascade=True))
            admin.dispose()


def ok(response):
    assert response.is_success, response.text
    return response.json()


credentials = {"email": "user@example.org", "password": "passphrase"}


def project(c):
    ok(c.post("auth/register", json=credentials))
    item = ok(
        c.post(
            "projects",
            json={"name": "费用审核", "draft": {"question": "如何降低审核等待时间"}},
        )
    )
    return "projects/" + item["id"]


def chat(c, p):
    return (
        "conversations/" + ok(c.put(p + "/assistant/conversation"))["id"] + "/messages"
    )


def ask(c, path, step, text="核对", **kwargs):
    question = dict(client_id=uuid4().hex, step=step, text=text, **kwargs)
    reply = ok(c.post(path, json=question))
    assert ok(c.post(path, json=question)) == reply
    uri = "messages/" + reply["reply_id"] + "/stream"
    stream = c.get(uri)
    assert "event: snapshot" in stream.text and "event: done" in stream.text, (
        stream.text
    )
    assert "event: done" in c.get(uri).text
    return ok(c.get(path))["items"][-1]


def action(reply):
    assert reply["status"] == "done" and reply["actions"], reply
    return "assistant-actions/" + reply["actions"][0]["id"]


def proposal(kind, value):
    return {"kind": kind, "value": value, "reason": "核对原文"}


def upload(c, p):
    return ok(
        c.post(
            p + "/documents",
            files={"file": ("规定.txt", "费用审核由财务处理".encode())},
        )
    )


def model(doc):
    return {
        "roles": [{"id": "finance", "name": "财务"}],
        "capacities": {"finance": 1},
        "workflow": {"steps": ["费用审核"]},
        "rules": [
            {
                "id": "r1",
                "task_type": "审核",
                "description": "财务审核",
                "role_id": "finance",
                "ai_allowed": True,
            }
        ],
        "evidence": [
            {
                "document_id": doc["id"],
                "locator": "第1行",
                "quote": "财务处理",
                "rule_id": "r1",
            }
        ],
    }


def test_login_and_isolation(client):
    c = client
    assert c.get("me").status_code == 401
    p = project(c)
    assert c.post("auth/register", json=credentials).status_code == 409
    assert ok(c.patch("me", json={"nickname": "小李"}))["nickname"] == "小李"
    old = c.cookies["em_session"]
    ok(
        c.post(
            "me/password",
            json={"old_password": credentials["password"], "new_password": "newpass99"},
        )
    )
    assert c.get("me", headers={"cookie": "em_session=" + old}).status_code == 401
    assert c.post("auth/logout").status_code == 204
    assert c.get(p).status_code == 401
    assert c.post("auth/login", json=credentials).status_code == 401
    ok(c.post("auth/login", json={**credentials, "password": "newpass99"}))
    assert ok(c.get("projects"))["total"] == 1
    assert ok(c.get("me"))["nickname"] == "小李"
    paths = [
        p,
        "documents/" + upload(c, p)["id"] + "/content",
        chat(c, p),
        "models/" + ok(c.post(p + "/models", json={}))["id"],
    ]
    ok(c.post("auth/register", json={**credentials, "email": "other@example.org"}))
    assert ok(c.get("projects"))["total"] == 0
    for path in paths:
        assert c.get(path).status_code == 404


def test_topic_and_history(client):
    c = client
    p = project(c)
    q = chat(c, p)
    assert chat(c, p) == q
    doc = upload(c, p)
    assert upload(c, p)["version"] == 2
    reply = ask(
        c,
        q,
        1,
        document_ids=[doc["id"]],
        proposal=proposal("edit_topic", {"goals": ["降低等待时间"]}),
    )
    assert reply["citations"][0]["locator"] == "第1行"
    a = action(reply)
    apply = a + "/apply"
    body = {"expected_revision": 1}
    one = ok(c.post(apply, json=body))
    assert one == ok(c.post(apply, json=body))
    draft = ok(c.get(p))["draft"]
    assert draft["goals"] == ["降低等待时间"] and draft["question"]
    b = action(ask(c, q, 1, proposal=proposal("edit_topic", {"scenario": "待审核"})))
    ok(
        c.patch(
            p, json={"expected_revision": 2, "draft": {"scenario": "报销"}, "step": 2}
        )
    )
    result = c.post(b + "/apply", json={"expected_revision": 2})
    assert (
        result.status_code == 409 and result.json()["detail"]["current_revision"] == 3
    )
    assert ok(c.get(b))["status"] == "pending"
    ok(c.patch(b, json={"skip": True}))
    assert c.post(b + "/apply", json={"expected_revision": 2}).status_code == 409
    assert ok(c.get(p))["draft"]["scenario"] == "报销"
    assert len(ok(c.get(q))["items"]) == 4
    p2 = ok(c.post("projects", json={"name": "另一个项目"}))["id"]
    q2 = chat(c, "projects/" + p2)
    assert (
        c.post(
            q2,
            json={
                "client_id": "x",
                "text": "查资料",
                "step": 1,
                "document_ids": [doc["id"]],
            },
        ).status_code
        == 404
    )
    assert ok(c.get(q2))["total"] == 0
    cleared = ok(c.patch(p, json={"expected_revision": 3, "clear_draft": True}))
    assert not any(cleared["draft"].values())
    assert ok(c.get(p + "/documents"))["total"] == 2


def test_confirmed_policy_feedback_is_minimal(client):
    c=client
    p=project(c)
    text="费用审核由财务处理，内部名单严禁交给 AI 审核。"
    doc=ok(c.post(p+"/documents",files={"file":("制度.txt",text.encode())}))
    raw=model(doc)
    raw["rules"][0].update(ai_allowed=False,human_only=True)
    raw["evidence"][0]["quote"]=text
    mid=ok(c.post(p+"/models",json={"content":raw}))["id"]
    path="models/"+mid
    assert not ok(c.get(path))["policy_feedback"]
    ok(c.post(path+"/confirm",json={"expected_revision":1}))
    assert ok(c.get(path))["policy_feedback"]==["严禁交给AI"]
    c.cookies.clear()
    ok(c.post("auth/register",json={"email":"feedback@example.org","password":"otherphrase"}))
    assert c.get(path).status_code==404


def test_model_validation_and_history(client):
    c = client
    p = project(c)
    doc = upload(c, p)
    invalid = ok(c.post(p + "/documents", files={"file": ("bad.txt", b"\xff\xff")}))
    assert invalid["status"] == "failed"
    assert (
        c.post(p + "/documents", files={"file": ("bad.exe", b"test")}).status_code
        == 422
    )
    raw = model(doc)
    raw["evidence"][0]["quote"] = "不存在"
    assert c.post(p + "/models", json={"content": raw}).status_code == 422
    assert ok(c.get(p + "/models"))["total"] == 0
    assert c.post(p + "/models", json={"extract": True}).status_code == 503
    m = ok(c.post(p + "/models", json={}))
    path = "models/" + m["id"]
    assert c.post(path + "/confirm", json={"expected_revision": 1}).status_code == 422
    assert (
        c.post(
            p + "/plans", json={"model_version_id": m["id"], "title": "新方案"}
        ).status_code
        == 409
    )
    bad = action(
        ask(c, chat(c, p), 2, model_id=m["id"], proposal=proposal("edit_model", raw))
    )
    assert c.post(bad + "/apply", json={"expected_revision": 1}).status_code == 422
    attempted = model(doc)
    attempted["rules"][0]["manual_basis"] = "未经用户核实"
    assert c.patch(bad, json={"edited_value": attempted}).status_code == 422
    assert ok(c.get(path))["revision"] == 1 and ok(c.get(bad))["status"] == "pending"
    a = action(
        ask(
            c,
            chat(c, p),
            2,
            model_id=m["id"],
            proposal=proposal("edit_model", model(doc)),
        )
    )
    ok(c.post(a + "/apply", json={"expected_revision": 1}))
    ok(c.post(path + "/confirm", json={"expected_revision": 2}))
    assert (
        c.patch(path, json={"expected_revision": 3, "content": {}}).status_code == 409
    )
    copy = ok(c.post(p + "/models", json={"previous_version_id": m["id"]}))
    assert copy["version"] == 2 and copy["status"] == "draft"
    d = "documents/" + doc["id"]
    assert c.delete(d).status_code == 204
    assert doc["id"] not in [x["id"] for x in ok(c.get(p + "/documents"))["items"]]
    assert "财务" in c.get(d + "/content").text
    assert ok(c.get(d + "/fragments"))["items"][0]["locator"] == "第1行"
    assert ok(c.get(path))["content"]["evidence"][0]["quote"] == "财务处理"


def finished(c, uri):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        result = ok(c.get(uri))
        if result["status"] not in {"queued", "running"}:
            assert result["status"] == "completed", result
            return result
        time.sleep(0.05)
    pytest.fail("任务未在 15 秒内完成")


def complete_workflow(c, p):
    q = chat(c, p)
    m = ok(c.post(p + "/models", json={"content": model(upload(c, p))}))["id"]
    ok(c.post("models/" + m + "/confirm", json={"expected_revision": 1}))
    plans = []
    for n in (1, 2):
        config = {
            "role_capacities": {"finance": n},
            "task_allocations": [
                {"task_type": "审核", "handler_type": "human", "role_id": "finance"}
            ],
        }
        plan = ok(
            c.post(
                p + "/plans",
                json={"model_version_id": m, "title": str(n), "config": config},
            )
        )
        path = "plans/" + plan["id"]
        if n == 2:
            a = action(ask(c, q, 3, "标题改为试点版", plan_id=plan["id"]))
            ok(c.patch(a, json={"edited_value": "华南试点版"}))

            def click(_, card=a, revision=plan["revision"]):
                return ok(c.post(card + "/apply", json={"expected_revision": revision}))

            with ThreadPoolExecutor(2) as pool:
                assert (
                    len({r["target"]["revision"] for r in pool.map(click, range(2))})
                    == 1
                )
            plan = ok(c.get(path))
            assert plan["title"] == "华南试点版"
        plans.append(
            ok(c.post(path + "/freeze", json={"expected_revision": plan["revision"]}))[
                "id"
            ]
        )
    workload = {
        "task_type": "审核",
        "business_category": "费用",
        "count": 4,
        "base_human_minutes": 4,
        "base_ai_minutes": 1,
    }
    snap = ok(
        c.post(
            p + "/snapshots",
            json={
                "model_version_id": m,
                "conditions": {"seed": 1, "workloads": [workload]},
            },
        )
    )
    exp = ok(
        c.post(
            p + "/experiments",
            json={
                "model_version_id": m,
                "snapshot_id": snap["id"],
                "plan_version_ids": plans,
                "baseline_plan_version_id": plans[0],
            },
        )
    )
    path = "experiments/" + exp["id"]
    result = finished(c, path)
    run = result["runs"][0]["id"]
    assert len(ok(c.get(path + "/comparison"))["summary"]) == 2
    context = {"experiment_id": exp["id"], "run_id": run}
    evidence = ask(c, q, 4, **context)["citations"]
    assert any(ref.get("run_id") == run for ref in evidence)
    change = {
        "base_plan_version_id": plans[1],
        "single_change": {
            "path": "role_capacities.finance",
            "old_value": 2,
            "new_value": 3,
        },
    }
    card = action(ask(c, q, 5, **context, proposal=proposal("retest", change)))
    assert c.post(card + "/apply", json={}).status_code == 422
    assert ok(c.get(p + "/experiments"))["total"] == 1
    child = ok(c.post(card + "/apply", json={"confirm_start": True}))["target"]["id"]
    assert (
        child
        == ok(c.post(card + "/apply", json={"confirm_start": True}))["target"]["id"]
    )
    assert finished(c, "experiments/" + child)["parent_experiment_id"] == exp["id"]
    assert ok(c.get(p + "/experiments"))["total"] == 2
    report = ok(
        c.post(path + "/reports", json={"title": "费用审核报告", "run_ids": [run]})
    )
    assert "排班试算 · " in report["body"] and "未计班后工资" in report["body"]
    return report, (
        card,
        path,
        "reports/" + report["id"],
        "plans/" + plans[0],
        "runs/" + run + "/events",
    )


def test_full_workflow(client):
    c = client
    p = project(c)
    report, paths = complete_workflow(c, p)
    q = chat(c, p)
    c.post("auth/logout")
    ok(c.post("auth/login", json=credentials))
    assert "排班试算 · " in ok(c.get("reports/" + report["id"]))["body"]
    assert ok(c.get("me/reports"))["items"][0]["id"] == report["id"]
    assert ok(c.get(q))["items"][-1]["actions"][0]["status"] == "applied"
    ok(c.post("auth/register", json={**credentials, "email": "other@example.org"}))
    for uri in paths:
        assert c.get(uri).status_code == 404
    assert ok(c.get("me/reports"))["total"] == 0


def project_rows(c):
    tables = (
        Project,
        Conversation,
        Message,
        Action,
        Finding,
        Report,
        RunMetric,
        Run,
        Experiment,
        InputSnapshot,
        PlanVersion,
        EvidenceRef,
        ModelVersion,
        Document,
    )
    with c.app.state.sessions() as db:
        return {table: set(db.scalars(select(table.id))) for table in tables}


def test_delete_project_cascade(client):
    c = client
    keep = project(c)
    retained, _ = complete_workflow(c, keep)
    original = project_rows(c)
    pid = ok(c.post("projects", json={"name": "待删除项目"}))["id"]
    p = "projects/" + pid
    report, paths = complete_workflow(c, p)
    mid = ok(c.get(p + "/models"))["items"][0]["id"]
    copy = ok(c.post(p + "/models", json={"previous_version_id": mid}))
    assert copy["previous_version_id"] == mid
    run = report["run_ids"][0]
    event = ok(c.get("runs/" + run + "/events"))["items"][0]
    ok(
        c.post(
            "experiments/" + report["experiment_id"] + "/findings",
            json={
                "run_id": run,
                "content": "核对首条事件",
                "evidence_ref": {"event_id": event["event_id"]},
            },
        )
    )
    with c.app.state.sessions() as db:
        child = db.scalar(
            select(Experiment).filter_by(parent_experiment_id=report["experiment_id"])
        )
        assert child.single_change
        assert db.scalar(
            select(PlanVersion.previous_version_id).where(
                PlanVersion.project_id == pid,
                PlanVersion.previous_version_id.is_not(None),
            )
        )
    for table, ids in project_rows(c).items():
        assert ids > original[table], table
    storage = c.app.state.settings.storage
    for bucket in ("documents", "runs"):
        assert any((storage / bucket / pid).iterdir())
    assert {r["id"] for r in ok(c.get("me/reports"))["items"]} == {
        report["id"],
        retained["id"],
    }

    response = c.delete(p)
    assert response.status_code == 204 and response.content == b""
    assert project_rows(c) == original
    for path in (p, *paths):
        assert c.get(path).status_code == 404
    assert [x["id"] for x in ok(c.get("projects"))["items"]] == [retained["project_id"]]
    assert [x["id"] for x in ok(c.get("me/reports"))["items"]] == [retained["id"]]
    assert ok(c.get("reports/" + retained["id"])) == retained
    for bucket in ("documents", "runs"):
        assert not (storage / bucket / pid).exists()
        assert any((storage / bucket / retained["project_id"]).iterdir())


def test_delete_project_access(client):
    c = client
    p = project(c)
    upload(c, p)
    c.cookies.clear()
    assert c.delete(p).status_code == 401
    ok(c.post("auth/register", json={**credentials, "email": "other@example.org"}))
    assert c.delete(p).status_code == 404
    ok(c.post("auth/login", json=credentials))
    assert ok(c.get(p + "/documents"))["total"] == 1
    assert c.delete("projects/missing").status_code == 404
    assert c.delete(p).status_code == 204
    assert c.delete(p).status_code == 404


def test_delete_project_busy(client):
    c = client
    p = project(c)
    report, _ = complete_workflow(c, p)
    with c.app.state.sessions() as db:
        message_id = db.scalar(select(Message.id).filter_by(role="assistant"))
    original = project_rows(c)
    for table, key, states in (
        (Experiment, report["experiment_id"], ("queued", "running")),
        (Run, report["run_ids"][0], ("queued", "running")),
        (Message, message_id, ("generating",)),
    ):
        for status in states:
            with c.app.state.sessions.begin() as db:
                row = db.get(table, key)
                previous = row.status
                row.status = status
            response = c.delete(p)
            assert response.status_code == 409
            assert response.json() == {
                "code": "project_busy",
                "message": "该项目有正在运行的模拟或 AI 生成任务，请等待完成后再删除",
                "detail": None,
            }
            assert project_rows(c) == original
            for bucket in ("documents", "runs"):
                assert any(
                    (
                        c.app.state.settings.storage / bucket / report["project_id"]
                    ).iterdir()
                )
            with c.app.state.sessions.begin() as db:
                db.get(table, key).status = previous
    assert c.delete(p).status_code == 204


def test_delete_project_commit_failure(client, monkeypatch):
    c = client
    p = project(c)
    doc = upload(c, p)

    def fail_commit(db):
        db.flush()
        raise OperationalError("commit", {}, OSError())

    monkeypatch.setattr(c.app.state.sessions.class_, "commit", fail_commit)
    assert c.delete(p).status_code == 503
    assert ok(c.get(p + "/documents"))["total"] == 1
    assert "费用审核" in c.get("documents/" + doc["id"] + "/content").text


def test_project_file_cleanup_rejects_unsafe_paths(tmp_path):
    storage = tmp_path / "storage"
    documents = storage / "documents"
    other = documents / "other"
    other.mkdir(parents=True)
    outside = tmp_path / "outside"
    (outside / "project").mkdir(parents=True)
    (storage / "runs").symlink_to(outside, target_is_directory=True)
    (documents / "project").symlink_to(other, target_is_directory=True)
    for key in ("", ".", "..", "../documents/other", "other/", "a\\b", "\0", "project"):
        clear_project_files(storage, key)
    assert (documents / "project").is_symlink()
    assert other.is_dir()
    assert (outside / "project").is_dir()


def test_search_inside_long_paragraph(client):
    c = client
    p = project(c)
    text = "通用条款" * 500 + "超过 800 元的赔付仅限人工复核"
    doc = ok(c.post(p + "/documents", files={"file": ("长制度.txt", text.encode())}))
    reply = ask(c, chat(c, p), 1, "赔付仅限人工复核", document_ids=[doc["id"]])
    source = reply["citations"][0]
    assert source["locator"] == "第1行"
    assert "超过 800 元" in source["quote"] and source["quote"] in text


def test_cli_model_and_chat(client, monkeypatch):
    c = client
    p = project(c)
    doc = upload(c, p)
    q = chat(c, p)
    c.app.state.settings = replace(c.app.state.settings, llm_provider="codex_cli")
    # Use an actual local child process to validate UTF-8 stdin/stdout and cleanup.
    responses = [
        json.dumps(model(doc), ensure_ascii=False),
        "请核对。<suggestion>"
        + json.dumps(proposal("edit_topic", {"scenario": "报销审核"})),
    ]

    def command(_settings):
        script = (
            "import sys; raw=sys.stdin.buffer.read().decode('utf-8'); "
            "assert '费用审核' in raw; "
            f"sys.stdout.buffer.write({responses.pop(0).encode()!r})"
        )
        return [sys.executable, "-I", "-c", script]

    monkeypatch.setattr(codex_cli, "_command", command)
    body = {"extract": True, "document_ids": [doc["id"]]}
    assert ok(c.post(p + "/models", json=body))["issues"] == []
    answer = ask(c, q, 1, "帮忙填写场景", document_ids=[doc["id"]])
    assert answer["text"] == "请核对。"
    card = action(answer)
    assert ok(c.get(p))["draft"]["scenario"] == ""
    ok(c.post(card + "/apply", json={"expected_revision": 1}))
    assert ok(c.get(p))["draft"]["scenario"] == "报销审核"


def test_model_provider_stream_and_failure(client, monkeypatch):
    c = client
    p = project(c)
    file = upload(c, p)
    q = chat(c, p)
    api = "https://model.invalid/chat/completions"
    c.app.state.settings = replace(c.app.state.settings, llm_url=api, llm_model="test")
    requests = []

    @contextmanager
    def endpoint(method, url, **kwargs):
        assert method == "POST" and url == api
        payload = kwargs["json"]
        inputs = json.loads(payload["messages"][1]["content"])
        requests.append(inputs)
        assert inputs["sources"][0]["document_id"] == file["id"]
        req = httpx.Request(method, url)
        if not payload["stream"]:
            output = json.dumps(model(file))
            yield httpx.Response(
                200, request=req, json={"choices": [{"message": {"content": output}}]}
            )
        elif inputs["question"] == "中断":
            yield httpx.Response(503, request=req)
        else:
            fragments = [
                "请核对",
                "评价重点。<sug",
                "gestion>",
                json.dumps(proposal("edit_topic", {"evaluation": ["时长"]})),
            ]
            body = [
                "data: " + json.dumps({"choices": [{"delta": {"content": s}}]})
                for s in fragments
            ]
            yield httpx.Response(
                200, request=req, text="\n\n".join(body + ["data: [DONE]"])
            )

    monkeypatch.setattr(httpx, "stream", endpoint)
    inputs = {"document_ids": [file["id"]]}
    generated = ok(c.post(p + "/models", json={"extract": True, **inputs}))
    assert generated["issues"] == []
    reply = ask(c, q, 1, **inputs)
    assert reply["text"] == "请核对评价重点。"
    assert ok(c.get(action(reply)))["proposed"] == {"evaluation": ["时长"]}
    assert ok(c.get(p))["draft"]["evaluation"] == []
    failed = ok(
        c.post(
            q,
            json={
                "client_id": "stop",
                "text": "中断",
                "step": 2,
                "model_id": generated["id"],
                **inputs,
            },
        )
    )
    assert "event: error" in c.get("messages/" + failed["reply_id"] + "/stream").text
    assert requests[-1]["history"][-1]["text"] == reply["text"]
    assert ok(c.get(p))["revision"] == 1


def test_conversation_inputs_create_one_reviewed_snapshot(client):
    c = client
    p = project(c)
    q = chat(c, p)
    m = ok(c.post(p + "/models", json={"content": model(upload(c, p))}))["id"]
    ok(c.post("models/" + m + "/confirm", json={"expected_revision": 1}))
    versions = []
    for n in (1, 2):
        plan = ok(
            c.post(
                p + "/plans",
                json={
                    "title": str(n),
                    "model_version_id": m,
                    "config": {
                        "role_capacities": {"finance": n},
                        "task_allocations": [
                            {
                                "task_type": "审核",
                                "handler_type": "human",
                                "role_id": "finance",
                            }
                        ],
                    },
                },
            )
        )
        versions.append(
            ok(
                c.post(
                    "plans/" + plan["id"] + "/freeze",
                    json={"expected_revision": plan["revision"]},
                )
            )["id"]
        )
    data = {
        "duration_minutes": 120,
        "hourly_rate": None,
        "ai_price": None,
        "priorities": ["wait", "response_time_minutes"],
        "basis": "负责人提供的记录",
        "tasks": [
            {
                "task_type": "审核",
                "count": 8,
                "human_minutes": 12,
                "ai_minutes": None,
                "handoff_percent": None,
                "review_minutes": None,
            }
        ],
    }
    context = {"step": 4, "model_id": m, "comparison_plan_ids": versions}
    for invalid in [
        dict(data, tasks=[]),
        dict(data, tasks=[dict(data["tasks"][0], task_type="其他")]),
        dict(data, duration_minutes=0),
    ]:
        response = c.post(
            q,
            json=dict(
                **context,
                text="准备",
                client_id=uuid4().hex,
                proposal=proposal("prepare_inputs", invalid),
            ),
        )
        assert response.status_code == 422
    card = action(ask(c, q, **context, proposal=proposal("prepare_inputs", data)))
    assert ok(c.get(p + "/experiments"))["total"] == 0
    payload = {"expected_revision": ok(c.get(card))["base_revision"]}
    receipt = ok(c.post(card + "/apply", json=payload))
    assert receipt == ok(c.post(card + "/apply", json=payload))
    assert receipt["target"]["type"] == "snapshot"
    assert ok(c.get(p + "/experiments"))["total"] == 0
    request = {
        "model_version_id": m,
        "plan_version_ids": versions,
        "snapshot_id": receipt["target"]["id"],
        "baseline_plan_version_id": versions[0],
    }
    assert (
        c.post(
            p + "/experiments", json=dict(request, plan_version_ids=versions[:1])
        ).status_code
        == 422
    )
    run = ok(c.post(p + "/experiments", json=request))
    conditions = ok(c.get("experiments/" + run["id"]))["snapshot"]["conditions"]
    assert conditions["unit_costs"]["human_hourly_cost"] is None
    assert conditions["workloads"][0]["count"] == 8
    assert conditions["extra_conditions"]["priorities"] == data["priorities"]
