import json
import re
from pathlib import Path

import pytest
from app.modules.experiments.models import Experiment, Run, RunMetric
from app.modules.reports.models import Finding, Report
from app.modules.reports.schemas import FindingCreateRequest, ReportCreateRequest
from app.modules.zpj_contracts import (
    NotFoundError,
    PageParams,
    ReportDetail,
    ReportPage,
    ReportReader,
)
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import func, select, update

from .conftest import BASE, PROJECT, created, frozen_plan


def path(parent):
    return f"{BASE}/experiments/{parent['id']}"


def draft(parent):
    return {"title": "退款复盘", "run_ids": [r["id"] for r in parent["runs"]]}


def evidence(client, parent):
    run_id = parent["runs"][1]["id"]
    response = client.get(f"{BASE}/runs/{run_id}/events?event_type=review_completed")
    assert response.status_code == 200
    event = response.json()["items"][0]
    return {
        "run_id": run_id,
        "content": "发现审核等待",
        "evidence_ref": {k: event[k] for k in ("task_id", "stage", "event_id", "seq")},
    }


def validate_contract(route, body):
    doc = (Path(__file__).resolve().parents[3] / "docs/contracts_zpj.md").read_text(
        encoding="utf-8"
    )
    section = doc.split(f"### GET `{route}`", 1)[1].split("### GET", 1)[0]
    schema = json.loads(re.findall(r"```json\n(.*?)\n```", section, re.DOTALL)[1])
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(body)


def test_cross_page_flow_and_contract(client, parent, change, jobs, db, report_service):
    ref = evidence(client, parent)
    found = created(client.post(path(parent) + "/findings", json=ref))
    assert found["evidence_ref"]["event_id"] == ref["evidence_ref"]["event_id"]
    child = created(client.post(path(parent) + "/retests", json=change))
    assert jobs[child["id"]].result(timeout=10).status == "completed"
    assert child["snapshot_id"] == parent["snapshot_id"]
    body = draft(parent) | {
        "finding_ids": [found["id"]],
        "summary_text": "退款审核分析",
        "assistant_explanations": ["排队与复核容量有关"],
        "assistant_estimates": ["待更多样本验证"],
    }
    report = created(client.post(path(parent) + "/reports", json=body))
    listing = client.get(BASE + "/me/reports").json()
    validate_contract(BASE + "/me/reports", listing)
    assert ReportPage.model_validate(listing).total == 1
    assert "body" not in listing["items"][0] and "run_ids" not in listing["items"][0]
    report_id = listing["items"][0]["id"]
    reopened = client.get(f"{BASE}/reports/{report_id}").json()
    validate_contract(BASE + "/reports/{id}", reopened)
    assert reopened == report and report["run_ids"] == body["run_ids"]
    reader: ReportReader = report_service.bind(db)
    assert reader.get_report("A", report_id) == ReportDetail.model_validate(report)
    assert reader.list_my_reports("A", PageParams()) == ReportPage.model_validate(listing)
    with pytest.raises(NotFoundError):
        reader.get_report("B", report_id)
    with pytest.raises(NotFoundError):
        reader.list_my_reports("B", PageParams())
    text = report["body"]
    for heading in (
        "## 运行数据（来自沙盘实测）",
        "## 复盘发现",
        "## 助手原因解释（非实测数据）",
        "## 助手预估（非实测数据）",
    ):
        assert heading in text
    assert (
        "退款审核分析" in text
        and ref["content"] in text
        and ref["evidence_ref"]["event_id"] in text
    )
    assert "排队与复核容量有关" in text and "待更多样本验证" in text
    assert "A V1" in text and "B V1" in text and "样本数 80" in text
    for run in parent["runs"]:
        records = db.scalars(
            select(RunMetric).where(
                RunMetric.run_id == run["id"],
                RunMetric.time_bucket == "ALL",
                RunMetric.business_category == "ALL",
            )
        ).all()
        assert len(records) == 5
        for m in records:
            assert f"{float(m.value):.6f}".rstrip("0").rstrip(".") + " " + m.unit in text


