"""Deterministic analysis of a single comparison scope. No persistence or model calls."""

from collections import Counter
from itertools import combinations
from math import fsum


def aggregate_events(events):
    """Aggregate one replay slice by unique task, counting operations rather than log lines."""
    rows = list(events)
    created = {e.task_id: e.task_type for e in rows if e.event_type == "task_created"}
    ai = {e.task_id for e in rows if e.event_type == "ai_processed"}
    if not created or not ai.issubset(created):
        return None
    counts = Counter(created.values())
    routed = Counter(created[k] for k in ai)
    humans = [e for e in rows if e.actor_type == "human"]
    parts = Counter()
    for event in humans:
        if event.event_type == "review_completed":
            kind = "review" if event.task_id in ai else "other"
        elif event.event_type == "human_processed":
            kind = "handoff" if event.task_id in ai else "manual"
        else:
            kind = "other"
        parts[kind] += event.human_ops

    def charge(items):
        return None if None in items else fsum(items)

    return {
        "arrivals": dict(counts),
        "routed": dict(routed),
        "manual": parts["manual"],
        "handoff": parts["handoff"],
        "review": parts["review"],
        "other": parts["other"],
        "human_minutes": fsum(e.work_minutes for e in humans),
        "human_cost": charge(
            [e.human_cost for e in humans if e.work_minutes or e.human_ops]
        ),
        "ai_charge": charge(
            [e.ai_cost for e in rows if e.event_type == "ai_processed"]
        ),
        "task_id": next(
            (
                e.task_id
                for e in humans
                if e.task_id in ai and e.event_type == "human_processed"
            ),
            next(iter(created)),
        ),
    }


def _retest(row, rules, capacities, *, allocation_only=False):
    config = row["config"]
    reviewers = [r["reviewer_role_id"] for r in config["review_rules"] if r["required"]]
    staff = capacities | config["role_capacities"]
    for role in [] if allocation_only else reviewers:
        if role in staff and "." not in role and not any(c.isspace() for c in role):
            path = "role_capacities." + role
            before = staff[role]
            after = before + 1
            reason = "仅增加一名复核人员，检验复核容量能否缓解等待。此为增员敏感性测试，不作为原编制内方案。"
            break
    else:
        for i, a in enumerate(config["task_allocations"]):
            if a["handler_type"] == "hybrid" and any(
                r["task_type"] == a["task_type"] and r.get("ai_allowed") for r in rules
            ):
                path = f"task_allocations.{i}.ai_share"
                before = a["ai_share"]
                after = 0.75 if before < 0.75 else 0.5
                reason = (
                    "仅改变" + a["task_type"] + "的 AI 分担比例，检验人工负荷变化。"
                )
                break
        else:
            return None
    return {
        "base_plan_version_id": row["plan_version_id"],
        "compare_with_source": True,
        "keep_baseline": False,
        "single_change": {
            "path": path,
            "old_value": before,
            "new_value": after,
            "reason": reason,
        },
        "plan_title": f"{row['plan_title']} · 复验 {before}→{after}",
        "title": "同输入单因素复验",
    }


