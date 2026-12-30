"""Portable experiment design and evidence-bound trial briefs. No service access."""

from math import isfinite

GOALS = {
    "wait": ("wait_minutes", "平均等待", "minutes"),
    "review": ("review_wait_minutes", "累计复核等待", "minutes"),
    "budget": ("shift_budget", "整班预算", None),
    "operating_cost": ("operating_cost", "按工时计费的运营成本", None),
    "work": ("human_minutes", "人工总工时", "minutes"),
    "relative_human_load": ("relative_human_load", "相对人工负荷", "ratio"),
    "human_operations": ("human_operations", "人工操作", "ops"),
    "response_time_minutes": ("response_time_minutes", "平均办结", "minutes"),
    "resolution_rate": ("resolution_rate", "解决率", "ratio"),
}


def design_trial(arms, baseline, objective, max_runs):
    """One immutable input, one run per distinct plan. Never execute an experiment."""
    issues = []
    ids = [a.get("plan") for a in arms]
    if (
        len(arms) < 2
        or any(not k for k in ids)
        or len(set(ids)) != len(ids)
        or baseline not in ids
    ):
        issues.append("请指定不同的参照方案和候选方案")
    if objective not in GOALS:
        issues.append("请先明确用于判断方案的指标")
    if type(max_runs) is not int or len(arms) > max_runs:
        issues.append("本轮运行次数超过预算，请缩小对照范围")
    for k in ("model", "input", "seed", "scope"):
        values = [a.get(k) for a in arms]
        if (
            not values
            or any(
                (type(v) is not int or v < 0)
                if k == "seed"
                else (not isinstance(v, str) or not v.strip())
                for v in values
            )
            or len(set(values)) != 1
        ):
            issues.append(
                "必须使用相同且明确的"
                + {
                    "model": "模型版本",
                    "input": "业务输入",
                    "seed": "随机种子",
                    "scope": "统计范围",
                }[k]
            )
    return {
        "valid": not issues,
        "issues": issues,
        "baseline": baseline,
        "objective": objective,
        "runs": len(arms) if not issues else 0,
        "arms": arms,
        "rule": "各方案使用同批来单。解决率不可下降。只改一个因素时才分析该因素的影响。",
    }


def pilot_brief(evidence, baseline, candidate, objective, scope):
    """Read paired numbers from their source. Arbitrary prose cannot supply figures."""
    if (
        not baseline
        or not candidate
        or baseline == candidate
        or objective not in GOALS
        or not scope
    ):
        raise ValueError("请指定参照、候选、评价指标和同一统计范围")

    def pair(goal):
        metric, label, unit = GOALS[goal]
        keys = [k + "/" + metric for k in (baseline, candidate)]
        items = []
        for key, run in zip(keys, (baseline, candidate), strict=True):
            r = evidence.get(key)
            if not r:
                return None
            if (
                r.get("subject") != run
                or r.get("metric") != metric
                or r.get("scope") != scope
                or not r.get("unit")
                or unit
                and r["unit"] != unit
                or type(r.get("value")) not in (int, float)
                or not isfinite(r["value"])
                or r["value"] < 0
                or goal == "resolution_rate"
                and r["value"] > 1
            ):
                raise ValueError("指标、统计范围或引用对象不匹配")
            items.append(r)
        if items[0]["unit"] != items[1]["unit"]:
            raise ValueError("单位不一致")
        return {
            "label": label,
            "metric": metric,
            "unit": items[0]["unit"],
            "before": items[0]["value"],
            "after": items[1]["value"],
            "evidence_ids": keys,
        }

    primary, quality, budget = pair(objective), pair("resolution_rate"), pair("budget")
    decision = "hold"
    if not primary or not quality:
        reason = "缺少同口径的主指标或解决率，请先补齐记录。"
    elif quality["after"] < quality["before"]:
        reason = "解决率下降，先核对未办结任务。"
    elif (primary["after"] - primary["before"]) * (
        1 if objective == "resolution_rate" else -1
    ) <= 0:
        reason = "主指标没有改善，保留参照方案。"
    elif not budget:
        reason = "主指标有改善，尚缺排班工资或 AI 单价，请补齐整班预算。"
    elif budget["after"] > budget["before"]:
        decision = "budget_review"
        reason = "主指标改善但整班预算增加，需先确认增量预算。"
    else:
        decision = "pilot_candidate"
        reason = "主指标改善、解决率未下降且整班预算未增加，可列为小范围试点候选。"
    return {
        "decision": decision,
        "reason": reason,
        "baseline": baseline,
        "candidate": candidate,
        "scope": scope,
        "primary": primary,
        "quality": quality,
        "budget": budget,
        "stop_rule": "试点以同口径实测为准。解决率低于参照或费用超过批准额度时暂停扩围。",
    }