def test_three_kinds_paging_and_section_boundaries(client, parent):
    ref = evidence(client, parent)
    ids = []
    for kind, content in [
        ("observation", "实测等待"),
        ("assistant_explanation", "原因分析"),
        ("estimate", "预计变化"),
    ]:
        found = created(
            client.post(path(parent) + "/findings", json=ref | {"kind": kind, "content": content})
        )
        ids.append(found["id"])
        page = client.get(
            path(parent) + "/findings", params={"kind": kind, "run_id": ref["run_id"]}
        ).json()
        assert page["items"] == [found] and page["total"] == 1
    page = client.get(path(parent) + "/findings?page_size=1&page=2").json()
    assert page["total"] == 3 and page["items"][0]["id"] == ids[1]
    report = created(
        client.post(path(parent) + "/reports", json=draft(parent) | {"finding_ids": ids})
    )
    _, data, obs, explain, estimate = report["body"].split("\n## ")
    assert "实测等待" in obs and "原因分析" in explain and "预计变化" in estimate
    assert "原因分析" not in data + obs and "预计变化" not in data + obs + explain


def test_invalid_evidence(client, parent):
    url = path(parent) + "/findings"
    data = evidence(client, parent)
    for ref in [{}, {"seq": 1}, {"note": "只有说明"}, {"stage": "   "}]:
        assert client.post(url, json=data | {"evidence_ref": ref}).status_code == 422
    for ref in [{"event_id": "forged"}, data["evidence_ref"] | {"stage": "other"}]:
        response = client.post(url, json=data | {"evidence_ref": ref})
        assert response.status_code == 422 and response.json()["code"] == "invalid_evidence_ref"
    assert client.get(url).json()["total"] == 0
    created(client.post(url, json=data | {"evidence_ref": {"replay_location": "业务回放第 2 行"}}))


def test_report_immutable_after_new_plan_and_experiment(client, parent, jobs, db):
    old = created(client.post(path(parent) + "/reports", json=draft(parent)))
    plan = frozen_plan(
        client, {"previous_version_id": parent["runs"][1]["plan_version_id"], "title": "新版对照"}
    )
    assert plan["version"] == 2
    new = created(
        client.post(
            PROJECT + "/experiments",
            json={
                "model_version_id": parent["model_version_id"],
                "snapshot_id": parent["snapshot_id"],
                "plan_version_ids": [plan["id"]],
            },
        )
    )
    assert jobs[new["id"]].result(timeout=10).status == "completed"
    another = created(client.post(path(new) + "/reports", json=draft(new)))
    assert "新版对照 V2" in another["body"] and "缺少有效基线" in another["body"]
    assert "新版对照" not in old["body"]
    db.execute(
        update(RunMetric)
        .where(RunMetric.run_id.in_(old["run_ids"]), RunMetric.value.is_not(None))
        .values(value=999)
    )
    db.commit()
    assert client.get(f"{BASE}/reports/{old['id']}").json() == old
    page = client.get(BASE + "/me/reports?page=2&page_size=1").json()
    assert page["total"] == 2 and page["items"][0]["id"] == old["id"]


def test_cross_experiment_refs_and_missing_ids(client, parent, change, jobs):
    ref = evidence(client, parent)
    finding = created(client.post(path(parent) + "/findings", json=ref))
    child = created(client.post(path(parent) + "/retests", json=change))
    jobs[child["id"]].result(timeout=10)
    for response in [
        client.post(path(child) + "/findings", json=ref),
        client.post(path(child) + "/reports", json=draft(parent)),
        client.post(path(child) + "/reports", json=draft(child) | {"finding_ids": [finding["id"]]}),
    ]:
        assert response.status_code == 409 and response.json()["code"] == "plan_version_mismatch"
    for response in [
        client.post(path(parent) + "/findings", json=ref | {"run_id": "missing"}),
        client.post(path(parent) + "/reports", json=draft(parent) | {"run_ids": ["missing"]}),
        client.post(path(parent) + "/reports", json=draft(parent) | {"finding_ids": ["missing"]}),
        client.get(BASE + "/reports/missing"),
    ]:
        assert response.status_code == 404
    assert client.get(BASE + "/me/reports").json()["total"] == 0


def test_custom_body_and_invalid_report_fields(client, parent):
    data = draft(parent)
    url = path(parent) + "/reports"
    for override in [
        {"title": "  "},
        {"body": " "},
        {"run_ids": []},
        {"run_ids": data["run_ids"] * 2},
        {"finding_ids": ["f", "f"]},
        {"assistant_estimates": ["  "]},
    ]:
        assert client.post(url, json=data | override).status_code == 422
    assert created(client.post(url, json=data | {"body": "自定义正文"}))["body"] == "自定义正文"
    report = created(
        client.post(
            url,
            json=data
            | {
                "body": "自定义正文",
                "assistant_explanations": ["可能原因"],
                "assistant_estimates": ["成本预估"],
            },
        )
    )
    assert report["body"].startswith("自定义正文")
    assert "## 助手原因解释（非实测数据）" in report["body"] and "可能原因" in report["body"]
    assert "## 助手预估（非实测数据）" in report["body"] and "成本预估" in report["body"]


