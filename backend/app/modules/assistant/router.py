import asyncio
from typing import Annotated

from app.core.dependencies import DB, Auth, paginate, reserve_write
from app.db.base import new_id
from app.integrations.llm.runtime import resolve_settings
from app.modules.zpj_contracts import NotFoundError, Page, PageParams, ValidationError
from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from .actions import apply_action, make_action, owned_action, require_pending, validate
from .context import collect
from .generation import event, generate
from .models import Action, Conversation, Message
from .schemas import (
    Accepted,
    Apply,
    Card,
    Chat,
    EditCard,
    MessageView,
    Question,
    Receipt,
)

router = APIRouter(prefix="/api/v1", tags=["项目助手"])


def owned_chat(auth, key, lock=False):
    if lock:
        reserve_write(auth.db)
    stmt = select(Conversation).filter_by(id=key, user_id=auth.current_user.user_id)
    row = auth.db.scalar(stmt.with_for_update() if lock else stmt)
    if not row:
        raise NotFoundError()
    auth.project(row.project_id)
    return row


@router.put("/projects/{project_id}/assistant/conversation")
def conversation(project_id: str, auth: Auth, db: DB) -> Chat:
    auth.project(project_id, lock=True)
    keys = {"project_id": project_id, "user_id": auth.current_user.user_id}
    row = db.scalar(select(Conversation).filter_by(**keys))
    if not row:
        row = Conversation(**keys)
        db.add(row)
    db.commit()
    return row


def cards(db, key):
    return [
        Card.model_validate(a, from_attributes=True)
        for a in db.scalars(select(Action).filter_by(message_id=key))
    ]


@router.get("/conversations/{conversation_id}/messages")
def history(
    conversation_id: str, auth: Auth, db: DB, query: Annotated[PageParams, Query()]
) -> Page[MessageView]:
    owned_chat(auth, conversation_id)
    stmt = (
        select(Message).filter_by(conversation_id=conversation_id).order_by(Message.seq)
    )
    page = paginate(db, stmt, query, MessageView)
    by_id = {m.id: m for m in page.items}
    for a in db.scalars(select(Action).where(Action.message_id.in_(by_id.keys()))):
        by_id[a.message_id].actions.append(Card.model_validate(a, from_attributes=True))
    return page


@router.post("/conversations/{conversation_id}/messages", status_code=202)
def ask(
    conversation_id: str, body: Question, auth: Auth, db: DB, request: Request
) -> Accepted:
    chat = owned_chat(auth, conversation_id, lock=True)
    keys = {"conversation_id": chat.id, "client_id": body.client_id}
    existing = db.scalar(select(Message.id).filter_by(**keys, role="assistant"))
    if existing:
        return Accepted(reply_id=existing)
    context, facts = collect(auth, chat, body, request.app.state.settings.orchestrator)
    prompt = Message(
        **keys,
        role="user",
        text=body.text,
        seq=chat.next_seq,
        context=context,
        status="done",
    )
    reply = Message(
        **keys,
        id=new_id(),
        role="assistant",
        text="",
        seq=chat.next_seq + 1,
        context=context,
        status="generating",
        citations=facts["sources"],
    )
    explicit = None
    if body.proposal:
        explicit = make_action(chat.project_id, context, facts, body.proposal)
        explicit.message_id = reply.id
    chat.next_seq += 2
    db.add_all([prompt, reply])
    db.commit()
    state = request.app.state
    state.replies.submit(
        generate,
        state.sessions,
        resolve_settings(state, auth.current_user.user_id),
        reply.id,
        chat.project_id,
        facts,
        explicit,
    )
    return Accepted(reply_id=reply.id)


def snapshot(sessions, key):
    with sessions() as db:
        msg = db.get(Message, key)
        return (
            msg.text,
            msg.status,
            msg.citations,
            msg.context.get("workflow"),
            (
                [a.model_dump(mode="json") for a in cards(db, key)]
                if msg.status != "generating"
                else []
            ),
        )


@router.get(
    "/messages/{message_id}/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
def stream(message_id: str, auth: Auth, db: DB, request: Request):
    row = db.get(Message, message_id)
    if not row or row.role != "assistant":
        raise NotFoundError()
    owned_chat(auth, row.conversation_id)
    db.commit()

    async def events():
        previous = None
        last_workflow = None
        seen = 0
        steps = []
        while True:
            text, status, citations, workflow, actions = await run_in_threadpool(
                snapshot, request.app.state.sessions, message_id
            )
            if previous is None or not text.startswith(previous):
                yield event("snapshot", {"text": text})
            elif text != previous:
                yield event("delta", {"text": text[len(previous) :]})
            previous = text
            if workflow and workflow != last_workflow:
                # Fast tools can start and finish between two polls. Replay only
                # actual recorded transitions, preserving the snapshot wire format.
                transitions = workflow.get("transitions", [])
                if transitions:
                    for change in transitions[seen:]:
                        if change["status"] == "running":
                            steps.append(change)
                        else:
                            steps[-1] = change
                        yield event(
                            "workflow",
                            {
                                **workflow,
                                "steps": steps,
                                "plan": [s["name"] for s in steps],
                                "transitions": transitions[: seen + 1],
                            },
                        )
                        seen += 1
                else:
                    yield event("workflow", workflow)
                last_workflow = workflow
            if status != "generating":
                yield event("citations", citations)
                yield event("actions", actions)
                yield event(status, {"reply_id": message_id})
                return
            await asyncio.sleep(0.15)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/assistant-actions/{action_id}")
def action(action_id: str, auth: Auth) -> Card:
    return owned_action(auth, action_id)[0]


@router.patch("/assistant-actions/{action_id}")
def edit(action_id: str, body: EditCard, auth: Auth, db: DB) -> Card:
    card, pid = owned_action(auth, action_id, lock=True)
    require_pending(card)
    if body.skip and body.edited_value is None:
        card.status = "skipped"
    elif not body.skip and body.edited_value is not None:
        card.edited = validate(card.kind, body.edited_value)
        if card.kind == "create_plan_bundle":
            from app.modules.modeling.service import Reader

            from .bundles import checked_bundle

            model = Reader(auth).load(card.target_id, pid)
            card.edited = checked_bundle(model.content, card.edited)
        if card.kind == "edit_model":
            manual = {
                r["id"]: r.get("manual_basis", "") for r in card.old_value["rules"]
            }
            if any(
                r["manual_basis"] != manual.get(r["id"], "")
                for r in card.edited["rules"]
            ):
                raise ValidationError(message="人工依据请在业务建模页面核实")
    else:
        raise ValidationError(message="请选择编辑或略过")
    db.commit()
    return card


@router.post("/assistant-actions/{action_id}/apply", response_model_exclude_none=True)
def apply(action_id: str, body: Apply, auth: Auth, request: Request) -> Receipt:
    return apply_action(auth, action_id, body, request.app.state.worker)
