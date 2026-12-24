"""Load reviewed vocabulary by skill. No executable or per-customer data."""

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

from app.algorithms.allocation import GOAL_LABEL, MINUTE_LABEL
from app.algorithms.checkpoints import DENIAL, digest
from app.algorithms.policy import classify

VOCABULARIES = {
    "policy-reader": ("POLICY", DENIAL),
    "workload-quality": ("WORKLOAD", MINUTE_LABEL),
    "paired-trial": ("TRIAL", GOAL_LABEL),
}


@lru_cache(maxsize=3)
def _profile(skill, path, approved):
    if not path and not approved:
        return ()
    if not path or not approved:
        raise ValueError("启用技能词表需同时提供复核文件及批准的 SHA256")
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != approved:
        raise ValueError("技能复核文件与批准的版本不符")
    review = json.loads(data)
    gate = review["gate"]
    candidate = review["candidate"]
    terms = candidate["terms"]
    if (
        review.get("skill") != skill
        or gate["eligible_for_review"] is not True
        or gate["blocked"]
        or review["restored"] is not True
        or not terms
        or digest(terms) != candidate["version"]
        or not isinstance(terms, list)
        or not all(
            isinstance(t, str) and VOCABULARIES[skill][1].fullmatch(t) for t in terms
        )
    ):
        raise ValueError("只可使用同一技能验收通过、可回滚的受限表达")
    return tuple(terms)


def confirmed_denials(model):
    """Only literal prohibitions can leave a reviewed model, never its business text."""
    if model.status != "confirmed" or model.issues:
        return []
    human = {r.id for r in model.content.rules if r.human_only and not r.ai_allowed}
    terms = set()
    for evidence in model.content.evidence:
        if evidence.rule_id not in human:
            continue
        quote = "".join(evidence.quote.upper().split())
        if classify(quote, policy_terms()) != "unknown":
            continue
        for phrase in DENIAL.findall(quote):
            if classify(quote, (*policy_terms(), phrase)) == "deny":
                terms.add(phrase)
    return sorted(terms)


def skill_terms(skill):
    key = VOCABULARIES[skill][0]
    return _profile(
        skill, os.getenv(f"EM_{key}_PROFILE"), os.getenv(f"EM_APPROVED_{key}_SHA256")
    )


def policy_terms():
    return skill_terms("policy-reader")
