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
            if not isinstance(inputs, dict) or inputs.keys() - self.card.input_params["properties"].keys():
                raise ValueError("请按工具定义提供输入字段")
            return {{"success":True,"result":{fn}(**inputs)}}
        except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError,ZeroDivisionError) as exc:
            return {{"success":False,"reason":str(exc) if type(exc) is ValueError else "缺少字段或输入不合法"}}

    async def stream(self,inputs,**kwargs):
        yield await self.invoke(inputs,**kwargs)
"""


def save(path, obj):
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )


def copy_notices(dest):
    for name in ("LICENSE", "NOTICE"):
        shutil.copy(ROOT / name, dest / name)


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
            "logs",
            "*.log",
            "*.db",
            ".env*",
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


# The run-time code is copied from the platform. Only packaging, examples
# and the public input/output conventions live here.
SKILL_GUIDES = {
    "policy-reader": (
        "企业制度解析",
        "在审批或工单分派前，将明确的岗位制度转换为带原文位置的规则。",
        "`sources[]` 每项包含资料编号 `document_id`、位置 `locator`、原文 `quote`。岗位、人数和任务需在同一行。",
        "`rules[]` 含 `task_type`、`role_id`、`ai_allowed`、`human_only` 和 `ai_reviewer_id`。`evidence[]` 保留出处，`unresolved[]` 列出待确认项。条款不明时禁止据此授权。",
        "首条规则 `ai_allowed=true`，无待确认项",
        "首条规则 `ai_allowed=false`，`unresolved` 提示确认权限",
        "P2 capacity-screen 内嵌同源的 policy-reader，另有读表与容量计算。单独解析制度只需本目录。",
    ),
    "workload-quality": (
        "业务量表质量检查",
        "合并客服、仓储等业务的同一批任务表，核查单位、来源和任务权限。",
        "`documents[]` 含 `name`、`version`、`fragments[]`，片段用 `text` 和 `locator` 标识原文。`rules[]` 按 `task_type` 指定岗位与 AI 权限。九列表头和单位见正常样例，转人工百分比 5 表示 5%。",
        "`duration_minutes` 为分钟数，`tasks[]` 给出任务量、人工与 AI 耗时及复核负担，`basis` 保留出处。未识别到表头时返回 `null`。数据冲突会输出错误对象。",
        "`duration_minutes=60`，首项任务量 20",
        "无法识别表头，输出 `null`",
        "P2 capacity-screen 的 read_table 复用此逻辑。此技能只做输入核对，不搜索分流比例。",
    ),
    "paired-trial": (
        "对照实验设计",
        "为排班、自动分流等方案在运行前检查对照条件和计算预算。",
        "`arms[]` 每项指定 `plan`、`model`、`input`、`seed`、`scope`。`baseline` 必须在方案中，`objective` 指定指标，`max_runs` 限制次数。",
        "`valid` 判定条件是否一致，`issues[]` 返回原因，`runs` 给出建议运行次数。无效时为 0。`baseline`、`objective` 与 `arms` 保留原设置。",
        "`valid=true`，`runs=2`",
        "种子不同，`valid=false`，`runs=0`",
        "P2 capacity-screen 的 design_trial 复用此逻辑。技能不执行实验，实际输入和结果仍需复核。",
    ),
    "pilot-brief": (
        "试点建议与代价",
        "在流程替换或自动化试点前，用已核对的指标判断是否进入人工评估。",
        "`baseline`、`candidate` 是不同运行编号，`objective` 指定主指标，`scope` 指定范围。`evidence` 按 `运行编号/指标名` 索引，记录 `subject`、`metric`、`unit`、`value` 和 `scope`。",
        "`decision` 为 `hold`、`budget_review` 或 `pilot_candidate`。`reason` 和 `stop_rule` 说明原因与停止条件，`primary`、`quality`、`budget` 含成对值和 `evidence_ids`。缺失的证据组为 `null`。",
        "主指标改善且质量与预算达标，返回 `pilot_candidate`",
        "解决率下降，返回 `hold`",
        "P3 decision-evidence 的 pilot_brief 复用此逻辑。原始事件审计由 P3 负责，试点需人工确认。",
    ),
}

# Extra invariants supplement the per-tool assertions in tool_examples.json.
SKILL_CHECKS = {
    "policy-reader": ((["unresolved"], []), (["rules", 0, "ai_allowed"], False)),
    "workload-quality": ((["tasks", 0, "count"], 20),),
    "paired-trial": ((["runs"], 2), (["runs"], 0)),
    "pilot-brief": ((["quality", "after"], 0.96), (["quality", "after"], 0.81)),
}

TOOL_RESULTS = {
    "check_plan": "对象，`valid` 与 `issues[]`",
    "design_trial": "对象，`valid`、`issues[]` 与 `runs`",
    "extract_policy": "对象，`roles[]`、`rules[]`、`evidence[]` 与 `unresolved[]`",
    "read_table": "含 `tasks[]`、`duration_minutes` 和 `basis` 的对象，表头未知时为 `null`",
    "screen": "对象，`range`、`selected` 与 `search`",
    "pilot_brief": "对象，`decision`、`reason` 与 `stop_rule`",
    "audit_run": "含 `issues`、`examples` 与复算指标的对象",
    "verify_claim": "不匹配的字段名数组",
    "attribute": "归因类别字符串",
    "plan_replay": "对象，`recheck` 与 `reusable`",
    "compare_versions": "对象，`eligible_for_review`、`blocked` 与 `slices`",
    "assess_budget": "对象，`admit` 与用量汇总",
    "difference": "变更数组，含 `path`、`op` 和前后值",
    "decide": "对象，`write` 及对应的 `value`、`receipt` 或 `status`",
}

PLUGIN_GUIDES = {
    "plan-guard": (
        "可接入审批流、客服分派和仓储作业，在保存配置前核对强制复核与岗位权限。",
        "调用方提供完整制度和任务清单，未明确授权则只允许人工，任务须逐一对应。CLI 仅用标准库，判断业务结果看 valid。插件先看 success，再看 result.valid。认证、审批和执行均由宿主负责。详见 [CLI 说明](README-cli.md)。",
    ),
    "capacity-screen": (
        "适合排班与工单路由工具，用岗位工时筛选分流区间并检查对照实验。",
        "内嵌 skills/policy-reader 与独立版由同一提交、同一生成器构建，升级时一起重新导出。搜索只覆盖枚举过的组合，超过六类采用有限搜索。等待时间需另做排队试验。",
    ),
    "decision-evidence": (
        "通用数据报告可单独使用 verify_claim。例如核对城北和城南的客流数据，识别数值相同却引用了其他地区的结论。",
        "audit_run 需要逐单事件与冻结配置。verify_claim 只核对结构化字段。原始数据真实性、范围选择与试点批准由宿主和审核人负责。",
    ),
    "skill-regression": (
        "用于通用工作流回归。例如翻译流程修改译文后，仅重查译文和依赖它的目录，再按场景对照新旧结果。",
        "只给出受影响节点和送审判据。宿主维护无环依赖、样例版本与关键错误标记，负责实际重放、审批和回滚。",
    ),
    "agent-guardrails": (
        "对任意 Agent 做预算准入与重复确认检查。例如校对助手可在扣费前核实用量上界，在写回标题前核实版本和回执。",
        "宿主提供可信的请求历史、用量上界及回执，在同一事务内完成权限检查、版本校验、事务锁与写入，负责实际扣费。工具本身不调用模型或写数据库。",
    ),
}


def write_skill_files(dest, name, fn, cases):
    title, intro, inputs, outputs, valid, invalid, boundary = SKILL_GUIDES[name]
    (dest / "README.md").write_text(
        f"""# {title}

