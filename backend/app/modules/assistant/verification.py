"""Verify the units and precision of claims against cited evidence in this scope."""

import re


def _supported_values(entry, unit):
    if not unit:
        # A bare value immediately followed by [En] must still occur in that entry.
        return [
            value
            for label in ("分钟", "小时", "次", "元", "单", "%")
            for value in _supported_values(entry, label)
        ]
    metrics = entry.get("metrics", {})
    if unit == "分钟":
        return [
            entry.get("wait_minutes"),
            entry.get("human_minutes"),
            metrics.get("response_time_minutes"),
            entry.get("released_minutes"),
        ]
    if unit == "小时":
        return [entry.get("released_hours")]
    if unit == "次":
        return [
            metrics.get("human_operations"),
            *(entry.get(k) for k in ("review", "manual", "handoff", "other")),
        ]
    if unit == "元":
        return [
            metrics.get("operating_cost"),
            entry.get("shift_budget"),
            entry.get("shift_payroll"),
            entry.get("human_cost"),
            entry.get("ai_charge"),
        ]
    if unit == "单":
        counts = entry.get("arrivals", {})
        return [
            *counts.values(),
            *entry.get("routed", {}).values(),
            sum(counts.values()) if counts else None,
        ]
    ratios = [
        metrics.get("resolution_rate"),
        metrics.get("relative_human_load"),
        *entry.get("target_share", {}).values(),
        *entry.get("actual_share", {}).values(),
    ]
    return [100 * r for r in ratios if r is not None]


def _scoped_values(entry, unit, phrase):
    # Explicit labels narrow the evidence. Never turn a different cost column into a match.
    labels = {
        "整班预算": "shift_budget",
        "整班工资": "shift_payroll",
        "人工费用": "human_cost",
        "人工成本": "human_cost",
        "AI费用": "ai_charge",
        "AI收费": "ai_charge",
        "运营成本": "operating_cost",
        "平均办结时长": "response_time_minutes",
        "响应时长": "response_time_minutes",
        "复核等待": "wait_minutes",
        "人工工时": "human_minutes",
    }
    if unit in {"元", "分钟"}:
        hits = [
            (phrase.rfind(term), key) for term, key in labels.items() if term in phrase
        ]
        if hits:
            key = max(hits)[1]
            value = entry.get(key, entry.get("metrics", {}).get(key))
            return [value] if value in _supported_values(entry, unit) else []
    return _supported_values(entry, unit)


def _verified(text, bank):
    if not set(re.findall(r"E[0-9]+", text)).issubset(bank):
        return False
    for sentence in re.split(r"[。！？\n]", text.replace("*", "")):
        refs = set(re.findall(r"E[0-9]+", sentence))
        for match in re.finditer(
            r"(?<![E0-9])(-?\d+(?:\.\d+)?)\s*(分钟|小时|次|元|单|%|(?=[【\[]\s*E\d+))",
            sentence,
        ):
            n, unit = match.groups()
            citation = re.match(r"\s*[【\[]\s*(E\d+)\s*[】\]]", sentence[match.end() :])
            selected = {citation[1]} if citation else refs
            phrase = re.split(r"[，,；;]", sentence[: match.start()])[-1].replace(
                " ", ""
            )
            named = {
                e["run_id"]
                for e in bank.values()
                if e.get("plan_title")
                and e["plan_title"].replace(" ", "") in phrase
                and e.get("run_id")
            }
            if named:
                selected = {key for key in selected if bank[key].get("run_id") in named}
            places = len(n.partition(".")[2])
            if not any(
                round(v, places) == float(n)
                for ref in selected
                for v in _scoped_values(bank[ref], unit, phrase)
                if v is not None
            ):
                return False
    return True


def verify_explanation(text, insights):
    if _verified(text, insights["evidence_bank"]):
        return text
    lines = ["部分数字或证据编号未通过核对，以下仅展示本轮可核验的观察。"]
    lines.extend(
        f["observation"] + " [" + "、".join(f["evidence_ids"]) + "]"
        for f in insights["key_findings"]
    )
    if len(lines) == 1:
        lines.extend(
            m["goal"]
            + " · "
            + m["plan_title"]
            + " "
            + m["reason"]
            + " ["
            + "、".join(m["evidence_ids"])
            + "]"
            for m in insights["decision_matrix"]
        )
    return "\n".join(lines)
