"""Export portable, self-contained copies from the exact modules used in em.Agent."""

import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "ecosystem_assets"
MODULES = ROOT / "backend/app/algorithms"
CATALOG = {
    "plan-guard": (
        "人机分工校验",
        "Plan guard",
        "根据岗位配置和制度核对人工专办、复核与可用容量，逐项指出分流越权和岗位配置中的问题。",
        "Validate assignments and mandatory reviews",
        [("guard", "check_plan", "校验分工", "Check staffing", "model plan")],
    ),
    "capacity-screen": (
        "业务建模与分流初筛",
        "Workload screening",
        "提取制度中明确的责任岗位、权限及复核要求，结合业务量和处理时间计算可行的分流范围。",
        "Extract explicit rules and screen candidate workloads",
        [
            (
                "decision",
                "design_trial",
                "核对对照条件与次数预算",
                "Design a paired trial",
                "arms baseline objective max_runs",
            ),
            ("policy", "extract_policy", "提取岗位制度", "Read policies", "sources"),
            (
                "allocation",
                "read_table",
                "核对业务量表",
                "Read workloads",
                "documents rules",
            ),
            (
                "allocation",
                "screen",
                "计算岗位可行区间",
                "Screen capacity",
                "model scenario",
            ),
        ],
    ),
    "decision-evidence": (
        "执行与证据核查",
        "Decision evidence",
        "核对逐单记录中的处理顺序、复核岗位和费用，检查报告数字的对象、指标、口径与比较方向。",
        "Audit task events and verify structured claims",
        [
            (
                "decision",
                "pilot_brief",
                "核对试点条件和代价",
                "Verify trial tradeoffs",
                "evidence baseline candidate objective scope",
            ),
            (
                "assurance",
                "audit_run",
                "核对逐单记录",
                "Audit events",
                "events model config snapshot",
            ),
            (
                "assurance",
                "verify_claim",
                "核对结论与引用",
                "Verify a claim",
                "claim bank",
            ),
        ],
    ),
    "skill-regression": (
        "技能切片验收",
        "Skill regression",
        "区分信息缺失、程序错误和技能缺陷，按任务场景比较版本变化，识别关键权限错误与能力退步。",
        "Triage failures and detect regressions by slice",
        [
            ("checkpoints", "attribute", "定位错误来源", "Triage failure", "failure"),
            (
                "checkpoints",
                "plan_replay",
                "计算局部重放范围",
                "Plan partial replay",
                "dependencies changed",
            ),
            (
                "checkpoints",
                "compare_versions",
                "按场景验收技能",
                "Check skill revisions",
                "cases before after",
            ),
        ],
    ),
    "agent-guardrails": (
        "预算与建议确认",
        "Agent controls",
        "在模型调用前核对预算与重复请求，展示建议涉及的字段变化，识别旧版建议和已处理的请求。",
        "Check budgets, changes and approval preconditions",
        [
            (
                "controls",
                "assess_budget",
                "核对剩余预算",
                "Check budget",
                "limits history request",
            ),
            ("controls", "difference", "列出字段变化", "Show changes", "old new"),
            (
                "controls",
                "decide",
                "检查采纳条件",
                "Check confirmation",
                "proposal revision current decision",
            ),
        ],
    ),
}
TEMPLATE = """
from openjiuwen.core.foundation.tool import Tool, ToolCard


class {cls}(Tool):
    def __init__(self):
        super().__init__(ToolCard(id="{fn}",name="{fn}",description="{desc}",
                                  input_params={schema!r}))

    async def invoke(self,inputs,**kwargs):
        try:
            return {{"ok":True,"result":{fn}(**inputs)}}
        except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError,ZeroDivisionError) as exc:
            return {{"ok":False,"reason":str(exc) if type(exc) is ValueError else "缺少字段或输入不合法"}}

    async def stream(self,inputs,**kwargs):
        yield await self.invoke(inputs,**kwargs)
"""


def save(path, obj):
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )


def copytree(src, dst):
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            ".pytest_cache",
            "*.egg-info",
            "build",
            "dist",
            ".ruff_cache",
        ),
    )


def i18n(zh, en):
    return {"zh": zh, "en": en}


SKILLS = {
    "policy-reader": ("policy", "extract_policy"),
    "workload-quality": ("allocation", "read_table"),
    "paired-trial": ("decision", "design_trial"),
    "pilot-brief": ("decision", "pilot_brief"),
}


def build_skill(dest, name, examples):
    module, fn = SKILLS[name]
    copytree(ASSETS / name, dest)
    shutil.copy(ROOT / "LICENSE", dest)
    (dest / "scripts").mkdir()
    (dest / "examples").mkdir()
    shutil.copy(MODULES / f"{module}.py", dest / "scripts/core.py")
    (dest / "scripts/run.py").write_text(
        f'''"""Read one JSON document. This tool never writes to the host application."""
import json
import sys
from core import {fn}

if __name__ == "__main__":
    try:
        answer = {fn}(**json.load(sys.stdin))
        print(json.dumps(answer, ensure_ascii=False, allow_nan=False))
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        print(json.dumps({{"error": str(error)}}, ensure_ascii=False))
        sys.exit(2)
''',
        encoding="utf8",
    )
    for item, case in zip(("valid", "invalid"), examples[fn]["cases"], strict=True):
        save(dest / "examples" / f"{item}.json", case["input"])


