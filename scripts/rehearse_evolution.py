"""Rehearse one selected skill in an isolated directory. Never install a candidate."""

import argparse
import asyncio
import json
import shutil
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from app.algorithms.allocation import normalize_columns, priorities_for
from app.algorithms.checkpoints import (
    attribute,
    digest,
    evaluate,
)
from app.algorithms.policy import classify
from app.modules.modeling.profile import VOCABULARIES, skill_terms


class VocabularySkill:
    def __init__(self, skill):
        self.operator_id = skill
        self.terms = []

    def get_state(self):
        return {"terms": list(self.terms), "version": digest(self.terms)}

    def load_state(self, state):
        if digest(state["terms"]) != state["version"]:
            raise ValueError("技能词表与版本不符")
        self.terms = list(state["terms"])

    def get_operators(self):
        return {self.operator_id: self}

    def predict(self, text):
        if self.operator_id == "policy-reader":
            return classify(text, self.terms)
        if self.operator_id == "workload-quality":
            try:
                return "valid" if normalize_columns(text, self.terms) else "reject"
            except ValueError:
                return "reject"
        priorities = priorities_for([text], self.terms)
        return priorities[0] if priorities else "unknown"

    def propose(self, failures):
        pattern = VOCABULARIES[self.operator_id][1]
        terms = set(self.terms)
        for row in failures:
            text = row["input"]
            if self.operator_id == "policy-reader":
                text = "".join(text.upper().split())
            terms.update(m.group() for m in pattern.finditer(text))
        self.terms = sorted(terms)


async def store_feedback(target, skill, added, version):
    """Convert only reproduced, reviewed literal prohibitions into a pending experience."""
    from openjiuwen.agent_evolving.checkpointing.evolution_store import EvolutionStore
    from openjiuwen.agent_evolving.checkpointing.types import EvolutionRecord
    from openjiuwen.agent_evolving.optimizer.skill_call.experience_draft_parser import (
        parse_experience_draft,
    )
    from openjiuwen.agent_evolving.signal.base import EvolutionTarget
    from openjiuwen.agent_evolving.signal.review_feedback import (
        ReviewFeedbackAction,
        ReviewFeedbackAttribution,
        ReviewFeedbackClassification,
        attribution_to_evolution_signal,
    )

    instruction = {
        "policy-reader": "识别以下人工专办表达。存在例外或冲突时须人工核对。",
        "workload-quality": "按明确的分钟表头核对耗时。单位和列名重复时退回。",
        "paired-trial": "识别用户的等待或整班预算目标。不能据此修改原始数据或费用上限。",
    }[skill]
    root = target / "skills"
    directory = root / skill
    directory.mkdir(parents=True)
    shutil.copy(Path("ecosystem_assets") / skill / "SKILL.md", directory)
    store = EvolutionStore(str(root.resolve()))
    original = await store.read_pristine_skill_content(skill)
    feedback = ReviewFeedbackAttribution(
        action=ReviewFeedbackAction.EVOLVE_EXISTING_SKILL,
        classification=ReviewFeedbackClassification.SKILL_ISSUE,
        is_skill_actionable=True,
        skill_name=skill,
        target=EvolutionTarget.BODY,
        reason="已确认的表达未被识别，原版本可重现。",
        reusable_guidance=instruction + "、".join(added),
        confidence=1.0,
        feedback_excerpt="已复核表达未识别",
    )
    signal = attribution_to_evolution_signal(feedback, task_id=skill, review_round=1)
    if not signal:
        raise RuntimeError("未通过反馈归因")
    draft = parse_experience_draft(
        {
            "section": "Troubleshooting",
            "action": "append",
            "content": feedback.reusable_guidance,
        }
    )
    record = EvolutionRecord.make(
        source=signal.signal_type,
        context=signal.excerpt,
        change=draft.patch,
        skill_version=version,
    )
    await store.append_record(skill, record)
    pending = await store.get_pending_records(skill)
    if (
        len(pending) != 1
        or pending[0].applied
        or pending[0].change.content != draft.patch.content
        or not original
        or await store.read_pristine_skill_content(skill) != original
    ):
        raise RuntimeError("候选经验读回失败或原技能已变化")
    return pending[0].change.content


