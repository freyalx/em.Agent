"""Independent checks against structured evidence and canonical task events."""

import heapq
import itertools
from collections import Counter, defaultdict
from math import isclose, isfinite


def verify_claim(claim, bank):
    """Every cited object and unit must match. Do not guess the meaning of prose."""

    def number(n):
        return type(n) in (int, float) and isfinite(n)

    actual = bank.get(claim.get("evidence_id"))
    if not actual:
        return ["缺少证据"]
    fields = ("subject", "metric", "scope", "unit")
    errors = [
        key for key in fields if not actual.get(key) or claim.get(key) != actual[key]
    ]
    value = actual.get("value")
    if (
        not number(value)
        or not number(claim.get("value"))
        or not isclose(claim["value"], value, rel_tol=1e-9, abs_tol=1e-9)
    ):
        errors.append("value")
    if any(k in claim for k in ("reference_id", "direction", "reference_subject")):
        ref = bank.get(claim.get("reference_id"))
        if (
            not ref
            or not number(ref.get("value"))
            or not number(value)
            or not ref.get("subject")
            or ref["subject"] != claim.get("reference_subject")
            or ref["subject"] == actual.get("subject")
            or any(ref.get(k) != actual.get(k) for k in fields[1:])
        ):
            errors.append("reference")
        elif claim.get("direction") != (
            "higher"
            if value > ref["value"]
            else "lower"
            if value < ref["value"]
            else "equal"
        ):
            errors.append("direction")
    return errors


def historical_deviation(history, baseline, snapshot, plan_id):
    """Compare a user-supplied historical aggregate only when the cohort matches."""
    if not history:
        return {"status": "hypothetical", "values": []}
    counts = Counter()
    for w in snapshot["workloads"]:
        counts[w["task_type"]] += w["count"]
    if (
        not isinstance(history, dict)
        or not isinstance(history.get("source"), str)
        or not history["source"].strip()
        or history.get("plan_version_id") != plan_id
        or not plan_id
        or history.get("horizon_minutes") != snapshot["horizon_minutes"]
        or history.get("counts") != dict(counts)
        or not isinstance(history.get("metrics"), list)
    ):
        return {"status": "incompatible", "values": []}
    units = {
        "resolution_rate": "ratio",
        "response_time_minutes": "minutes",
        "human_operations": "ops",
        "operating_cost": snapshot["unit_costs"].get("currency", "CNY"),
    }
    seen = set()
    values = []
    for item in history["metrics"]:
        if not isinstance(item, dict):
            return {"status": "incompatible", "values": []}
        key, actual = item.get("metric"), item.get("value")
        if (
            not isinstance(key, str)
            or key not in units
            or key in seen
            or item.get("unit") != units[key]
            or type(actual) not in (int, float)
            or not isfinite(actual)
            or actual < 0
            or (key == "resolution_rate" and actual > 1)
            or baseline.get(key) is None
        ):
            return {"status": "incompatible", "values": []}
        seen.add(key)
        delta = baseline[key] - actual
        values.append(
            {
                "metric": key,
                "unit": units[key],
                "actual": actual,
                "estimate": baseline[key],
                "delta": delta,
                "relative_error": abs(delta) / actual if actual else None,
            }
        )
    return {
        "status": "compared" if values else "incompatible",
        "source": history["source"],
        "values": values,
    }


