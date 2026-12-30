from time import perf_counter

from app.core.config import ReasoningEffort
from app.core.dependencies import Auth, get_auth
from app.integrations.llm import client
from app.integrations.llm.codex_cli import LocalOnly, require_local_request
from app.integrations.llm.runtime import ActiveModelView, Selection, configure, describe
from app.modules.zpj_contracts import Schema
from fastapi import APIRouter, Request, Response

router = APIRouter(prefix="/api/v1/me/model", tags=["模型配置"])


class ConnectionResult(Schema):
    ok: bool
    model: str
    reasoning_effort: ReasoningEffort
    latency_ms: int
    message: str


def selection(request, auth, body=None, *, save=False):
    state = request.app.state
    uid = auth.current_user.user_id
    if body and body.mode == "codex_cli":
        if state.settings.provider != "codex_cli":
            raise LocalOnly("codex_disabled", "服务未启用本机 Codex CLI")
        require_local_request(request)
    with state.model_lock:
        config = state.model_overrides.get(uid)
        if body:
            config = configure(body, config)
        if save:
            # A concurrent logout may have invalidated this request since authentication.
            get_auth(request, auth.db)
            if config:
                state.model_overrides[uid] = config
            else:
                state.model_overrides.pop(uid, None)
    return config


@router.get("")
def current(request: Request, response: Response, auth: Auth) -> ActiveModelView:
    response.headers["Cache-Control"] = "no-store"
    return describe(request.app.state.settings, selection(request, auth))


@router.put("")
def update(request: Request, auth: Auth, body: Selection) -> ActiveModelView:
    return describe(
        request.app.state.settings, selection(request, auth, body, save=True)
    )


@router.post("/test")
def probe(
    request: Request, auth: Auth, body: Selection | None = None
) -> ConnectionResult:
    base = request.app.state.settings
    config = selection(request, auth, body)
    cfg = config.apply(base) if config else base
    view = describe(base, config)
    start = perf_counter()
    try:
        "".join(client.complete(cfg, "只回复 OK", {"text": "OK"}, stream=False))
        ok, message = True, "连接成功"
    except client.ModelUnavailable:
        ok = False
        message = {
            "offline": "当前为离线模式，请先选择在线模型",
            "codex_cli": "连接失败，请检查本机 Codex 登录状态和额度",
            "http": "连接失败，请检查接口地址、模型 ID 和 API Key",
        }[cfg.provider]
    return ConnectionResult(
        ok=ok,
        model=view.model,
        reasoning_effort=view.reasoning_effort,
        latency_ms=round((perf_counter() - start) * 1000),
        message=message,
    )
