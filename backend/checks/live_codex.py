"""Opt-in real Codex test. Only synthetic business data is sent to the provider."""

import io
import os
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from docx import Document
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from app.core.config import Settings
from app.main import create_app


def ok(response):
    assert response.is_success, (response.status_code, response.text[:500])
    return response.json()


def check(client):
    ok(
        client.post(
            "auth/register",
            json={"email": "review@example.org", "password": uuid4().hex},
        )
    )
    topic = {
        "question": "客服团队如何在人工复核约束下引入 AI，缩短客户等待时间？",
        "scenario": "客户服务",
        "goals": ["缩短等待时间"],
    }
    pid = ok(client.post("projects", json={"name": "客服制度联调", "draft": topic}))[
        "id"
    ]
    doc = Document()
    lines = [
        "客户服务制度（虚构测试数据）",
        "客服坐席有 3 人，负责普通咨询。普通咨询允许 AI 答复，无需逐笔复核。AI 无法答复时转客服坐席人工处理。",
        "审核主管有 2 人，负责高额赔付。超过 800 元的赔付仅限审核主管人工复核，禁止 AI 处理。",
        "本次范围只含普通咨询和超过 800 元的高额赔付。金额小于或等于 800 元的赔付由其他系统处理，不在本次范围内。",
        "接收请求、按类型分类和办结由原有系统按固定规则自动完成，不使用 AI，不占用人员。处理时普通咨询由客服坐席答复，高额赔付由审核主管复核，分别完成后直接办结。人数即岗位并行容量。",
    ]
    for line in lines:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    file = ok(
        client.post(
            f"projects/{pid}/documents",
            files={"file": ("客服制度.docx", buf.getvalue())},
        )
    )
    fragments = ok(client.get(f"documents/{file['id']}/fragments"))["items"]
    assert [f["text"] for f in fragments] == lines
    print("DOCX", file["status"], len(fragments), flush=True)
    workload = (
        "任务类型,单量,人工分钟,AI分钟,转人工百分比,复核分钟,到达小时,人工时薪,AI单价\n"
        "普通咨询,120,5,1,10,0,8,50,0.2\n"
        "高额赔付,24,10,0,0,0,8,50,0.2\n"
    )
    table = ok(
        client.post(
            f"projects/{pid}/documents",
            files={"file": ("客服业务量表.csv", workload.encode("utf-8"))},
        )
    )
    assert table["status"] == "ready"
    model = ok(
        client.post(
            f"projects/{pid}/models",
            json={"extract": True, "document_ids": [file["id"], table["id"]]},
        )
    )
    content = model["content"]
    print(
        "MODEL",
        content["summary"],
        content["capacities"],
        content["workflow"]["steps"],
        "ISSUES",
        model["issues"],
        flush=True,
    )
    capacities = {r["name"]: content["capacities"][r["id"]] for r in content["roles"]}
    assert sorted(capacities.values()) == [2, 3]
    assert any("主管" in key and value == 2 for key, value in capacities.items())
    assert any(
        r["human_only"] and not r["ai_allowed"] and "800" in r["description"]
        for r in content["rules"]
    )
    assert any(r["ai_allowed"] for r in content["rules"])
    assert len(content["workflow"]["steps"]) >= 2
    assert {e["rule_id"] for e in content["evidence"]} == {
        r["id"] for r in content["rules"]
    }
    assert not model["issues"], model["issues"]
    model = ok(
        client.post(
            f"models/{model['id']}/confirm",
            json={"expected_revision": model["revision"]},
        )
    )
    assert model["status"] == "confirmed"
    chat = ok(client.put(f"projects/{pid}/assistant/conversation"))
    uri = f"conversations/{chat['id']}/messages"

    def ask(text, step, **selection):
        reply = ok(
            client.post(
                uri,
                json={
                    "step": step,
                    "text": text,
                    "client_id": uuid4().hex,
                    **selection,
                },
            )
        )
        stream = client.get(f"messages/{reply['reply_id']}/stream")
        item = ok(client.get(uri))["items"][-1]
        print("ANSWER", item["text"], [a["kind"] for a in item["actions"]], flush=True)
        assert "event: done" in stream.text and item["status"] == "done"
        return item

    answer = ask(
        "按制度，900 元的赔付谁处理？AI 能否直接处理？引用原文和段落。",
        2,
        model_id=model["id"],
        document_ids=[file["id"]],
    )
    assert "主管" in answer["text"] and "800" in answer["text"]
    assert any(ref.get("locator") == "第3段" for ref in answer["citations"])
    plan = ok(
        client.post(
            f"projects/{pid}/plans",
            json={"model_version_id": model["id"], "title": "初版"},
        )
    )
    second = ask(
        "根据刚才的赔付规则，用一句话解释原因，并生成一张建议卡，把当前方案标题改为“高额赔付人工复核”。",
        3,
        plan_id=plan["id"],
    )
    card = second["actions"][0]
    assert (
        card["kind"] == "update_plan_title" and card["proposed"] == "高额赔付人工复核"
    )
    assert ok(client.get("plans/" + plan["id"]))["title"] == "初版"
    apply = f"assistant-actions/{card['id']}/apply"
    receipt = ok(client.post(apply, json={"expected_revision": plan["revision"]}))
    assert receipt == ok(
        client.post(apply, json={"expected_revision": plan["revision"]})
    )
    assert ok(client.get("plans/" + plan["id"]))["title"] == card["proposed"]
    print(
        "PASS role, capacity, workflow, rules, citations, confirmation, chat, apply, replay"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(folder) / "live.db")
        command.upgrade(Config("alembic.ini"), "head")
        settings = Settings(
            storage=Path(folder) / "files",
            secure_cookie=False,
            llm_provider="codex_cli",
            engine="mock",
        )
        with TestClient(
            create_app(settings),
            base_url="http://127.0.0.1/api/v1/",
            client=("127.0.0.1", 41000),
        ) as client:
            check(client)
