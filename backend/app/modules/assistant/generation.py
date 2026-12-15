import json
import re
from time import monotonic

from app.integrations.llm.client import complete, enabled
from app.modules.experiments.schemas import RetestCreateRequest
from app.modules.modeling.schemas import ModelContent
from app.modules.plans.schemas import PlanConfig
from app.modules.projects.schemas import Topic
from app.modules.zpj_contracts import ValidationError
from pydantic import ValidationError as Invalid

from .actions import make_action
from .models import Message
from .schemas import Proposal

MARKER = "<suggestion>"
SYSTEM = """你是企业项目的右栏助手。用简短中文直接回答当前问题，说明资料名称、原文位置或运行编号。
只依据所给事实。区分观察、原因假设和估计。缺资料时追问。不要声称已经修改、确认或启动。
如用户需要可执行改动且有目标，正文后追加 <suggestion> 和一个 JSON 对象，不用代码块。
形如 {"kind":"update_plan_title","value":"华南试点","reason":"说明范围"}。
第1页用 edit_topic，value 只含变动字段。第2页用 edit_model，value 是完整内容，不代填人工依据。
第3页可选 update_plan_title、update_plan_change_note、patch_plan_config（顶层合并，完整保留子字段）。
第4页只解释。第5页用 retest，基于当前实验只改一项。只读版本不生成编辑卡。"""


def local_reply(facts):
    prefix = "当前为离线模式。"
    page = facts["page"]
    if page == 1:
        names = {
            "question": "问题",
            "goals": "目标",
            "scenario": "场景",
            "constraints": "约束",
            "evaluation": "评价重点",
        }
        missing = [label for key, label in names.items() if not facts["topic"].get(key)]
        text = (
            "请补充" + "、".join(missing) if missing else "课题字段齐全，请核对依据。"
        )
        if item := next(
            (s for s in facts["sources"] if "name" in s and "quote" in s), None
        ):
            text += f" 《{item['name']}》{item['locator']}提到“{item['quote'][:140]}”。"
    elif page == 2:
        model = facts.get("model")
        text = (
            ("；".join(model["issues"]) or "未检测到结构问题，请核对规则原文。")
            if model
            else "请选择业务模型。"
        )
    elif page == 3 and "plan" in facts:
        text = "当前方案为" + facts["plan"]["title"]
        title = re.search(
            r"标题(?:改为|改成|设为)[：:\s]*[“「]?([^”」\n]+)", facts["question"]
        )
        if title and facts["plan"]["status"] == "draft":
            return prefix + text + "，请核对标题建议。", Proposal(
                kind="update_plan_title",
                value=title[1].strip(),
                reason="按本次输入修改标题",
            )
    elif "comparison" in facts:
        comparison = facts["comparison"]
        text = (
            "当前状态为"
            + comparison["status"]
            + "。"
            + "、".join(
                r["plan_title"] + " " + r["status"] for r in comparison["summary"]
            )
        )
        text += f"。本次选取了 {len(facts.get('events', []))} 条运行记录。"
    else:
        text = "请先选择当前页面的对象。"
    return prefix + text, None


def generate(sessions, settings, reply_id, pid, facts, explicit):
    with sessions() as db:
        reply = db.get(Message, reply_id)
        db.commit()  # release the connection while waiting for the external model
        try:
            proposal = None
            if explicit:
                db.add(explicit)
                reply.text = "已整理你提交的修改，请核对建议卡。采纳前不会更改项目。"
            elif enabled(settings):
                target = {
                    1: Topic,
                    2: ModelContent,
                    3: PlanConfig,
                    5: RetestCreateRequest,
                }.get(facts["page"])
                if target:
                    facts["value_schema"] = target.model_json_schema()
                raw = ""
                last = 0
                for part in complete(settings, SYSTEM, facts, stream=True):
                    raw += part
                    if len(raw) > 100000:
                        raise ValueError("回复过长")
                    if MARKER not in raw and monotonic() - last > 0.12:
                        # Never emit a partial suggestion marker as ordinary prose.
                        start = raw.rfind("<")
                        reply.text = (
                            raw[:start]
                            if start >= 0 and MARKER.startswith(raw[start:])
                            else raw
                        )
                        db.commit()
                        last = monotonic()
                answer, _, card = raw.partition(MARKER)
                reply.text = answer.rstrip()
                if card:
                    try:
                        proposal = Proposal.model_validate_json(card.strip())
                    except Invalid:
                        reply.text += "\n建议格式无效，请重新提问。"
                if not reply.text:
                    raise ValueError("空回答")
            else:
                reply.text, proposal = local_reply(facts)
            if proposal:
                try:
                    action = make_action(pid, reply.context, facts, proposal)
                    action.message_id = reply.id
                    db.add(action)
                except ValidationError:
                    reply.text += "\n建议与目标不符，请核对后重试。"
            reply.status = "done"
            db.commit()
        except Exception:  # noqa: BLE001 -- every background reply must reach a terminal state
            db.rollback()
            reply = db.get(Message, reply_id)
            reply.status = "error"
            reply.text += "\n生成中断，请重试。原草稿没有改变。"
            db.commit()


def event(kind, data):
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