def analyze_experiment_insights(model: dict, runs: list, seed: int) -> dict:
    """Analyze completed runs of one immutable snapshot. Missing values stay unavailable."""
    bank = {}
    allocations, ops, costs, findings, matrix = [], [], [], [], []
    rows = []
    currency = next(
        (
            m.get("unit", "CNY")
            for r in runs
            for m in r["metrics"]
            if m["metric_key"] == "operating_cost"
        ),
        "CNY",
    )
    money = "元" if currency == "CNY" else currency
    baseline = next(
        (
            (r.get("events") or {}).get("human_minutes")
            for r in runs
            if r["is_baseline"]
        ),
        None,
    )
    for r in runs:
        if r["status"] != "completed":
            continue
        event = r.get("events")
        metrics = {m["metric_key"]: m["value"] for m in r["metrics"]}
        staff = r.get("staffing") or {}
        stages = r["stages"]
        review = next((s for s in stages if s["stage"] == "review"), {})
        label = {k: r[k] for k in ("run_id", "plan_version_id", "plan_title")}
        ref = "E" + str(len(bank) + 1)
        wait = review.get("total_wait_minutes", 0) if event else None
        bank[ref] = {
            **label,
            "source": "comparison",
            "metrics": metrics,
            "stage": "review",
            "wait_minutes": wait,
            "task_id": review.get("longest_wait_task_id"),
            "shift_budget": staff.get("shift_budget"),
            "shift_payroll": staff.get("shift_payroll"),
            "currency": currency,
        }
        ids = [ref]
        summary = {
            **r,
            "ids": ids,
            "resolution": metrics.get("resolution_rate"),
            "time": metrics.get("response_time_minutes"),
            "cost": metrics.get("operating_cost"),
            "ops": metrics.get("human_operations"),
            "work": None,
            "wait": wait,
            "ratio": None,
        }
        rows.append(summary)
        if event:
            ref = "E" + str(len(bank) + 1)
            ids.append(ref)
            bank[ref] = {**label, "source": "events.jsonl", **event, "seed": seed}
            summary["work"] = event["human_minutes"]
            summary["ratio"] = sum(event["routed"].values()) / sum(
                event["arrivals"].values()
            )
            targets = {
                a["task_type"]: a["ai_share"] for a in r["config"]["task_allocations"]
            }
            bank[ref]["target_share"] = {t: targets.get(t) for t in event["arrivals"]}
            bank[ref]["actual_share"] = {
                t: event["routed"].get(t, 0) / n for t, n in event["arrivals"].items()
            }
            for task, n in sorted(event["arrivals"].items()):
                count = event["routed"].get(task, 0)
                allocations.append(
                    {
                        **label,
                        "task_type": task,
                        "target_share": targets.get(task),
                        "actual_share": count / n,
                        "ai_count": count,
                        "total": n,
                        "seed": seed,
                        "explanation": "按随机种子逐单抽样，实际比例可能偏离目标。",
                        "evidence_ids": [ref],
                    }
                )
            total = sum(event[k] for k in ("manual", "handoff", "review", "other"))
            ops.append(
                {
                    **label,
                    **{k: event[k] for k in ("manual", "handoff", "review", "other")},
                    "total": total,
                    "verified": total == summary["ops"],
                    "evidence_ids": ids,
                }
            )
        released = (
            baseline - summary["work"] if baseline is not None and event else None
        )
        if event:
            bank[ref].update(
                released_minutes=released,
                released_hours=released / 60 if released is not None else None,
            )
        costs.append(
            {
                **label,
                "currency": money,
                "operating_cost": summary["cost"],
                "shift_budget": staff.get("shift_budget"),
                "human_cost": (event or {}).get("human_cost"),
                "ai_charge": (event or {}).get("ai_charge"),
                "shift_payroll": staff.get("shift_payroll"),
                "released_minutes": released,
                "released_hours": released / 60 if released is not None else None,
                "note": "整班预算不含班后加班费。释放人工工时不等于直接节省现金工资。",
                "missing_reason": r.get("note")
                or (None if event else "缺少可核验的回放"),
                "evidence_ids": ids,
            }
        )

    def finding(kind, fact, low, high):
        test = _retest(high, model["rules"], model["capacities"])
        hypothesis = (
            "复核容量可能限制了提速效果"
            if test and test["single_change"]["path"].startswith("role_capacities.")
            else "分流比例可能改变人工负荷"
        )
        if kind == "ops":
            hypothesis = "AI 转人工后的再次处理可能增加操作次数，需单独调整分流比例核对"
            test = next(
                (
                    candidate
                    for row in (high, low)
                    if (
                        candidate := _retest(
                            row,
                            model["rules"],
                            model["capacities"],
                            allocation_only=True,
                        )
                    )
                ),
                None,
            )
        findings.append(
            {
                "kind": kind,
                "observation": fact,
                "hypothesis": hypothesis,
                "evidence_ids": low["ids"] + high["ids"],
                "suggested_retest": test,
            }
        )

    # Keep one salient contrast per metric instead of repeating all pairwise deltas.
    contrasts = {}
    for low, high in combinations(
        sorted((x for x in rows if x["ratio"] is not None), key=lambda x: x["ratio"]), 2
    ):
        if low["ratio"] == high["ratio"]:
            continue
        for k, title, unit in [
            ("time", "平均办结时长", "分钟"),
            ("wait", "复核累计等待", "分钟"),
            ("ops", "人工操作", "次"),
        ]:
            x, y = low[k], high[k]
            if x is None or y is None or y <= x or (k == "wait" and y < 2 * x):
                continue
            # Compare active pilots first when evaluating the review queue or handoffs.
            rank = (k in ("ops", "wait") and x > 0 and low["ratio"] > 0, y - x)
            if k not in contrasts or rank > contrasts[k][0]:
                contrasts[k] = (
                    rank,
                    f"{high['plan_title']} 的实际 AI 分流比例更高，{title}却高于 {low['plan_title']}（{y:.2f} 对 {x:.2f} {unit}）。",
                    low,
                    high,
                )
    for k in ("time", "wait", "ops"):
        if k in contrasts:
            finding(k, *contrasts[k][1:])

    goals = [
        ("time", "最短办结时间", "分钟"),
        ("cost", "最低运营成本", money),
        ("work", "最低人工负荷", "分钟"),
        ("ops", "最少人工操作", "次"),
        ("wait", "控复核压力稳妥试点", "分钟"),
    ]
    # A cheaper or faster run can simply be leaving more tasks unfinished.
    control = next((r for r in rows if r["is_baseline"]), None)
    reference = control["resolution"] if control else None

    def pilot(row):
        if row is control:
            return "保留参照方案。"
        if reference is None:
            return "请先提供同批来单的参照解决率。"
        before = (control.get("staffing") or {}).get("shift_budget")
        after = (row.get("staffing") or {}).get("shift_budget")
        if before is None or after is None:
            return "请先补齐工资和 AI 单价，核对整班预算。"
        if after > before:
            return f"整班预算从 {before:.2f} 到 {after:.2f} {currency}，需先确认增量预算。"
        return "可考虑小范围试点，若复核积压或差错高于人工基线则回退。"

    def loss(row):
        if reference is None:
            return None
        if row["resolution"] is None:
            return "缺少解决率"
        if row["resolution"] < reference:
            return "解决率低于参照方案"
        return None

    winners = {}
    for key, goal, unit in goals:
        candidates = [
            x for x in rows if x[key] is not None and not loss(x) and (key != "wait" or x["ratio"])
        ]
        if not candidates:
            continue
        winner = min(candidates, key=lambda x: (x[key], not x["is_baseline"], x["run_id"]))
        winners[key] = winner
        alternatives = []
        for other in rows:
            if other is winner:
                continue
            reason = loss(other) or (
                "缺少数据"
                if other[key] is None
                else (
                    "未实际分流至 AI"
                    if other not in candidates
                    else f"{other[key]:.2f} {unit}"
                    + ("（并列）" if other[key] == winner[key] else "")
                )
            )
            alternatives.append(other["plan_title"] + " · " + reason)
        matrix.append(
            {
                "goal": goal,
                "plan_title": winner["plan_title"],
                "run_id": winner["run_id"],
                "reason": f"{winner[key]:.2f} {unit}，在可比方案中最低"
                + ("（仅比较实际启用 AI 的方案）" if key == "wait" else ""),
                "alternatives": alternatives,
                "assumptions": "真实到单波动与审核准确率仍需验证。",
                "pilot": pilot(winner),
                "evidence_ids": list(dict.fromkeys(winner["ids"] + (control["ids"] if control else []))),
            }
        )
    fast, cheap = winners.get("time"), winners.get("cost")
    if (
        fast
        and cheap
        and fast["cost"] is not None
        and cheap["time"] is not None
        and fast["cost"] > cheap["cost"]
        and fast["time"] < cheap["time"]
    ):
        finding(
            "tradeoff",
            f"{cheap['plan_title']} 运营成本最低，{fast['plan_title']} 办结最快，两个目标对应不同方案。",
            fast,
            cheap,
        )
    return {
        "allocation_actuals": allocations,
        "human_ops_breakdown": ops,
        "cost_perspectives": costs,
        "key_findings": findings,
        "decision_matrix": matrix,
        "evidence_bank": bank,
    }


def as_tool():
    from openjiuwen.core.foundation.tool import tool

    return tool(
        name="analyze_experiment_insights",
        description="根据运行指标和业务事件核对决策证据",
        input_params={
            "type": "object",
            "properties": {
                "model": {"type": "object"},
                "runs": {"type": "array", "items": {"type": "object"}},
                "seed": {"type": "integer"},
            },
            "required": ["model", "runs", "seed"],
        },
        auto_extract=False,
    )(analyze_experiment_insights)
