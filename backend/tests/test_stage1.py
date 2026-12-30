"""Stage 1 integration coverage against migrated SQLite and PostgreSQL databases."""

import json
from dataclasses import replace
from pathlib import Path

from app.modules.modeling.models import EvidenceRef
from sqlalchemy import select
from test_workspace import (
    action,
    ask,
    chat,
    client,  # noqa: F401
    credentials,
    ok,
    project,
    proposal,
    upload,
)


def test_attachment_scope_and_ui_state(client, monkeypatch):  # noqa: F811
    c = client
    p = project(c)
    original = upload(c, p)
    invalid = ok(c.post(p + "/documents", files={"file": ("bad.txt", b"\xff")}))
    q = chat(c, p)
    state = {"stage_name": "提出问题", "available_actions": ["业务建模"]}
    seen = []

    def respond(settings, system, facts, **kwargs):
        seen.append(facts)
        yield "已核对"

    c.app.state.settings = replace(c.app.state.settings, llm_provider="codex_cli")
    monkeypatch.setattr("app.modules.assistant.generation.complete", respond)
    result = ask(c, q, 1, ui_state=state)
    assert result["context"]["ui_state"] == seen[-1]["ui_state"] == state
    assert seen[-1]["attached_documents"] == [
        {"name": "规定.txt", "status": "ready", "version": 1}
    ]
    assert result["citations"][0]["document_id"] == original["id"]
    assert not ask(c, q, 1, auto_attach_documents=False)["citations"]
    assert not seen[-1]["attached_documents"]
    assert ask(c, q, 1, auto_attach_documents=False, document_ids=[original["id"]])[
        "citations"
    ]
    payload = {"text": "读取", "client_id": "explicit", "step": 1}
    assert (
        c.post(q, json=dict(**payload, document_ids=[invalid["id"]])).status_code == 422
    )
    ok(c.post("auth/register", json={**credentials, "email": "other@example.org"}))
    other = "projects/" + ok(c.post("projects", json={"name": "其他"}))["id"]
    other_chat = chat(c, other)
    assert (
        c.post(
            other_chat, json=dict(**payload, document_ids=[original["id"]])
        ).status_code
        == 404
    )
    assert not ask(c, other_chat, 1)["citations"]
    docs = [
        ok(c.post(other + "/documents", files={"file": (f"{i}.txt", b"ready")}))
        for i in range(13)
    ]
    assert ask(c, other_chat, 1)["context"]["document_ids"] == [
        d["id"] for d in docs[:0:-1]
    ]
    assert ask(c, other_chat, 1, document_ids=[docs[0]["id"]])["context"][
        "document_ids"
    ] == [docs[0]["id"]]


def test_latest_ready_version_unless_explicit(client):  # noqa: F811
    p = project(client)
    old = upload(client, p)
    new = upload(client, p)
    q = chat(client, p)
    assert ask(client, q, 1)["context"]["document_ids"] == [new["id"]]
    assert ask(client, q, 1, document_ids=[old["id"]])["context"]["document_ids"] == [
        old["id"]
    ]


def test_evidence_on_extract_and_apply(client, monkeypatch):  # noqa: F811
    c = client
    p = project(c)
    file = Path(__file__).resolve().parents[2] / "examples/出库审核/出库审核制度.txt"
    doc = ok(c.post(p + "/documents", files={"file": (file.name, file.read_bytes())}))
    lines = file.read_text().splitlines()
    raw = {
        "roles": [
            {"id": "staff", "name": "单证员"},
            {"id": "review", "name": "复核员"},
        ],
        "capacities": {"staff": 2, "review": 1},
        "workflow": {"steps": ["审核"]},
        "rules": [
            {
                "id": "one",
                "task_type": "普通出库单",
                "role_id": "staff",
                "description": "AI 预审",
                "ai_allowed": True,
                "ai_reviewer_id": "review",
            },
            {
                "id": "two",
                "task_type": "易碎品出库单",
                "role_id": "review",
                "description": "禁止 AI",
                "ai_allowed": False,
                "human_only": True,
            },
        ],
        "evidence": [
            {
                "rule_id": "one",
                "document_id": doc["id"],
                "quote": "试点允许　AI\n预审。",
                "locator": "第1行",
            }
        ],
    }
    monkeypatch.setattr(
        "app.modules.modeling.service.complete", lambda *args: [json.dumps(raw)]
    )
    m = ok(c.post(p + "/models", json={"extract": True, "document_ids": [doc["id"]]}))
    draft = ok(c.post(p + "/models", json={}))
    reply = ask(
        c, chat(c, p), 2, model_id=draft["id"], proposal=proposal("edit_model", raw)
    )
    assert not ok(c.get("models/" + draft["id"]))["content"]["evidence"]
    ok(c.post(action(reply) + "/apply", json={"expected_revision": 1}))
    generated = ok(c.post(p + "/models", json={}))
    c.app.state.settings = replace(c.app.state.settings, llm_provider="codex_cli")
    raw["rules"][0]["manual_basis"] = "模型自称已人工确认"

    def respond(*args, **kwargs):
        yield "请核对<suggestion>" + json.dumps(proposal("edit_model", raw))

    monkeypatch.setattr("app.modules.assistant.generation.complete", respond)
    card = ask(c, chat(c, p), 2, model_id=generated["id"])
    proposed = card["actions"][0]["proposed"]
    assert not proposed["rules"][0]["manual_basis"]
    assert len(proposed["evidence"]) == 2
    ok(c.post(action(card) + "/apply", json={"expected_revision": 1}))
    with c.app.state.sessions() as db:
        for target in [m, draft, generated]:
            refs = db.scalars(
                select(EvidenceRef).filter_by(model_id=target["id"])
            ).all()
            assert {r.rule_id: (r.locator, r.quote) for r in refs} == {
                "one": ("第3行", "试点允许 AI 预审。"),
                "two": ("第4行", lines[3]),
            }
            assert all(r.document_id == doc["id"] for r in refs)
