"""Estimate human service times without training on the validation day."""

from collections import Counter, defaultdict
from datetime import date
from statistics import fmean
from typing import Literal, Self

from app.algorithms.queueing import estimate_wait, select_reference
from app.integrations.agentsociety.schemas import (
    InputSnapshotData,
    RoleCalendar,
    TaskWorkloadItem,
)
from pydantic import AwareDatetime, Field, model_validator

from ..plans.schemas import NonBlank
from ..zpj_contracts import Id, Schema, ValidationError
from .schemas import SnapshotCreateRequest


class Observation(Schema):
    task_type: NonBlank
    arrived: AwareDatetime
    started: AwareDatetime
    finished: AwareDatetime

    @model_validator(mode="after")
    def order(self) -> Self:
        if not self.arrived <= self.started < self.finished:
            raise ValueError("请按到达、开始、完成的顺序提供时间，处理时间须为正")
        return self


class CalibrationRequest(Schema):
    source: NonBlank = Field(max_length=180)
    model_version_id: Id
    baseline_plan_version_id: Id
    previous_experiment_id: Id | None = None
    validation_day: date
    start_hour: int = Field(ge=0, le=23)
    end_hour: int = Field(ge=1, le=24)
    max_relative_error: float = Field(ge=0, allow_inf_nan=False)
    seed: int = Field(ge=0)
    role_calendars: dict[NonBlank, RoleCalendar] = Field(default_factory=dict)
    records: list[Observation] = Field(min_length=2, max_length=20000)
    method: Literal["queue", "recent_wait", "adaptive", "weekday", "auto"] = "queue"


def check_manual(plans, tasks):
    for plan in plans:
        allocations = plan.config["task_allocations"]
        if plan.config.get("review_rules") or any(
            a["handler_type"] != "human" for a in allocations
        ):
            raise ValidationError(
                message="人工历史记录只适用于无额外复核的人工方案，请单独提供 AI 和复核耗时"
            )
        if {a["task_type"] for a in allocations} != tasks:
            raise ValidationError(message="历史记录与方案任务不一致，请核对任务范围")


def fit(payload: CalibrationRequest, *, role=None, staff=None) -> SnapshotCreateRequest:
    day = payload.validation_day
    hours = payload.end_hour - payload.start_hour
    if hours <= 0:
        raise ValidationError(message="结束时间须晚于开始时间")
    training = defaultdict(list)
    prior_response = defaultdict(list)
    observed_wait = []
    overnight = 0
    weights = [0] * hours
    counts = Counter()
    response = []
    dates = set()
    skipped = 0
    for row in payload.records:
        d = row.arrived.date()
        h = row.arrived.hour - payload.start_hour
        if not 0 <= h < hours or d > day:
            skipped += 1
        elif d == day:
            counts[row.task_type] += 1
            overnight += row.finished.astimezone(row.arrived.tzinfo).date() > day
            response.append((row.finished - row.arrived).total_seconds() / 60)
            observed_wait.append((row.started - row.arrived).total_seconds() / 60)
        elif row.finished.astimezone(row.arrived.tzinfo).date() < day:
            dates.add(d)
            weights[h] += 1
            training[row.task_type].append(
                (row.finished - row.started).total_seconds() / 60
            )
            prior_response[row.task_type].append(
                (row.finished - row.arrived).total_seconds() / 60
            )
        else:
            skipped += 1
    if not counts or training.keys() != counts.keys():
        raise ValidationError(
            message="每类任务都需要验证日前已办结的历史记录和验证日的来单记录"
        )
    workloads = []
    for task, n in sorted(counts.items()):
        duration = fmean(training[task])
        # Only manual configurations can execute this draft. The SDK requires both fields.
        workloads.append(
            TaskWorkloadItem(
                task_type=task,
                business_category=task,
                count=n,
                base_human_minutes=duration,
                base_ai_minutes=duration,
                review_minutes=0,
                ai_error_rate=0,
            )
        )
    history = {
        "source": payload.source,
        "plan_version_id": payload.baseline_plan_version_id,
        "horizon_minutes": hours * 60,
        "counts": dict(counts),
        "metrics": [
            {
                "metric": "response_time_minutes",
                "value": fmean(response),
                "unit": "minutes",
            }
        ],
        "max_relative_error": payload.max_relative_error,
        "historical_mean_minutes": sum(
            n * fmean(prior_response[t]) for t, n in counts.items()
        )
        / len(response),
        "observed_wait_minutes": fmean(observed_wait),
        "overnight_count": overnight,
    }
    profile = {
        "training_start": str(min(dates)),
        "training_end": str(max(dates)),
        "training_days": len(dates),
        "training_counts": {k: len(v) for k, v in training.items()},
        "validation_day": str(day),
        "validation_count": len(response),
        "excluded_count": skipped,
        "start_hour": payload.start_hour,
        "end_hour": payload.end_hour,
        "scope": "按到达日和当地小时分组。验证日只提供工作量和对照结果。仅限人工方案。"
        + (
            "按指定岗位排班和期初积压计算，未填排班的岗位连续工作。"
            if payload.role_calendars
            else "未计跨班积压和停工。"
        ),
    }
    profile["method"] = payload.method
    extra = {}
    if payload.method != "queue":
        if len(workloads) != 1 or not role or payload.role_calendars:
            raise ValidationError(
                message="近期等待校正适用于单任务、单岗位人工基线。已知真实排班时请直接使用排班回测。"
            )
        duration = workloads[0].base_human_minutes
        try:
            if payload.method == "auto":
                selection = select_reference(payload, staff)
                profile["selection"] = selection
                payload = payload.model_copy(update={"method": selection["simulation"]})
            details = estimate_wait(payload, staff, duration)
        except ValueError as exc:
            raise ValidationError(message=str(exc)) from exc
        profile.update(details)
        profile["scope"] = (
            "按近五个有来单日的等待残差估计共同延迟，开班积压取当时尚未开始的历史任务。假设连续工作，仅用于人工基线诊断，延迟成因未识别。"
        )
        if payload.method in {"adaptive", "weekday"}:
            profile["scope"] = (
                "用已办结历史日回放排队，按向前验证误差选择额外等待估计。处理用时取最近三十个完整日的日均值中位数。仅限人工基线诊断，等待成因待核对。"
            )
            if payload.method == "weekday":
                profile["scope"] = (
                    "比较往日相同星期的相近单量与开班积压，结合近三十个完整日的典型延迟。只核对人工基线，不能据此推断等待成因或 AI 收益。"
                )
            duration = details["service_minutes"]
            workloads[0].base_human_minutes = duration
        extra = {
            "role_calendars": {
                role: {
                    "windows": [[0, 525600]],
                    "opening_load_minutes": details["opening_queue"] * duration,
                }
            },
            "intake_delay_minutes": details["unexplained_minutes"],
        }
    conditions = InputSnapshotData(
        seed=payload.seed,
        horizon_minutes=hours * 60,
        workloads=workloads,
        extra_conditions={
            "arrival_weights": weights,
            "role_calendars": {
                k: v.model_dump(mode="json") for k, v in payload.role_calendars.items()
            },
            "calibration": profile,
            "history": history,
            **extra,
        },
    )
    return SnapshotCreateRequest(
        model_version_id=payload.model_version_id,
        name=f"历史回测 {day}",
        conditions=conditions,
    )