def audit_run(events, model, config, snapshot):
    """Rebuild expected order and charges without trusting AI-authored explanations."""
    rules = {r["task_type"]: r for r in model["rules"]}
    assigned = {a["task_type"]: a for a in config["task_allocations"]}
    costs = snapshot["unit_costs"]
    wage = costs.get("human_hourly_cost")
    staff = model["capacities"] | config.get("role_capacities", {})
    extra = snapshot.get("extra_conditions", {})
    calendars = extra.get("role_calendars", {})
    occupied = defaultdict(list)
    waits = []
    review_wait = 0.0
    units = {t["task_type"]: t for t in snapshot["workloads"]}
    tasks = defaultdict(list)
    errors, examples = Counter(), []
    human_minutes = charge = 0.0
    unknown = False
    durations = []
    operations = resolved = 0

    def fail(task, reason):
        errors[reason] += 1
        if len(examples) < 16:
            examples.append({"task_id": task, "reason": reason})

    last_time = 0
    for index, event in enumerate(events, 1):
        if event["seq"] != index or event["timestamp_minutes"] < last_time:
            fail(event["task_id"], "原始事件编号或时间不连续")
        last_time = event["timestamp_minutes"]
        tasks[event["task_id"]].append(event)
    arrivals = {}
    for task, trace in tasks.items():
        trace.sort(key=lambda e: e["seq"])
        name = trace[0]["task_type"]
        rule, allocation = rules.get(name), assigned.get(name)
        types = [e["event_type"] for e in trace]
        arrivals[task] = (name, trace[0]["timestamp_minutes"])
        if (
            not rule
            or not allocation
            or name not in units
            or any(e["task_type"] != name for e in trace)
        ):
            fail(task, "任务与模型或方案不符")
            continue
        if (
            types[0] != "task_created"
            or types.count("task_created") != 1
            or types[-1] not in {"task_completed", "task_failed"}
            or types.count("task_completed") + types.count("task_failed") != 1
            or any(
                a["timestamp_minutes"] > b["timestamp_minutes"] or a["seq"] == b["seq"]
                for a, b in itertools.pairwise(trace)
            )
        ):
            fail(task, "事件首尾或顺序异常")
        waiting = 0
        previous = trace[0]["timestamp_minutes"]
        for event in trace:
            end = event["timestamp_minutes"]
            if event["event_type"] in {
                "human_processed",
                "ai_processed",
                "review_completed",
            }:
                duration = event.get("work_minutes", 0)
                start = end - duration
                wait = event.get("wait_minutes", 0)
                if (
                    duration < 0
                    or wait < 0
                    or not isclose(start - previous, wait, abs_tol=1e-6)
                ):
                    fail(task, "逐单等待、工作时长与事件时间不符")
                if event["event_type"] == "human_processed" and wait + 1e-6 < extra.get(
                    "intake_delay_minutes", 0
                ):
                    fail(task, "人工开始时间早于校准的受理等待")
                waiting += wait
                if event["event_type"] == "review_completed":
                    review_wait += wait
                machine = event["event_type"] == "ai_processed"
                role = None if machine else event.get("actor_role_id")
                if machine and (
                    event.get("actor_type") != "ai" or event.get("actor_role_id")
                ):
                    fail(task, "AI 处理主体不符")
                if duration > 0:
                    occupied[role].append((start, end, task))
            elif (
                not isclose(end, previous, abs_tol=1e-6)
                or event.get("work_minutes")
                or event.get("wait_minutes")
            ):
                fail(task, "非处理事件不应额外占用时间")
            previous = end
        if types[-1] == "task_completed":
            waits.append(waiting)
            durations.append(
                trace[-1]["timestamp_minutes"] - trace[0]["timestamp_minutes"]
            )
            resolved += trace[-1].get("outcome") in ("resolved", None)
        ai = "ai_processed" in types
        if (
            ai
            and (
                not rule["ai_allowed"]
                or rule.get("human_only")
                or allocation["handler_type"] == "human"
                or allocation["handler_type"] == "hybrid"
                and allocation["ai_share"] == 0
            )
            or not ai
            and (allocation["handler_type"] == "ai" or allocation.get("ai_share") == 1)
        ):
            fail(task, "实际分流违反权限或方案")
        attempts = [e for e in trace if e["event_type"] == "ai_processed"]
        retries = units[name].get("retry_error_rates", [])
        expected = [] if ai else ["human_processed"]
        for index, attempt in enumerate(attempts):
            expected.append("ai_processed")
            if (
                index > len(retries)
                or index
                and attempts[index - 1].get("outcome") != "rework"
            ):
                fail(task, "AI 返工次数或触发条件不符")
            if attempt.get("outcome") == "rework":
                expected.append("rework_triggered")
                if index == len(retries):
                    expected += ["handoff_to_human", "human_processed"]
                elif index == len(attempts) - 1:
                    fail(task, "缺少应执行的返工")
        if [
            k
            for k in types
            if k
            in {
                "ai_processed",
                "rework_triggered",
                "handoff_to_human",
                "human_processed",
            }
        ] != expected:
            fail(task, "处理或异常接手不完整")
        triggers = {"all", name, units[name]["business_category"]}
        if ai:
            triggers.update({"ai_handled", "ai_task:" + name})
        required = Counter(
            r["reviewer_role_id"]
            for r in config.get("review_rules", [])
            if r["required"] and r["trigger"] in triggers
        )
        if ai and (reviewer := rule.get("ai_reviewer_id")):
            required[reviewer] = max(1, required[reviewer])
        done, queued = Counter(), Counter()
        for e in trace:
            k, role = e["event_type"], e.get("actor_role_id")
            if k == "review_queued":
                queued[role] += 1
            if k == "review_completed":
                if not queued[role] or e["seq"] <= max(
                    (
                        x["seq"]
                        for x in trace
                        if x["event_type"] in ("human_processed", "ai_processed")
                    ),
                    default=0,
                ):
                    fail(task, "复核时序错误")
                queued[role] -= 1
                done[role] += 1
            if k == "human_processed" and role != allocation["role_id"]:
                fail(task, "接手岗位错误")
            if k not in {"human_processed", "review_completed", "ai_processed"}:
                continue
            work = e.get("work_minutes", 0)
            field = {
                "human_processed": "base_human_minutes",
                "review_completed": "review_minutes",
                "ai_processed": "base_ai_minutes",
            }[k]
            if not isclose(work, units[name][field], abs_tol=1e-6):
                fail(task, "处理耗时与输入不符")
            if k == "ai_processed":
                price = allocation.get("ai_unit_cost")
                if price is None:
                    price = costs.get("default_ai_unit_cost")
                unknown |= price is None
                charge += price or 0
                observed = e.get("ai_cost")
            else:
                if not staff.get(role) or e.get("actor_type") != "human":
                    fail(task, "人工岗位或容量错误")
                operations += 1
                human_minutes += work
                price = work * wage / 60 if wage is not None else None
                observed = e.get("human_cost")
            if (
                (observed is None) != (price is None)
                or price is not None
                and not isclose(observed, price, abs_tol=1e-6)
            ):
                fail(task, "事件费用与单价不符")
        if done != required or any(queued.values()):
            fail(task, "强制复核缺失或岗位不符")
    for role, intervals in occupied.items():
        limit = staff.get(role) if role is not None else extra.get("ai_parallelism")
        calendar = calendars.get(role)
        active = []
        for start, end, task in sorted(intervals):
            while active and active[0] <= start + 1e-7:
                heapq.heappop(active)
            on_duty = limit
            if calendar and calendar.get("staffing"):
                on_duty = next(
                    (
                        n
                        for (a, b), n in zip(
                            calendar["windows"], calendar["staffing"], strict=True
                        )
                        if a <= start + 1e-7 and end <= b + 1e-7
                    ),
                    0,
                )
                if on_duty > (limit or 0):
                    fail(task, "在岗人数超过岗位容量")
            if on_duty is not None and len(active) >= on_duty:
                fail(
                    task,
                    "AI 并发超过上限"
                    if role is None
                    else "同一时刻岗位占用超过排班人数",
                )
            heapq.heappush(active, end)
            if calendar:
                windows = calendar["windows"]
                if not any(a <= start + 1e-7 and end <= b + 1e-7 for a, b in windows):
                    fail(task, "人工处理跨越停工时段")
                worked = sum(
                    max(0, min(start, b) - a)
                    * (
                        calendar["staffing"][i]
                        if calendar.get("staffing")
                        else limit or 0
                    )
                    for i, (a, b) in enumerate(windows)
                )
                if worked + 1e-6 < calendar.get("opening_load_minutes", 0):
                    fail(task, "期初积压尚未清空就处理新任务")
    expected_counts = Counter()
    for item in snapshot["workloads"]:
        expected_counts[item["task_type"]] += item["count"]
    if not arrivals or Counter(t[0] for t in arrivals.values()) != expected_counts:
        fail(None, "来单量与输入不一致")
    payroll = (
        sum(
            max(0, min(b, snapshot["horizon_minutes"]) - a) * headcount
            for role, n in staff.items()
            for cal in [
                calendars.get(role) or {"windows": [(0, snapshot["horizon_minutes"])]}
            ]
            for (a, b), headcount in zip(
                cal["windows"],
                cal.get("staffing") or [n] * len(cal["windows"]),
                strict=True,
            )
        )
        * wage
        / 60
        if wage is not None
        else None
    )
    labor = human_minutes * wage / 60 if wage is not None else None
    return {
        "issues": dict(errors),
        "examples": examples,
        "arrivals": arrivals,
        "human_minutes": human_minutes,
        "wait_minutes": sum(waits) / len(waits)
        if waits and resolved == len(tasks)
        else None,
        "response_time_minutes": sum(durations) / len(durations) if durations else None,
        "resolution_rate": resolved / len(tasks) if tasks else None,
        "human_operations": operations,
        "review_wait_minutes": review_wait,
        "labor_cost": labor,
        "shift_payroll": payroll,
        "ai_charge": None if unknown else charge,
        "operating_cost": None if labor is None or unknown else labor + charge,
        "shift_budget": None if payroll is None or unknown else payroll + charge,
    }
