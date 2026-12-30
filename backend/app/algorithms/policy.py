"""Literal, conservative extraction for a stated staffing policy, independent of model output."""

import re

STAFF = re.compile(r"^([\w·]{1,25}?)(?:共)?(\d+)人[，,]\s*负责([^。；，,]+)[。；，,]")
ALLOW = re.compile(r"允许(?:使用)?AI(?:预审|初审|处理|参与)")
DENY = re.compile(r"禁止(?:使用)?AI|不得(?:使用)?AI|仅限人工|不允许(?:使用)?AI")
REVIEW = re.compile(r"由([\w·]{1,25}?)(?:逐单|逐项|逐条)?复核")


CONDITIONAL = re.compile(
    r"除[^。；]*外|(?:若|如果|只有|仅在|仅当|除非|视情况)|当[^。；]*时|前提下"
)


def classify(text, extra_denials=()):
    text = re.sub(r"\s+", "", text).upper()
    denied = bool(DENY.search(text)) or any(k in text for k in extra_denials)
    permitted = bool(ALLOW.search(DENY.sub("", text)))
    if CONDITIONAL.search(text) or any(
        term in text
        for term in (
            "不禁止",
            "并非",
            "未允许",
            "暂缓",
            "不再允许",
        )
    ):
        return "unknown"
    if denied and permitted:
        return "conflict"
    return "deny" if denied else "allow" if permitted else "unknown"


def extract_policy(sources, extra_denials=()):
    roles, rules, evidence, questions = {}, [], [], []
    supplements = []
    for s in sorted(sources, key=lambda x: (x["document_id"], x["locator"])):
        text = s["quote"].strip()
        match = STAFF.match(text)
        if not match:
            compact = "".join(text.upper().split())
            if DENY.search(compact) or ALLOW.search(compact) or REVIEW.search(compact) or any(
                term in compact for term in extra_denials
            ):
                supplements.append(s)
            continue
        name, number, task = match.groups()
        task = task.strip()
        if not task:
            raise ValueError("请补充任务名称")
        if not int(number):
            questions.append(f"请核对{name}的可用人数，当前为 0")
        if name in roles and roles[name] != int(number):
            questions.append(f"请核对{name}的人数")
        roles[name] = int(number)
        policy = classify(text, extra_denials)
        if policy in {"unknown", "conflict"}:
            questions.append(f"请确认{task}的 AI 权限，原文未明确或存在冲突")
        review = REVIEW.search(text.replace(" ", ""))
        if policy == "allow" and "复核" in text and not review:
            questions.append(f"请明确{task}的复核岗位")
        key = f"rule{len(rules) + 1}"
        rules.append(
            {
                "id": key,
                "task_type": task.strip(),
                "description": text,
                "role_id": name,
                "ai_allowed": policy == "allow" and int(number) > 0,
                "human_only": policy == "deny",
                "ai_reviewer_id": review[1] if review and policy == "allow" else None,
            }
        )
        evidence.append(
            {k: s[k] for k in ("document_id", "locator", "quote")} | {"rule_id": key}
        )
    if not rules:
        raise ValueError("请按“岗位共几人，负责任务。”写明分工，并在同一行注明 AI 权限")
    steps = list(dict.fromkeys(r["task_type"] for r in rules))
    for source in supplements:
        matches = [r for r in rules if r["task_type"] in source["quote"]]
        location = f"{source['document_id']} {source['locator']}"
        questions.append(f"请核对补充条款 {location} 的适用范围和权限")
        for rule in matches:
            evidence.append(
                {k: source[k] for k in ("document_id", "locator", "quote")}
                | {"rule_id": rule["id"]}
            )
        # If no task is named, the exception may apply to any of them.
        for rule in matches or rules:
            rule["ai_allowed"] = False
            rule["ai_reviewer_id"] = None
    for task in steps:
        group = [r for r in rules if r["task_type"] == task]
        if len(group) > 1:
            questions.append(f"{task} 有多条岗位或权限声明，请核对是否冲突并合并")
            for rule in group:
                rule["ai_allowed"] = False
                rule["ai_reviewer_id"] = None
    return {
        "roles": [{"id": k, "name": k} for k in roles],
        "capacities": roles,
        "rules": rules,
        "workflow": {"steps": steps},
        "evidence": evidence,
        "unresolved": questions,
        "summary": "按制度中的责任岗位和任务分流。请核对每项权限、异常接手和复核要求。",
    }


def _reviewers(quote, task, tasks):
    # One paragraph may assign different tasks to different people. Only
    # separate explicit assignments. Keep shared or ambiguous requirements.
    text = "".join(quote.split())
    explicit = f"{task}由" in text
    for clause in re.split(r"[，,。；;]", text):
        for review in REVIEW.finditer(clause):
            subject = clause[: review.start()]
            # Overlapping task names do not establish separate assignments.
            if explicit and subject in tasks and task not in subject:
                continue
            yield review[1]


def check_policy(model, extra_denials=()):
    errors, owners, permissions = [], {}, {}
    tasks = {r["task_type"] for r in model["rules"] if r["task_type"]}
    for r in model["rules"]:
        task = r["task_type"]
        pair = (r["role_id"], r.get("ai_reviewer_id"))
        if owners.setdefault(task, pair) != pair:
            errors.append(f"{task} 主责或复核岗位不一致，请合并或区分任务")
        policy = (r["ai_allowed"], r.get("human_only", False))
        if (policy[0] and policy[1]) or permissions.setdefault(task, policy) != policy:
            errors.append(f"{task} 的人工与 AI 权限冲突")
        for e in model["evidence"]:
            if e["rule_id"] != r["id"]:
                continue
            permission = classify(e["quote"], extra_denials)
            if (
                r["ai_allowed"]
                and CONDITIONAL.search(e["quote"])
                and not r.get("manual_basis", "").strip()
            ):
                errors.append(
                    f"{task} 在 {e['locator']} 有适用条件，请区分例外并写明人工确认依据"
                )
            if (
                permission == "conflict"
                or (r["ai_allowed"] and permission == "deny")
                or (r.get("human_only") and permission == "allow")
            ):
                errors.append(f"{task} 与 {e['locator']} 的 AI 权限冲突")
            if r["ai_allowed"]:
                reviewers = {
                    role["name"]
                    for role in model["roles"]
                    if role["id"] == r.get("ai_reviewer_id")
                }
                required = _reviewers(e["quote"], task, tasks)
                if any(name not in reviewers for name in required):
                    errors.append(f"{task} 的复核岗位与原文不一致")
    edges = model["workflow"].get("edges", [])
    if edges:
        sources = {e["source"] for e in edges}
        reachable = set(model["workflow"]["steps"]) - sources
        while (
            added := {e["source"] for e in edges if e["target"] in reachable}
            - reachable
        ):
            reachable.update(added)
        if sources - reachable:
            errors.append(
                "流程无法到达结束环节 " + "、".join(sorted(sources - reachable))
            )
    return errors
