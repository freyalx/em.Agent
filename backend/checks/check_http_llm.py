"""Run three real requests against a configured OpenAI-compatible chat endpoint."""

import json
import os
from contextlib import chdir, redirect_stderr, redirect_stdout
from tempfile import TemporaryDirectory
from uuid import uuid4

from isolated import workspace


def card(c):
    from isolated import ask, ok

    ok(
        c.post(
            "auth/register",
            json={"email": uuid4().hex + "@example.org", "password": uuid4().hex},
        )
    )
    p = (
        "projects/"
        + ok(
            c.post(
                "projects",
                json={
                    "name": "HTTP 自检",
                    "draft": {"question": "如何缩短工单处理时间？"},
                },
            )
        )["id"]
    )
    content = {
        "roles": [{"id": "staff", "name": "专员"}],
        "capacities": {"staff": 2},
        "workflow": {"steps": ["受理"]},
        "rules": [
            {
                "id": "one",
                "task_type": "受理",
                "description": "允许 AI 预审",
                "manual_basis": "自检场景人工确认",
                "role_id": "staff",
                "ai_allowed": True,
            }
        ],
    }
    m = ok(c.post(p + "/models", json={"content": content}))
    mid = m["id"]
    ok(c.post(f"models/{mid}/confirm", json={"expected_revision": m["revision"]}))
    chat = (
        "conversations/" + ok(c.put(p + "/assistant/conversation"))["id"] + "/messages"
    )
    reply = ask(
        c,
        chat,
        3,
        "请严格按模板生成三套候选方案建议卡，保留配置并等待确认。",
        model_id=mid,
        request_plan_bundle=True,
    )
    (action,) = reply["actions"]
    trace = reply["context"]["workflow"]
    plans = action["proposed"]["plans"]
    return (
        trace["name"] == "plan_cocreate_flow"
        and "check_business_plan · 建议配置" in trace["plan"]
        and action["kind"] == "create_plan_bundle"
        and action["status"] == "pending"
        and len(plans) == 3
        and all(p["guard_check"]["valid"] for p in plans)
        and ok(c.get(p + "/plans"))["total"] == 0
    )


def main():
    missing = [
        k
        for k in ("EM_LLM_URL", "EM_LLM_MODEL", "EM_LLM_KEY")
        if not os.getenv(k, "").strip()
    ]
    if missing:
        print(
            "缺少配置 " + "、".join(missing) + "。未发起请求，可使用 offline 手工编辑。"
        )
        return 2
    # Never echo provider exceptions, response data or third-party workflow logs.
    stage = "HTTP 初始化"
    passed = []
    try:
        with (
            TemporaryDirectory() as tmp,
            chdir(tmp),
            open(os.devnull, "w") as sink,
            redirect_stdout(sink),
            redirect_stderr(sink),
        ):
            from app.core.config import Settings
            from app.integrations.llm.client import complete

            cfg = Settings(llm_provider="http")
            stage = "JSON 资料提取"
            response = "".join(
                complete(
                    cfg,
                    "只返回 JSON 对象，字段 count 为资料中的整数单量。",
                    {"source": "今日受理 12 单"},
                )
            )
            if json.loads(response) != {"count": 12}:
                raise ValueError
            passed.append(stage)
            stage = "SSE 流式对话"
            chunks = list(
                complete(
                    cfg, "请仅回复 OK。", {"question": "检查流式通道"}, stream=True
                )
            )
            if "".join(chunks).strip() != "OK":
                raise ValueError
            passed.append(stage)
            stage = "openJiuwen 三方案建议卡"
            with workspace("http") as c:
                if not card(c):
                    raise ValueError
            passed.append(stage)
    except Exception:  # noqa: BLE001 - never expose upstream errors or credentials
        for label in passed:
            print("通过", label)
        print(
            stage
            + " 未通过。请核对完整 chat/completions 地址、模型名、凭据、JSON 结构、SSE [DONE] 和 openJiuwen 依赖。可切换 offline 手工编辑。"
        )
        return 1
    for label in passed:
        print("通过", label)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
