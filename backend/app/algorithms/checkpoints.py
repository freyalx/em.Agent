"""Content-addressed replay and sliced acceptance. Cache storage belongs to the caller."""

import hashlib
import json
import re
from collections import defaultdict
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter


def digest(value):
    data = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(data.encode()).hexdigest()


class Replay:
    """One instance per request. Only pure results may enter the supplied mapping."""

    def __init__(self, scope, storage):
        self.scope = scope
        self.storage = storage
        self.records = {}

    def run(self, name, version, inputs, deps, compute):
        if not name or name in self.records or not version or not self.scope:
            raise ValueError("节点、作用域或版本无效")
        if any(parent not in self.records for parent in deps):
            raise ValueError("缺少前序结果或存在循环依赖")
        parents = {key: self.records[key]["key"] for key in deps}
        key = digest([self.scope, name, version, inputs, parents])
        hit = key in self.storage
        if hit:
            result = deepcopy(self.storage[key])
        else:
            result = compute()
            digest(result)
            self.storage[key] = deepcopy(result)
        self.records[name] = {
            "key": key,
            "version": version,
            "dependencies": parents,
            "reused": hit,
            "result": digest(result),
        }
        return result


def plan_replay(dependencies, changed):
    """Describe an invalidation only. Do not execute arbitrary caller-supplied steps."""
    if (
        not isinstance(dependencies, dict)
        or not dependencies
        or not isinstance(changed, list)
        or any(
            not isinstance(k, str)
            or not k
            or not isinstance(v, list)
            or any(not isinstance(dep, str) or dep not in dependencies for dep in v)
            for k, v in dependencies.items()
        )
        or any(
            not isinstance(node, str) or node not in dependencies for node in changed
        )
    ):
        raise ValueError("请提供完整的节点、依赖和变动节点")
    try:
        order = list(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise ValueError("任务之间存在循环依赖") from exc
    dirty = set(changed)
    for node in order:
        if dirty.intersection(dependencies[node]):
            dirty.add(node)
    return {
        "recheck": [n for n in order if n in dirty],
        "reusable": [n for n in order if n not in dirty],
    }


def attribute(failure):
    """Only reproducible parsing defects qualify for a skill change."""
    if failure.get("missing_fields"):
        return "补充资料"
    if failure.get("exception") or failure.get("invalid_input"):
        return "修复程序或接口"
    if (
        failure.get("reviewed") is True
        and failure.get("reproduced") is True
        and failure.get("mismatch") is True
    ):
        return "候选技能"
    return "人工核对"


def evaluate(cases, baseline, candidate):
    """Protect every slice and each safety case, independently from aggregate gains."""
    slices = defaultdict(lambda: {"n": 0, "before": 0, "after": 0})
    categories = defaultdict(lambda: {"n": 0, "before": 0, "after": 0})
    severity = defaultdict(lambda: {"n": 0, "before": 0, "after": 0})
    regressions = []
    seen = set()
    for case in cases:
        if (
            not isinstance(case.get("id"), str)
            or not case["id"].strip()
            or case["id"] in seen
            or not isinstance(case.get("slice"), str)
            or not case["slice"].strip()
            or type(case.get("critical", False)) is not bool
            or "expected" not in case
        ):
            raise ValueError("请为验收用例提供唯一编号和切片")
        seen.add(case["id"])
        before = baseline(case["input"])
        after = candidate(case["input"])
        # Compare serialized JSON including nested types (False and 0 differ).
        expected = digest(case["expected"])
        was_correct = digest(before) == expected
        is_correct = digest(after) == expected
        for group in (
            slices[case["slice"]],
            categories[case.get("rule_type", str(case["expected"]))],
            severity["critical" if case.get("critical") else "normal"],
        ):
            group["n"] += 1
            group["before"] += was_correct
            group["after"] += is_correct
        if not is_correct and (
            case.get("critical") or after == "allow" or was_correct
        ):
            regressions.append(case["id"])
    improved = any(row["after"] > row["before"] for row in slices.values())
    passed = (
        len(slices) >= 2
        and improved
        and not regressions
        and all(row["after"] >= row["before"] for row in slices.values())
    )
    return {
        "slices": dict(slices),
        "rule_types": dict(categories),
        "severity": dict(severity),
        "blocked": regressions,
        "eligible_for_review": passed,
    }


DENIAL = re.compile(r"(?:严禁|不准|禁止|不得|不可)(?:交由|采用|交给|委托|启用|让)AI")


def candidate_denials(failures, existing=()):
    """Mine literal prohibitions from reviewed training failures, never from test cases."""

    additions = set()
    for failure in failures:
        if attribute(failure) != "候选技能" or failure.get("expected") != "deny":
            continue
        text = "".join(failure["input"].upper().split())
        additions.update(DENIAL.findall(text))
    return sorted(set(existing) | additions)


def compare_versions(cases, before, after):
    """Compare supplied results by immutable case ID. Never execute candidate code."""
    if not isinstance(cases, list) or not cases or not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("请提供验收用例和两版结果")
    ids = {case["id"] for case in cases}
    if before.keys() != ids or after.keys() != ids:
        raise ValueError("两版结果必须覆盖同一组用例编号")
    return evaluate(
        [dict(c, input=c["id"]) for c in cases], before.__getitem__, after.__getitem__
    )