def rehearse(target, training, validation, skill="policy-reader"):
    from openjiuwen.agent_evolving.checkpointing import (
        DefaultCheckpointManager,
        FileCheckpointStore,
    )

    started = monotonic()
    if len(training) + len(validation) > 2000:
        raise ValueError("每批最多 2000 条样例，请拆分后复核")

    def normalize(row):
        return "".join(row["input"].upper().split())

    if not validation or len({normalize(r) for r in validation}) != len(validation):
        raise ValueError("验收样例为空或存在重复")
    if {normalize(r) for r in training} & {normalize(r) for r in validation}:
        raise ValueError("训练与验收用例不得重叠")
    target.mkdir(parents=True, exist_ok=False)
    current, candidate = VocabularySkill(skill), VocabularySkill(skill)
    current.terms = list(skill_terms(skill))
    failures = []
    for row in training:
        mismatch = current.predict(row["input"]) != row["expected"]
        failures.append(dict(row, reproduced=mismatch, mismatch=mismatch))
    defects = [r for r in failures if attribute(r) == "候选技能"]
    candidate.terms = current.terms.copy()
    candidate.propose(defects)
    added = sorted(set(candidate.terms) - set(current.terms))
    gate = evaluate(validation, current.predict, candidate.predict)
    gate["reproduced"] = len(defects)
    gate["unresolved"] = sum(
        candidate.predict(r["input"]) != r["expected"] for r in defects
    )
    gate["uncovered"] = []
    for term in added:
        without = VocabularySkill(skill)
        without.terms = [t for t in candidate.terms if t != term]
        if not any(
            candidate.predict(r["input"])
            == r["expected"]
            != without.predict(r["input"])
            for r in validation
        ):
            gate["uncovered"].append(term)
    gate["eligible_for_review"] &= (
        bool(added) and not gate["unresolved"] and not gate["uncovered"]
    )
    manager = DefaultCheckpointManager(run_id="local-" + skill)
    store = FileCheckpointStore(base_dir=str(target))

    def save(agent, index):
        hits = sum(agent.predict(c["input"]) == c["expected"] for c in validation)
        score = hits / len(validation)
        progress = SimpleNamespace(
            epoch=index,
            current_epoch=index,
            best_score=score,
            current_epoch_score=score,
        )
        return store.save_checkpoint(
            manager.build_checkpoint(agent=agent, progress=progress),
            filename=f"{skill}-v{index}.json",
        )

    first = save(current, 1)
    second = save(candidate, 2)
    # Simulate activation on a disposable copy, then restore the untouched baseline.
    sandbox = VocabularySkill(skill)
    manager.restore(agent=sandbox, checkpoint=store.load_checkpoint(second))
    if candidate.get_state() != sandbox.get_state():
        raise RuntimeError("无法恢复候选版本")
    manager.restore(agent=sandbox, checkpoint=store.load_checkpoint(first))
    if current.get_state() != sandbox.get_state():
        raise RuntimeError("无法恢复旧版")
    draft = None
    if gate["eligible_for_review"]:
        draft = asyncio.run(
            store_feedback(target, skill, added, current.get_state()["version"])
        )
    elapsed = monotonic() - started
    if elapsed > 60:
        gate["eligible_for_review"] = False
        gate["blocked"].append("超过 60 秒预算")
    result = {
        "skill": skill,
        "gate": gate,
        "previous": current.get_state(),
        "candidate": candidate.get_state(),
        "draft": draft,
        "restored": True,
        "activated": False,
        "model_calls": 0,
        "budget": {
            "seconds": 60,
            "elapsed_ms": round(elapsed * 1000),
            "tokens": 0,
            "model_cost": 0,
        },
    }
    (target / "review.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--skill", choices=tuple(VOCABULARIES), default="policy-reader")
    parser.add_argument("--cases", type=Path)
    parser.add_argument(
        "--feedback",
        type=Path,
        help="已人工复核的 policy_feedback 数组，替代演示训练输入",
    )
    args = parser.parse_args()
    cases = args.cases or Path("ecosystem_assets") / args.skill / "evaluation.json"
    data = json.loads(cases.read_text(encoding="utf8"))
    if args.feedback:
        terms = json.loads(args.feedback.read_text(encoding="utf8"))
        if (
            args.skill != "policy-reader"
            or not isinstance(terms, list)
            or not terms
            or not all(
                isinstance(t, str) and VOCABULARIES[args.skill][1].fullmatch(t)
                for t in terms
            )
        ):
            raise ValueError("只能读取已复核的禁用短语数组")
        data["training"] = [
            {"input": term, "reviewed": True, "expected": "deny"}
            for term in sorted(set(terms))
        ]
    print(
        json.dumps(
            rehearse(args.output, skill=args.skill, **data),
            ensure_ascii=False,
        )
    )
