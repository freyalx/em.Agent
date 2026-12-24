"""Reproduce a BPI Challenge 2012 holdout through the local API. No uploads."""

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

SOURCE = "https://doi.org/10.4121/uuid:3926db30-f712-4394-aebc-75976070e91f"
SHA256 = "5cd9cc16b9bcb20bd4aae45666a5d87479ddbf47e6371618b6ad217174cecdf3"
TASK = "补全申请资料"


def read_log(path):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SHA256:
            raise ValueError("请使用原始 BPI Challenge 2012 .xes.gz 文件")
    rows = []
    excluded = Counter()
    with gzip.open(path, "rb") as f:
        for _, trace in ET.iterparse(f):
            if not trace.tag.endswith("}trace"):
                continue
            events = []
            for event in trace.findall("{*}event"):
                fields = {e.get("key"): e.get("value") for e in event}
                if fields["concept:name"] == "W_Completeren aanvraag":
                    events.append(
                        (
                            fields["lifecycle:transition"],
                            datetime.fromisoformat(fields["time:timestamp"]),
                        )
                    )
                    if len(events) == 3:
                        break
            trace.clear()
            if not events:
                excluded["no_activity"] += 1
                continue
            if [e[0] for e in events] != ["SCHEDULE", "START", "COMPLETE"]:
                excluded["incomplete"] += 1
                continue
            a, b, c = [e[1] for e in events]
            if not a <= b < c:
                excluded["invalid_time"] += 1
            elif a.weekday() >= 5 or not 8 <= a.hour < 18:
                excluded["outside_window"] += 1
            else:
                rows.append(
                    {
                        "task_type": TASK,
                        "arrived": a.isoformat(),
                        "started": b.isoformat(),
                        "finished": c.isoformat(),
                    }
                )
    return rows, dict(excluded)


def ok(response):
    response.raise_for_status()
    return response.json()


def setup(client):
    ok(
        client.post(
            "auth/register",
            json={"email": uuid4().hex + "@example.org", "password": uuid4().hex},
        )
    )
    project = (
        "projects/"
        + ok(
            client.post(
                "projects",
                json={
                    "name": "BPI 2012 人工服务回测",
                    "draft": {"question": "平均办结用时与历史记录相差多少"},
                },
            )
        )["id"]
    )
    note = "回测假设由专员人工补全申请资料，不含额外复核。"
    doc = ok(
        client.post(
            project + "/documents", files={"file": ("回测假设.txt", note.encode())}
        )
    )
    content = {
        "roles": [{"id": "staff", "name": "专员"}],
        "capacities": {"staff": 1},
        "workflow": {"steps": [TASK]},
        "rules": [
            {
                "id": "one",
                "task_type": TASK,
                "role_id": "staff",
                "description": note,
                "human_only": True,
                "ai_allowed": False,
            }
        ],
        "evidence": [
            {
                "document_id": doc["id"],
                "locator": "第1行",
                "quote": note,
                "rule_id": "one",
            }
        ],
    }
    mid = ok(client.post(project + "/models", json={"content": content}))["id"]
    ok(client.post("models/" + mid + "/confirm", json={"expected_revision": 1}))
    plans = []
    for n in (1, 2):
        config = {
            "role_capacities": {"staff": n},
            "task_allocations": [
                {"task_type": TASK, "role_id": "staff", "handler_type": "human"}
            ],
        }
        item = ok(
            client.post(
                project + "/plans",
                json={
                    "model_version_id": mid,
                    "title": f"假设 {n} 人",
                    "config": config,
                },
            )
        )
        plans.append(
            ok(
                client.post(
                    "plans/" + item["id"] + "/freeze", json={"expected_revision": 1}
                )
            )["id"]
        )
    return project, mid, plans


