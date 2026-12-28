"""Pure decision helpers. Hosts must authenticate, lock and commit the result atomically."""

from copy import deepcopy
from dataclasses import dataclass, field
from json import dumps
from math import isfinite
from time import monotonic


class Paused(ValueError):
    pass


@dataclass
class Budget:
    """Sequential per-task ledger. A hard cap requires an enforceable bound from the adapter."""

    max_requests: int = 1
    seconds: float = 120
    max_tokens: int | None = None
    max_cost: float | None = None
    max_retries: int = 0
    started: float = field(default_factory=monotonic)
    calls: list = field(default_factory=list)
    paused: str | None = None

    def __post_init__(self):
        for n in (self.max_requests, self.max_retries, self.max_tokens):
            if n is not None and (type(n) is not int or n < 0):
                raise ValueError("无效的次数或 token 上限")
        for n in (self.seconds, self.max_cost):
            if n is not None and (not isfinite(n) or n < 0):
                raise ValueError("无效的时间或费用上限")

    def pause(self, reason):
        self.paused = reason
        raise Paused(reason)

    def start(self, role, model, request_id, *, token_bound=None, cost_bound=None):
        if self.paused:
            raise Paused(self.paused)
        if monotonic() - self.started >= self.seconds:
            self.pause("超过时间限制")
        if len(self.calls) >= self.max_requests:
            self.pause("超过调用次数")
        earlier = [c for c in self.calls if c["request_id"] == request_id]
        if earlier and (
            earlier[-1]["status"] != "failed" or len(earlier) > self.max_retries
        ):
            self.pause("重复请求或超过重试上限")
        for limit, field_name, bound in (
            (self.max_tokens, "tokens", token_bound),
            (self.max_cost, "cost", cost_bound),
        ):
            if limit is None:
                continue
            if (
                bound is None
                or not isfinite(bound)
                or bound < 0
                or any(r[field_name] is None for r in self.calls)
            ):
                self.pause("用量未知，无法保证预算")
            if sum(c[field_name] for c in self.calls) + bound > limit:
                self.pause("超过预算 " + field_name)
        self.calls.append(
            {
                "role": role,
                "model": model,
                "request_id": request_id,
                "tokens": None,
                "cost": None,
                "status": "running",
                "start": monotonic(),
            }
        )

    def finish(self, *, tokens=None, cost=None, failed=False):
        if not self.calls or self.calls[-1]["status"] != "running":
            raise ValueError("没有进行中的调用")
        if (tokens is not None and (type(tokens) is not int or tokens < 0)) or (
            cost is not None and (not isfinite(cost) or cost < 0)
        ):
            raise ValueError("无效的用量记录")
        current = self.calls[-1]
        current.update(
            status="failed" if failed else "done",
            tokens=tokens,
            cost=cost,
            elapsed_ms=round(1000 * (monotonic() - current.pop("start"))),
        )
        summary = self.summary()
        if summary["elapsed_ms"] > self.seconds * 1000 or any(
            limit is not None and (summary[k] is None or summary[k] > limit)
            for k, limit in (("tokens", self.max_tokens), ("cost", self.max_cost))
        ):
            self.paused = "已超限或无法核实用量"

    def summary(self):
        def total(field_name):
            items = [c[field_name] for c in self.calls]
            return None if None in items else sum(items)

        return {
            "requests": len(self.calls),
            "tokens": total("tokens"),
            "cost": total("cost"),
            "elapsed_ms": round(1000 * (monotonic() - self.started)),
            "paused": self.paused,
            "calls": [{k: v for k, v in c.items() if k != "start"} for c in self.calls],
        }


def difference(old, new, path=""):
    """Object keys are JSON Pointer escaped. Lists remain atomic to avoid offset drift."""
    if isinstance(old, dict) and isinstance(new, dict):
        result = []
        for key in sorted(old.keys() | new.keys()):
            name = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if key in new and key in old:
                result.extend(difference(old[key], new[key], name))
            else:
                result.append(
                    {
                        "path": name,
                        "op": "add" if key in new else "remove",
                        "old": old.get(key),
                        "new": new.get(key),
                    }
                )
        return result
    # JSON booleans inside arrays must not compare equal to 0 or 1.
    if dumps(old, sort_keys=True, allow_nan=False) == dumps(new, sort_keys=True, allow_nan=False):
        return []
    return [{"path": path, "op": "replace", "old": old, "new": new}]


def decide(*, proposal, revision, current, decision, receipt=None, edits=None):
    if receipt is not None:
        return {"write": False, "receipt": receipt}
    if decision == "reject":
        return {"write": False, "status": "rejected"}
    valid_revision = (
        (type(revision) is int and revision >= 0)
        or (isinstance(revision, str) and bool(revision.strip()))
    )
    if (
        decision != "accept"
        or not valid_revision
        or type(current) is not type(revision)
        or revision != current
    ):
        raise ValueError("请重新核对当前版本")
    result = deepcopy(proposal)
    if edits is not None:
        if (
            not isinstance(result, dict)
            or not isinstance(edits, dict)
            or edits.keys() - result.keys()
        ):
            raise ValueError("只能修改建议中已有字段")
        result.update(deepcopy(edits))
    return {"write": True, "value": result}


def assess_budget(limits, history, request):
    """Replay the host ledger before admitting another request. Do not call a model."""
    budget = Budget(**limits)
    if "started" in limits or "calls" in limits or "paused" in limits:
        raise ValueError("只接受预算上限")
    try:
        for row in history:
            budget.start(**row["request"])
            budget.finish(**row["usage"])
            elapsed = row.get("elapsed_ms", 0)
            if type(elapsed) is not int or elapsed < 0:
                raise ValueError("无效时长")
            budget.started -= elapsed / 1000
        budget.start(**request)
    except Paused:
        return dict(admit=False, **budget.summary())
    return dict(admit=True, **budget.summary())