def link_recheck(payload, draft, parent):
    """Keep the original target, error budget and input cohort for a diagnostic replay."""
    extra = parent.snapshot.conditions.extra_conditions
    prior = extra.get("calibration")
    old = extra.get("history")
    submitted = draft.conditions.extra_conditions
    if (
        not isinstance(prior, dict)
        or not isinstance(old, dict)
        or any(
            (
                parent.model_version_id != payload.model_version_id,
                parent.baseline_plan_version_id != payload.baseline_plan_version_id,
                parent.snapshot.seed != payload.seed,
                old.get("source") != payload.source,
                old.get("max_relative_error") != payload.max_relative_error,
                prior.get("start_hour") != payload.start_hour,
                prior.get("end_hour") != payload.end_hour,
                not prior.get("validation_day")
                or prior.get("validation_day") > str(payload.validation_day),
            )
        )
    ):
        raise ValidationError(
            message="复查需沿用原来源、模型、人工基线、时段、种子和误差上限，日期不能倒退"
        )
    same = prior["validation_day"] == str(payload.validation_day)
    if same and any(
        old.get(k) != submitted["history"].get(k)
        for k in ("counts", "metrics", "observed_wait_minutes", "overnight_count")
    ):
        raise ValidationError(message="同日诊断不能更换验证样本或实测结果")
    if (
        same
        and prior.get("method") == payload.method
        and extra.get("role_calendars") == submitted.get("role_calendars")
    ):
        raise ValidationError(message="复查未改变方法或排班，请补充条件或使用后续日期")
    submitted["calibration"].update(
        previous_experiment_id=parent.id,
        check_type="同日诊断" if same else "后续日期复查",
    )


def assess(raw, comparison, baseline):
    """Reject unreliable comparisons without hiding measurements or diagnostic details."""
    metrics = comparison["values"]
    if (
        not isinstance(raw, dict)
        or len(metrics) != 1
        or metrics[0]["metric"] != "response_time_minutes"
    ):
        return "回测缺少同口径的办结时长对照"
    tolerance = raw.get("max_relative_error")
    reference = raw.get("historical_mean_minutes")
    wait = raw.get("observed_wait_minutes")
    overnight = raw.get("overnight_count")
    error = metrics[0]["relative_error"]
    if (
        error is None
        or any(
            type(x) not in (float, int) or x < 0 for x in (tolerance, reference, wait)
        )
        or type(overnight) is not int
        or overnight < 0
        or wait >= metrics[0]["actual"]
        or baseline.get("wait_minutes") is None
    ):
        return "回测的偏差上限、历史均值或排队时间无效"
    actual = metrics[0]["actual"]
    comparison.update(
        max_relative_error=tolerance,
        historical_mean_minutes=reference,
        historical_mean_error=abs(reference - actual) / actual,
        observed_wait_minutes=wait,
        overnight_count=overnight,
        estimated_wait_minutes=baseline["wait_minutes"],
    )
    if error > tolerance:
        return (
            f"平均办结时间实测 {actual:.2f} 分钟，模拟 {metrics[0]['estimate']:.2f} 分钟。"
            f"相对偏差为 {error:.1%}，超过设定上限 {tolerance:.1%}。"
            f"其中排队实测 {wait:.2f} 分钟，模拟 {baseline['wait_minutes']:.2f} 分钟。"
            f"按历史均值估计办结需 {reference:.2f} 分钟。本次有 {overnight} 笔跨日办结，请核对来单、排班和积压情况。"
        )
    return None
