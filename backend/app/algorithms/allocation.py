"""Capacity screening. Each AI exception returns to its owner before mandatory review."""

import math
import re
from itertools import product

COLUMNS = [
    "任务类型",
    "单量",
    "人工分钟",
    "AI分钟",
    "转人工百分比",
    "复核分钟",
    "到达小时",
    "人工时薪",
    "AI单价",
]


# Only unambiguous, unit-preserving expressions can be proposed for reuse.
# A match is not active until its exact text is reviewed and pinned.
MINUTE_LABEL = re.compile(
    r"(人工|AI|复核)(?:处理|办理|操作|审核)?(?:用时|耗时|时长)(?:分钟|（分钟）|\(分钟\))"
)
GOAL_LABEL = re.compile(
    r"(?:平均)?(?:等候|排队|候办)(?:时间|时长)|(?:全班|整班)(?:支出|总开支)"
)


def column_name(value, approved=()):
    if value in approved and (match := MINUTE_LABEL.fullmatch(value)):
        return match[1] + "分钟"
    return value


def normalize_columns(header, approved=()):
    names = [column_name(h, approved) for h in header.split()]
    if not {"任务类型", "单量"}.issubset(names):
        return None
    if set(names) != set(COLUMNS) or len(names) != len(COLUMNS):
        raise ValueError("业务量表请逐列注明 " + "、".join(COLUMNS))
    return names


def priorities_for(goals, approved=()):
    priorities = []
    for goal in goals:
        if re.search(r"不(?:看|比较|考虑|关注|以|用)|忽略|无需|不再|排除", goal):
            continue
        for phrase in approved:
            if phrase in goal and GOAL_LABEL.fullmatch(phrase):
                goal = goal.replace(
                    phrase, "预算" if phrase.endswith(("支出", "总开支")) else "等待"
                )
        for word, key in [
            ("等待", "wait"),
            ("复核", "review"),
            ("办结时", "response_time_minutes"),
            ("响应", "response_time_minutes"),
            ("预算", "budget"),
            ("成本", "operating_cost"),
            ("工时", "work"),
        ]:
            if word in goal and key not in priorities:
                priorities.append(key)
    return priorities[:3]


def read_table(documents, rules, goals=(), *, columns=(), objectives=()):
    """Read explicit units only. Absence of a candidate sheet allows a manual scenario."""
    required = {r["task_type"] for r in rules}
    rows, units, origins = {}, set(), []
    seen = {}
    for doc in documents:
        parts = doc["fragments"]
        if not parts:
            continue
        header = normalize_columns(parts[0]["text"], columns)
        if not header:
            continue
        if len(parts) < 2:
            raise ValueError("请在业务量表补充任务记录")
        for part in parts[1:]:
            source = f"{doc['name']} v{doc['version']} {part['locator']}"
            cells = part["text"].split()
            if len(cells) != len(header):
                raise ValueError(f"{source} 有缺项或多列，请核对")
            row = dict(zip(header, cells, strict=True))
            name = row.pop("任务类型")
            if name not in required:
                raise ValueError(f"{source} 的任务 {name} 与确认模型不一致")
            if name in seen:
                prior, first, previous_doc = seen[name]
                conflicts = [field for field in row if row[field] != prior[field]]
                if conflicts:
                    raise ValueError(
                        f"{source} 与 {first} 的 {name} 在 {'、'.join(conflicts)} 上冲突，请确认来源"
                    )
                if previous_doc is doc:
                    raise ValueError(f"{source} 的任务 {name} 重复，请核对原表")
                origins.append(source + "（同值引用，不重复累计）")
                continue
            seen[name] = (row, source, doc)
            try:
                n = int(row["单量"])
                h, a, p, review, hours, wage, price = [
                    float(row[k]) for k in COLUMNS[2:]
                ]
                if not (
                    n >= 0
                    and h > 0
                    and 0 <= p <= 100
                    and hours > 0
                    and (hours * 60).is_integer()
                    and all(
                        math.isfinite(v) and v >= 0 for v in (h, a, review, wage, price)
                    )
                ):
                    raise ValueError
            except (ValueError, OverflowError) as exc:
                raise ValueError(
                    f"{source} 请核对单量、分钟、时长、比例和单价"
                ) from exc
            eligible = all(
                r["ai_allowed"] and not r.get("human_only")
                for r in rules
                if r["task_type"] == name
            )
            if eligible and not a:
                raise ValueError(f"{source} 请提供 {name} 的 AI 耗时")
            if not eligible and (a or p):
                raise ValueError(f"{source} 的 AI 参数与 {name} 的人工限定冲突")
            units.add((int(hours * 60), wage, price))
            rows[name] = {
                "task_type": name,
                "count": n,
                "human_minutes": h,
                "ai_minutes": a or None,
                "handoff_percent": p if eligible else None,
                "review_minutes": review or None,
            }
            origins.append(source)
    if not rows:
        return None
    if required - rows.keys():
        raise ValueError("请补充业务量 " + "、".join(sorted(required - rows.keys())))
    if len(units) != 1:
        raise ValueError("请统一各行的到达时长、人工时薪与 AI 单价")
    minutes, wage, price = units.pop()
    priorities = priorities_for(goals, objectives)
    return {
        "duration_minutes": minutes,
        "tasks": list(rows.values()),
        "hourly_rate": wage,
        "ai_price": price,
        "priorities": priorities or ["work"],
        "basis": "、".join(origins),
    }


