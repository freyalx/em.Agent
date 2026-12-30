import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from threading import Lock

from app.core.config import Settings
from app.core.dependencies import COOKIE, Auth, get_db
from app.db.base import engine_for
from app.integrations.agentsociety.local_adapter import LocalSocietyAdapter
from app.integrations.agentsociety.mock_adapter import MockSimulationAdapter
from app.integrations.llm.client import enabled
from app.integrations.llm.codex_cli import require_local_request
from app.modules.accounts import model_router
from app.modules.accounts import router as accounts
from app.modules.assistant import router as assistant
from app.modules.assistant.models import Message
from app.modules.experiments import decision_router
from app.modules.experiments import router as experiments
from app.modules.experiments.service import ExperimentService
from app.modules.experiments.store import SqlAlchemyRunStore
from app.modules.modeling import router as modeling
from app.modules.modeling.service import Reader
from app.modules.plans import router as plans
from app.modules.plans.service import PlanService
from app.modules.projects import router as projects
from app.modules.reports import router as reports
from app.modules.reports.service import ReportService
from app.modules.zpj_contracts import ErrorBody
from app.workers.runner import SimulationWorker
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import update
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import sessionmaker


def plan_service(auth: Auth):
    return PlanService(auth, Reader(auth))


def experiment_service(auth: Auth):
    return ExperimentService(auth, Reader(auth))


def report_service(auth: Auth, request: Request):
    return ReportService(
        auth,
        experiment_service(auth),
        orchestrator=request.app.state.settings.orchestrator,
    )


def get_worker(request: Request):
    return request.app.state.worker


def claim_local_owner(storage):
    """Keep an exclusive OS lock until the local application exits, even on a crash."""
    marker = (storage / ".worker.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            marker.seek(0)
            msvcrt.locking(marker.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        marker.close()
        raise RuntimeError(
            "该工作区正在运行，或无法锁定数据目录。请检查原服务和目录权限。"
        ) from exc
    return marker


def create_app(settings: Settings | None = None, adapter=None):
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        from app.modules.modeling.profile import VOCABULARIES, skill_terms

        for skill in VOCABULARIES:
            skill_terms(skill)
        adapters = {
            "mock": MockSimulationAdapter,
            "agentsociety": lambda: LocalSocietyAdapter(cfg.society_python),
        }
        if adapter is None and cfg.engine not in adapters:
            raise ValueError("EM_ENGINE 仅支持 mock 或 agentsociety")
        if cfg.orchestrator not in ("direct", "openjiuwen"):
            raise ValueError("EM_ORCHESTRATOR 仅支持 direct 或 openjiuwen")
        if cfg.orchestrator == "openjiuwen":
            from app.integrations.jiuwen import ensure_runtime

            ensure_runtime()
        cfg.storage.mkdir(parents=True, exist_ok=True)
        engine = engine_for(cfg.database_url)
        factory = sessionmaker(engine, expire_on_commit=False)
        app.state.settings = cfg
        app.state.model_lock = Lock()
        app.state.model_overrides = {}
        app.state.sessions = factory
        store = SqlAlchemyRunStore(factory)
        owner = None
        try:
            if cfg.recover_local_runs:
                owner = claim_local_owner(cfg.storage)
                store.settle_interrupted_runs()
            # One API process owns the local executors. Recover replies interrupted on restart.
            with factory.begin() as db:
                db.execute(
                    update(Message)
                    .where(Message.status == "generating")
                    .values(
                        status="error",
                        text=Message.text + "\n服务已重启，请重新发送问题。",
                    )
                )
            app.state.worker = SimulationWorker(
                adapter or adapters[cfg.engine](),
                store,
                cfg.storage / "runs",
            )
            with ThreadPoolExecutor(
                max_workers=4, thread_name_prefix="assistant"
            ) as pool:
                app.state.replies = pool
                yield
        finally:
            with app.state.model_lock:
                app.state.model_overrides.clear()
            if hasattr(app.state, "worker"):
                app.state.worker.shutdown(wait=True)
            engine.dispose()
            if owner:
                owner.close()

    app = FastAPI(
        title="AI 入企沙盘",
        version="1.0.0",
        lifespan=lifespan,
        dependencies=(
            [Depends(require_local_request)] if cfg.provider == "codex_cli" else []
        ),
    )
    plans.register_contract_error_handlers(app)

    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    async def database_unavailable(_request: Request, _exc: Exception):
        error = ErrorBody(
            code="database_unavailable",
            message="数据库暂时不可用，请稍后重试",
            detail=None,
        )
        return JSONResponse(status_code=503, content=error.model_dump())

    app.dependency_overrides.update(
        {
            plans.get_db: get_db,
            plans.get_plan_service: plan_service,
            experiments.get_experiment_service: experiment_service,
            experiments.get_worker: get_worker,
            reports.get_report_service: report_service,
        }
    )
    for module in (
        accounts,
        model_router,
        projects,
        modeling,
        plans,
        experiments,
        decision_router,
        reports,
        assistant,
    ):
        app.include_router(
            module.router,
            responses={s: {"model": ErrorBody} for s in (401, 404, 409, 422, 503)},
        )

    @app.get("/health", tags=["服务"])
    def health():
        return {
            "status": "ok",
            "assistant": "configured" if enabled(cfg) else "offline",
            "llm_provider": cfg.provider,
            **({"llm_model": cfg.llm_model} if cfg.provider == "http" else {}),
            "engine": cfg.engine,
            "orchestrator": cfg.orchestrator,
        }

    # Overrides supply auth to the partner routers at runtime. Document it there too.
    build_spec = app.openapi

    def openapi():
        spec = build_spec()
        spec["components"]["securitySchemes"] = {
            "SessionCookie": {"type": "apiKey", "in": "cookie", "name": COOKIE}
        }
        spec["security"] = [{"SessionCookie": []}]
        for path in ("/api/v1/auth/register", "/api/v1/auth/login", "/health"):
            for operation in spec["paths"][path].values():
                operation["security"] = []
        return spec

    app.openapi = openapi
    return app


app = create_app()