def test_findings_and_reports_flush_without_commit(db, sessions, report_service, parent, client):
    finding = report_service.create_finding(
        db, parent["id"], FindingCreateRequest(**evidence(client, parent))
    )
    report = report_service.create_report(
        db, parent["id"], ReportCreateRequest(**draft(parent), finding_ids=[finding.id])
    )
    assert finding.content in report.body
    with sessions() as other:
        assert other.get(Finding, finding.id) is None and other.get(Report, report.id) is None
    db.rollback()
    assert db.get(Finding, finding.id) is None and db.get(Report, report.id) is None


@pytest.mark.parametrize(("user", "status"), [("B", 404), (None, 401)])
def test_every_new_endpoint_checks_permissions_first(client, parent, auth, user, status):
    ref = evidence(client, parent)
    created(client.post(path(parent) + "/findings", json=ref))
    report = created(client.post(path(parent) + "/reports", json=draft(parent)))
    auth.switch_user(user)
    for response in [
        client.get(f"{BASE}/runs/{ref['run_id']}/events?page=0"),
        client.get(path(parent) + "/findings?kind=bad"),
        client.post(path(parent) + "/findings", json={}),
        client.post(path(parent) + "/retests", json={}),
        client.post(path(parent) + "/reports", json={}),
        client.get(f"{BASE}/reports/{report['id']}"),
    ]:
        assert response.status_code == status, response.text
        assert response.json()["detail"] is None
    page = client.get(BASE + "/me/reports")
    if user is None:
        assert page.status_code == 401
    else:
        assert page.json() == {"items": [], "total": 0, "page": 1, "page_size": 20}


def test_foreign_ids_in_owned_experiment_return_404(client, db, parent):
    foreign = Experiment(
        project_id="project-b", model_version_id="refund-b", snapshot_id=parent["snapshot_id"]
    )
    db.add(foreign)
    db.flush()
    run = Run(experiment_id=foreign.id, plan_version_id=parent["runs"][0]["plan_version_id"])
    db.add(run)
    db.flush()
    finding = Finding(
        experiment_id=foreign.id,
        run_id=run.id,
        kind="observation",
        content="私有",
        evidence_ref={"stage": "ai"},
    )
    db.add(finding)
    db.commit()
    for response in [
        client.post(
            path(parent) + "/findings",
            json={"run_id": run.id, "content": "内容", "evidence_ref": {"stage": "ai"}},
        ),
        client.post(path(parent) + "/reports", json=draft(parent) | {"run_ids": [run.id]}),
        client.post(path(parent) + "/reports", json=draft(parent) | {"finding_ids": [finding.id]}),
    ]:
        assert response.status_code == 404
    assert db.scalar(select(func.count()).select_from(Report)) == 0


def test_failed_run_is_not_presented_as_a_zero_measurement(client, parent, adapter, jobs):
    adapter.fail_plan_ids = {parent["runs"][1]["plan_version_id"]}
    initial = created(
        client.post(
            PROJECT + "/experiments",
            json={
                "model_version_id": parent["model_version_id"],
                "snapshot_id": parent["snapshot_id"],
                "plan_version_ids": [r["plan_version_id"] for r in parent["runs"]],
                "baseline_plan_version_id": parent["baseline_plan_version_id"],
            },
        )
    )
    assert jobs[initial["id"]].result(timeout=10).status == "partial_failed"
    report = created(client.post(path(initial) + "/reports", json=draft(initial)))
    body = report["body"]
    assert "故障注入" in body and "640 CNY" in body
    assert "暂无已完成的运行指标" in body and body.count("operating_cost") == 1


def test_report_storage_constraints(db, parent):
    from sqlalchemy.exc import IntegrityError

    db.add(
        Report(
            project_id=parent["project_id"],
            experiment_id=parent["id"],
            title="缺运行",
            body="正文",
            run_ids=[],
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
    db.add(
        Finding(
            experiment_id=parent["id"],
            run_id=parent["runs"][0]["id"],
            evidence_ref={"stage": "human"},
            content="发现",
            kind="unknown",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