def build_plugin(target, key, entry, examples):
    title, en, desc, details, tools = entry
    dest = target / key
    if key == "plan-guard":
        copytree(ASSETS / "plan_guard", dest)
    else:
        dest.mkdir()
    prompts = [
        i18n(f"请用合成样例演示{title}", f"Show an example of {en}"),
        i18n("请指出本次输入还缺什么", "Find missing inputs"),
        i18n("请解释检查结果和限制", "Explain the result and its limits"),
    ]
    info = {
        "id": key,
        "name": title,
        "description": desc,
        "version": "0.1.0",
        "source": "local",
        "package_type": "plugin",
        "display_name": i18n(title, en),
        "display_description": i18n(desc, details),
        "default_init_input": prompts[0],
        "quick_inputs": prompts,
        "category": "Engineering",
        "tags": [
            i18n(title, en),
            i18n("业务决策", "Decision support"),
            i18n("质量检查", "Validation"),
        ],
        "tools": [],
    }
    source_dir = dest / "tools"
    source_dir.mkdir(exist_ok=True)
    generated = {}
    readme = [
        f"# {title}",
        desc + "。本地候选版，待组员复核。",
        "在 Python 3.12 环境安装 openjiuwen==0.1.22，按目录加载 manifest.json。执行 python verify.py 验证正常和异常输入。每个工具都返回 ok，成功时读取 result，失败时读取 reason。业务未通过与调用失败分开判断。",
    ]
    for module, fn, zh, english, required in tools:
        if module not in generated:
            source = (
                ASSETS / "plan_guard/plan_guard/__init__.py"
                if module == "guard"
                else MODULES / f"{module}.py"
            )
            generated[module] = source.read_text(encoding="utf8")
        cls = "".join(part.title() for part in fn.split("_")) + "Tool"
        file = f"tools/{module}.py"
        args = required.split()
        kinds = {
            k: {
                "type": "array"
                if k
                in {
                    "documents",
                    "sources",
                    "rules",
                    "events",
                    "history",
                    "cases",
                    "changed",
                    "arms",
                }
                else "integer"
                if k == "max_runs"
                else "string"
                if k in {"decision", "baseline", "objective", "candidate", "scope"}
                else "object"
            }
            for k in args
        }
        for k in ("old", "new", "current", "revision", "proposal"):
            if k in kinds:
                kinds[k] = {}
        if fn == "decide":
            kinds.update(receipt={}, edits={"type": "object"})
        schema = {
            "type": "object",
            "properties": kinds,
            "required": args,
            "additionalProperties": False,
        }
        generated[module] += TEMPLATE.format(fn=fn, cls=cls, desc=zh, schema=schema)
        info["tools"].append(
            {
                "class": cls,
                "file": file,
                "display_name": i18n(zh, english),
                "display_description": i18n(
                    zh + "，只返回检查结果", english + " without side effects"
                ),
            }
        )
        readme.append(
            f"## {fn}\n\n{zh}。输入字段为 {', '.join(args)}。{examples[fn]['guide']}"
        )
    for module, body in generated.items():
        (source_dir / f"{module}.py").write_text(body, encoding="utf8")
    if key == "plan-guard":
        info["skills"] = [{"dir": "skills/plan-guard", "mode": "all"}]
        (dest / "README-cli.md").write_text(
            (dest / "README.md").read_text(encoding="utf8"), encoding="utf8"
        )
    if key == "capacity-screen":
        build_skill(dest / "skills/policy-reader", "policy-reader", examples)
        info["skills"] = [{"dir": "skills/policy-reader", "mode": "all"}]
    save(dest / "manifest.json", info)
    save(dest / "cases.json", {fn: examples[fn] for _, fn, *_ in tools})
    (dest / "README.md").write_text("\n\n".join(readme) + "\n", encoding="utf8")
    shutil.copy(ASSETS / "verify_plugin.py", dest / "verify.py")
    shutil.copy(ROOT / "LICENSE", dest / "LICENSE")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path, help="new output directory")
    dest = parser.parse_args().output
    dest.mkdir(parents=True, exist_ok=False)
    examples = json.loads((ASSETS / "tool_examples.json").read_text(encoding="utf8"))
    (dest / "插件").mkdir()
    for name in SKILLS:
        build_skill(dest / "技能" / name, name, examples)
    for key, entry in CATALOG.items():
        build_plugin(dest / "插件", key, entry, examples)
    for src, folder in [
        ("decision-review-team", "团队技能"),
        ("sandbox_bottleneck_advisor", "技能"),
        ("decision_connector", "连接器"),
    ]:
        target = (
            dest / folder / src.replace("_", "-")
            if folder == "技能"
            else dest / folder / src
        )
        copytree(ASSETS / src, target)
        shutil.copy(ROOT / "LICENSE", target / "LICENSE")
    target = dest / "演进验收"
    target.mkdir()
    for skill in ("policy-reader", "workload-quality", "paired-trial"):
        copytree(ASSETS / skill, target / "ecosystem_assets" / skill)
    profile = Path("app/modules/modeling/profile.py")
    (target / profile.parent).mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "backend" / profile, target / profile)
    shutil.copy(ROOT / "scripts/rehearse_evolution.py", target)
    for key in ["policy", "checkpoints", "allocation"]:
        directory = target / "app/algorithms"
        directory.mkdir(parents=True, exist_ok=True)
        shutil.copy(MODULES / f"{key}.py", directory)
    shutil.copy(ROOT / "LICENSE", target)
    shutil.copy(ASSETS / "复核清单.md", dest)
    shutil.copy(ASSETS / "verify_skills.py", dest)


if __name__ == "__main__":
    main()