def run(client, setup_ids, rows, day, method, previous=None):
    project, mid, plans = setup_ids
    payload = {
        "source": SOURCE,
        "method": method,
        "previous_experiment_id": previous,
        "model_version_id": mid,
        "baseline_plan_version_id": plans[0],
        "records": rows,
        "start_hour": 8,
        "end_hour": 18,
        "validation_day": str(day),
        "max_relative_error": 0.20,
        "seed": 42,
    }
    if previous:
        assert (
            client.post(
                project + "/calibration", json=payload | {"max_relative_error": 0.95}
            ).status_code
            == 422
        )
    draft = ok(client.post(project + "/calibration", json=payload))
    snapshot = ok(client.post(project + "/snapshots", json=draft))
    data = {
        "model_version_id": mid,
        "snapshot_id": snapshot["id"],
        "plan_version_ids": plans,
        "baseline_plan_version_id": plans[0],
    }
    path = "experiments/" + ok(client.post(project + "/experiments", json=data))["id"]
    deadline = time.monotonic() + 200
    while time.monotonic() < deadline:
        exp = ok(client.get(path))
        if exp["status"] not in ("queued", "running"):
            break
        time.sleep(1)
    if exp["status"] != "completed":
        raise RuntimeError(exp["status"])
    report = ok(client.get(path + "/review"))
    if report["history"]["status"] != "compared" or any(
        f["stage"] != "C5" or "相对偏差" not in f["reason"] for f in report["feedback"]
    ):
        raise RuntimeError(report["feedback"])
    insights = ok(client.get(path + "/insights"))
    if insights["decision_matrix"] or report["briefs"]:
        raise RuntimeError("人工回测不能直接生成上线建议")
    if report["status"] == "returned" and report["claims"]:
        raise RuntimeError("未通过历史核对时不应输出自动推荐")
    if report["status"] == "returned" or report.get("calibration_note"):
        saved = ok(
            client.post(
                path + "/reports",
                json={"title": "历史回测", "run_ids": [r["id"] for r in exp["runs"]]},
            )
        )
        notice = report.get("calibration_note", "已暂停自动推荐")
        if notice not in saved["body"] or "按决策目标推荐方案" in saved["body"]:
            raise RuntimeError("报告应说明回测结果和适用范围")
        chat = ok(client.put(project + "/assistant/conversation"))
        messages = "conversations/" + chat["id"] + "/messages"
        for text in ("推荐方案", "确认五角色评审"):
            reply = ok(
                client.post(
                    messages,
                    json={
                        "step": 4,
                        "experiment_id": exp["id"],
                        "text": text,
                        "client_id": uuid4().hex,
                    },
                )
            )
            client.get("messages/" + reply["reply_id"] + "/stream").raise_for_status()
            msg = ok(client.get(messages))["items"][-1]
            if "相对偏差" not in msg["text"] or msg["context"]["budget"]["requests"]:
                raise RuntimeError("未通过回测时应解释偏差并暂停模型调用")
    else:
        raise RuntimeError("缺少回测说明")
    return exp["id"], {
        "scope_note": report.get("calibration_note"),
        "day": str(day),
        "diagnostic": {
            k: v
            for k, v in report.get("recheck", {}).items()
            if k != "previous_experiment_id"
        },
        "profile": draft["conditions"]["extra_conditions"]["calibration"],
        "manual_minutes": draft["conditions"]["workloads"][0]["base_human_minutes"],
        "result": report["history"],
        "verdict": report["status"],
        "feedback": report["feedback"],
    }


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--repair", action="store_true", help="复现原误差、同日诊断和后续日期复查"
    )
    parser.add_argument(
        "--holdout", action="store_true", help="按时间向前滚动，验证后续十个工作日"
    )
    parser.add_argument(
        "--forward", action="store_true", help="验证 1 月 30 日起十个工作日"
    )
    parser.add_argument(
        "--late", action="store_true", help="验证 2 月 13 日起十个工作日"
    )
    parser.add_argument(
        "--method",
        choices=["queue", "recent_wait", "adaptive", "weekday", "auto", "both"],
        default="queue",
    )
    args = parser.parse_args()
    rows, excluded = read_log(args.archive)
    with TemporaryDirectory() as d:
        os.environ["DATABASE_URL"] = f"sqlite:///{d}/test.db"
        os.environ["EM_LLM_PROVIDER"] = "offline"
        os.environ["EM_STORAGE"] = f"{d}/files"
        from app.core.config import Settings
        from app.main import create_app

        command.upgrade(Config("alembic.ini"), "head")
        app = create_app(Settings(engine="agentsociety", orchestrator="direct"))
        with TestClient(app, base_url="http://testserver/api/v1/") as c:
            ids = setup(c)
            print(
                json.dumps(
                    {"source": SOURCE, "retained": len(rows), "excluded": excluded},
                    ensure_ascii=False,
                ),
                flush=True,
            )
            if args.repair:
                before, failure = run(c, ids, rows, date(2012, 1, 9), "queue")
                assert failure["verdict"] == "returned"
                method = failure["diagnostic"]["suggested_method"]
                fixed, replay = run(c, ids, rows, date(2012, 1, 9), method, before)
                _, later = run(c, ids, rows, date(2012, 1, 12), method, fixed)
                for row in (failure, replay, later):
                    row["profile"].pop("previous_experiment_id", None)
                    print(json.dumps(row, ensure_ascii=False), flush=True)
                return
            days = (*range(16, 21), *range(23, 28)) if args.holdout else (9, 10, 11)
            dates = [date(2012, 1, d) for d in days]
            if args.forward:
                dates = [date(2012, 1, d) for d in (30, 31)] + [
                    date(2012, 2, d) for d in (1, 2, 3, 6, 7, 8, 9, 10)
                ]
            if args.late:
                dates = [date(2012, 2, d) for d in (*range(13, 18), *range(20, 25))]
            methods = (
                ("queue", "recent_wait") if args.method == "both" else (args.method,)
            )
            previous = {}
            for day in dates:
                for method in methods:
                    eid, result = run(c, ids, rows, day, method, previous.get(method))
                    if args.forward or args.late:
                        assert result["profile"].pop(
                            "previous_experiment_id", None
                        ) == previous.get(method)
                        previous[method] = eid
                    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