def staffed_minutes(calendar, capacity, horizon):
    """Paid person-minutes inside the comparison horizon, before opening work."""
    if not calendar:
        return capacity * horizon
    windows = calendar["windows"]
    staff = calendar.get("staffing")
    if staff is not None and (
        len(staff) != len(windows)
        or any(type(n) is not int or not 1 <= n <= capacity for n in staff)
    ):
        raise ValueError("请逐段提供不超过岗位人数的正整数")
    total = last = 0
    for i, (start, end) in enumerate(windows):
        if start < last or end <= start:
            raise ValueError("排班时段须有序且不能重叠")
        total += max(0, min(end, horizon) - start) * (staff[i] if staff else capacity)
        last = end
    return total


def screen(model, scenario):
    """Compare task-specific allocations under shared staff and AI capacity limits."""
    if model.get("unresolved"):
        raise ValueError("请先核对待确认的岗位和权限")
    rows = {t["task_type"]: t for t in scenario["tasks"]}
    rules = {r["task_type"]: r for r in model["rules"]}
    if (
        not rows
        or rows.keys() != rules.keys()
        or len(rows) != len(scenario["tasks"])
        or len(rules) != len(model["rules"])
    ):
        raise ValueError("业务量和模型任务须逐一对应")
    capacity = {
        k: n * scenario["duration_minutes"] for k, n in model["capacities"].items()
    }
    for role, calendar in (scenario.get("role_calendars") or {}).items():
        if role not in capacity:
            raise ValueError(f"排班找不到岗位 {role}")
        capacity[role] = staffed_minutes(
            calendar, model["capacities"][role], scenario["duration_minutes"]
        )
    scheduled = sum(capacity.values())
    for role, calendar in (scenario.get("role_calendars") or {}).items():
        capacity[role] -= calendar.get("opening_load_minutes", 0)
    base = dict.fromkeys(capacity, 0.0)
    factors = {}
    for name, rule in rules.items():
        t = rows[name]
        role = rule["role_id"]
        n = t["count"]
        work = n * t["human_minutes"]
        base[role] += work
        retries = t.get("retry_error_rates", [])
        if (
            not isinstance(retries, list)
            or len(retries) > 2
            or any(type(p) not in (float, int) or not 0 <= p <= 1 for p in retries)
        ):
            raise ValueError("最多两次返工，请提供每次失败率，范围为 0 到 1")
        if rule.get("human_only") or not rule["ai_allowed"]:
            if retries:
                raise ValueError(f"{name} 限人工办理，不能设置 AI 返工")
            continue
        if not n:
            continue
        if not t["ai_minutes"] or t["handoff_percent"] is None:
            raise ValueError(f"请补充 {name} 的 AI 耗时和转人工比例")
        rate = t["handoff_percent"] / 100
        attempts = 1.0
        for failure in retries:
            attempts += rate
            rate *= failure
        delta = {role: -work * (1 - rate)}
        if reviewer := rule.get("ai_reviewer_id"):
            if not t["review_minutes"]:
                raise ValueError(f"请补充 {name} 的复核耗时")
            delta[reviewer] = delta.get(reviewer, 0) + n * t["review_minutes"]
        if scenario.get("ai_parallelism"):
            delta[None] = n * attempts * t["ai_minutes"]
        factors[name] = (n, n * rate, delta, n * attempts)
    if not factors:
        raise ValueError("本批业务没有可分配给 AI 的任务，请对比人工岗位配置")
    if scenario.get("ai_parallelism"):
        capacity[None] = scenario["duration_minutes"] * scenario["ai_parallelism"]
        base[None] = 0
    priority = scenario["priorities"][0]
    wage, price = scenario["hourly_rate"], scenario["ai_price"]
    if priority in ("budget", "operating_cost") and None in (wage, price):
        raise ValueError("按费用筛选需要人工时薪和 AI 单价")
    count = sum(row[0] for row in factors.values())
    size = len(factors)
    low, high = 100, 0
    best = other = None

    def compute(vector):
        loads = base.copy()
        volume = handoffs = calls = 0
        for pct, (n, risk, delta, attempts) in zip(
            vector, factors.values(), strict=True
        ):
            calls += attempts * pct / 100
            ratio = pct / 100
            volume += n * ratio
            handoffs += risk * ratio
            for role, minutes in delta.items():
                loads[role] += ratio * minutes
        if any(loads[k] > capacity[k] + 1e-8 for k in loads):
            return None
        peak = max((loads[k] / capacity[k] for k in loads if capacity[k]), default=0)
        work = sum(v for k, v in loads.items() if k is not None)
        targets = {"work": work}
        if None not in (wage, price):
            targets.update(
                operating_cost=work * wage / 60 + calls * price,
                budget=scheduled * wage / 60 + calls * price,
            )
        return {
            "percent": round(volume * 100 / count, 3),
            "task_percent": dict(zip(factors, vector, strict=True)),
            "human_minutes": round(work, 4),
            "peak": round(peak, 6),
            "handoffs": round(handoffs, 4),
            "ai_calls": round(calls, 4),
            "score": targets.get(priority, peak),
            "objective": priority if priority in targets else "peak_load",
            "minutes": {k: round(v, 4) for k, v in loads.items() if k is not None},
        }

    def rank(item):
        return (item["score"], item["peak"], item["handoffs"], item["percent"])

    def consider(vector):
        nonlocal low, high, best, other
        o = compute(vector)
        if o is None:
            return
        low, high = min(low, o["percent"]), max(high, o["percent"])
        if not any(vector):
            return
        if best and o["task_percent"] == best["task_percent"]:
            return
        if not best or rank(o) < rank(best):
            o, best = best, o
        if o is None:
            return

        def contrast(row):
            return (
                abs(row["handoffs"] - best["handoffs"]),
                abs(row["percent"] - best["percent"]),
            )

        if other is None or contrast(o) > contrast(other):
            other = o

    step = {1: 1, 2: 1, 3: 5, 4: 10, 5: 20, 6: 25}.get(size)
    if step:
        for vector in product(range(0, 101, step), repeat=size):
            consider(vector)
    else:
        # Bound the search for large catalogs. A missed solution is not proof of infeasibility.
        for pct in range(101):
            consider([pct] * size)
        for i in range(min(size, 100)):
            vector = list(best["task_percent"].values()) if best else [0] * size
            for pct in range(0, 101, 5):
                vector[i] = pct
                consider(vector)
    if other is None:
        raise ValueError(
            "容量不足或搜索范围内未找到两种可行分工，请核对可用容量或使用手动方案"
        )
    return {
        "range": [low, high],
        "selected": [best, other],
        "search": f"各任务按 {step} 个百分点枚举"
        if step
        else "统一比例初筛后逐项调整，最多调整前 100 类任务",
        "human_baseline_minutes": sum(base.values()),
        "basis": scenario["basis"],
    }