{intro} 可独立于沙盘按 JSON 协议使用，也可由 T1 decision-review-team 的角色调用。

## 独立运行

仅需 Python 3.12 标准库，零第三方依赖。进入本目录执行以下命令。

```sh
python scripts/run.py < examples/valid.json
python scripts/run.py < examples/invalid.json
python scripts/verify.py
```

| 输入 | 预期结果 |
|---|---|
| [正常样例](examples/valid.json) | {valid} |
| [异常样例](examples/invalid.json) | {invalid} |

自测用两个独立进程核对 [预期字段](examples/expected.json)。通过时输出 `valid=true` 和 `negative_checked=true` 的 JSON 摘要并退出 0。详见[输入输出说明](schemas/io_contract.md)。

## 适用边界

{boundary}

采用 [Apache 2.0 许可证](LICENSE)。
""",
        encoding="utf8",
    )
    (dest / "requirements.txt").write_text("# Python 3.12 standard library only.\n")
    (dest / "schemas").mkdir()
    (dest / "schemas/io_contract.md").write_text(
        f"""# {title} · `{fn}`

## 输入

从标准输入读取一个 UTF-8 JSON 对象。{inputs}

## 输出

{outputs}

正常返回和业务拒绝均退出 0。输入结构错误或无法计算时返回 `{{"error":"原因"}}` 并退出 2。调用方应先检查退出码，再解释返回值。
""",
        encoding="utf8",
    )
    expected = {"skill": name}
    for index, (key, case) in enumerate(zip(("valid", "invalid"), cases, strict=True)):
        save(dest / "examples" / f"{key}.json", case["input"])
        # The plugin wraps the identical function result in an extra "result" field.
        if case["path"][0] != "result":
            raise ValueError(f"Unexpected tool path for {fn}")
        expected[key] = [{"path": case["path"][1:], "expected": case["expected"]}]
        if index < len(SKILL_CHECKS[name]):
            path, value = SKILL_CHECKS[name][index]
            expected[key].append({"path": path, "expected": value})
    save(dest / "examples/expected.json", expected)
    shutil.copy(ASSETS / "verify_light_skill.py", dest / "scripts/verify.py")


def write_plugin_files(dest, info, rows, cases):
    use, boundary = PLUGIN_GUIDES[info["id"]]
    table = "\n".join(rows)
    total = sum(len(entry["cases"]) for entry in cases.values())
    (dest / "README.md").write_text(
        f"""# {info['name']}

{info['description']}{use}

## 安装与自测

在本目录使用 Python 3.12。使用独立虚拟环境安装 [requirements.txt](requirements.txt) 中的 openjiuwen 及 OTLP 导出器。

```sh
python -m pip install -r requirements.txt
python verify.py
```

DeepAgent 按 [manifest.json](manifest.json) 加载，逐一调用并卸载 {len(rows)} 个工具。脚本检查输入与输出 Schema 及关键业务字段。预期输出 {total} 条带 `runtime="DeepAgent"` 的 JSON 样例结果和框架日志，退出码为 0。每个工具的 `case` 0、1 分别对应 [cases.json](cases.json) 中的输入与预期字段，`checked` 显示实际核对值。全程使用本地数据。

## 工具接口

| 工具名 | 类 | 输入字段 | 成功时的 result 与判据 |
|---|---|---|---|
{table}

调用成功返回 `{{"success": true, "result": ...}}`，输入错误等调用失败返回 `{{"success": false, "reason": "原因"}}`。`success=true` 只表示工具完成计算，业务仍可能被拒绝。请继续检查表中的业务判据，详见[返回结构](schemas/output_envelope.json)。

## 边界与宿主责任

{boundary}

采用 [Apache 2.0 许可证](LICENSE)。
""",
        encoding="utf8",
    )
    (dest / "schemas").mkdir(exist_ok=True)
    shutil.copy(ASSETS / "output_envelope.json", dest / "schemas")
    shutil.copy(ASSETS / "plan_guard/requirements.txt", dest / "requirements.txt")


def build_skill(dest, name, examples):
    module, fn = SKILLS[name]
    copytree(ASSETS / name, dest)
    copy_notices(dest)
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
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError) as error:
        print(json.dumps({{"error": str(error)}}, ensure_ascii=False))
        sys.exit(2)
''',
        encoding="utf8",
    )
    write_skill_files(dest, name, fn, examples[fn]["cases"])


def build_plugin(target, key, entry, examples):
    title, en, desc, details, tools = entry
    dest = target / key
    if key == "plan-guard":
        copytree(ASSETS / "plan_guard", dest)
    else:
        dest.mkdir()
    prompts = [
        i18n(f"请用以下资料{zh}，指出依据和待确认项", f"{english} and explain the evidence and uncertainties")
        for _, _, zh, english, _ in tools[:3]
    ]
    if key == "plan-guard":
        prompts.extend([
            i18n("核对 AI 经手的工单是否安排了指定岗位复核", "Check the required reviewer for AI-handled tickets"),
            i18n("列出岗位容量不足和漏分的任务", "Find unstaffed roles and missing assignments"),
        ])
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
    rows = []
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
        for k, field in kinds.items():
            if field["type"] == "array":
                field["items"] = {"type": "string" if k == "changed" else "object"}
        for k in ("old", "new", "proposal"):
            if k in kinds:
                kinds[k] = {}
        if fn == "decide":
            revision = {"oneOf": [{"type": "integer", "minimum": 0}, {"type": "string", "pattern": r"\S"}]}
            kinds.update(
                revision=revision, current=revision, decision={"enum": ["accept", "reject"]},
                receipt={}, edits={"type": "object"}
            )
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
        fields = ", ".join(args)
        if fn == "decide":
            fields += "（可选 receipt、edits）"
        rows.append(f"| `{fn}` | `{cls}` | {fields} | {TOOL_RESULTS[fn]}。{examples[fn]['guide']} |")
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
    cases = {fn: examples[fn] for _, fn, *_ in tools}
    save(dest / "cases.json", cases)
    write_plugin_files(dest, info, rows, cases)
    shutil.copy(ASSETS / "verify_plugin.py", dest / "verify.py")
    copy_notices(dest)


def build_connector(dest):
    # Export only distributable files. A local host may keep private state
    # alongside the connector, which must never be copied into a market ZIP.
    source = ASSETS / "decision_connector"
    target = dest / "decision-connector"
    (target / "examples").mkdir(parents=True)
    for filename in (
        "manifest.json",
        "mcp.json",
        "token-schema.json",
        "icon.png",
        "connector.py",
        "requirements.txt",
        "README.md",
        "examples/sample_calls.json",
        "test_connector.py",
    ):
        shutil.copy(source / filename, target / filename)
    copy_notices(target)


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
    build_connector(dest / "连接器")
    for src, folder in [
        ("decision-review-team", "团队技能"),
        ("sandbox_bottleneck_advisor", "技能"),
    ]:
        target = dest / folder / src.replace("_", "-")
        copytree(ASSETS / src, target)
        copy_notices(target)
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
    copy_notices(target)
    (dest / "pytest.ini").write_text(
        "[pytest]\n"
        "testpaths = 插件 技能 连接器\n"
        "pythonpath = 插件/plan-guard 技能/sandbox-bottleneck-advisor\n",
        encoding="utf8",
    )
    shutil.copy(ASSETS / "复核清单.md", dest)
    shutil.copy(ASSETS / "verify_skills.py", dest)


if __name__ == "__main__":
    main()
