from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from app.core.config import Settings
from app.core.dependencies import COOKIE, Auth, get_db
from app.db.base import engine_for
from app.integrations.agentsociety.mock_adapter import MockSimulationAdapter
from app.integrations.agentsociety.sdk_adapter import AgentSocietySDKAdapter
from app.integrations.llm.client import enabled
from app.integrations.llm.codex_cli import require_local_request
from app.modules.accounts import router as accounts
from app.modules.assistant import router as assistant
from app.modules.assistant.models import Message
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
from sqlalchemy import update
from sqlalchemy.orm import sessionmaker


def plan_service(auth: Auth):
    return PlanService(auth, Reader(auth))


def experiment_service(auth: Auth):
    return ExperimentService(auth, Reader(auth))


def report_service(auth: Auth):
    return ReportService(auth)


def get_worker(request: Request):
    return request.app.state.worker


def create_app(settings: Settings | None = None, adapter=None):
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        adapters = {
            "mock": MockSimulationAdapter,
            "agentsociety": AgentSocietySDKAdapter,
        }
        if adapter is None and cfg.engine not in adapters:
            raise ValueError("EM_ENGINE 仅支持 mock 或 agentsociety")
        cfg.storage.mkdir(parents=True, exist_ok=True)
        engine = engine_for(cfg.database_url)
        factory = sessionmaker(engine, expire_on_commit=False)
        app.state.settings = cfg
        app.state.sessions = factory
        try:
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
                SqlAlchemyRunStore(factory),
                cfg.storage / "runs",
            )
            with ThreadPoolExecutor(
                max_workers=4, thread_name_prefix="assistant"
            ) as pool:
                app.state.replies = pool
                yield
        finally:
            if hasattr(app.state, "worker"):
                app.state.worker.shutdown(wait=True)
            engine.dispose()

    app = FastAPI(
        title="AI 入企沙盘",
        version="0.4.0",
        lifespan=lifespan,
        dependencies=[Depends(require_local_request)]
        if cfg.provider == "codex_cli"
        else [],
    )
    plans.register_contract_error_handlers(app)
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
        projects,
        modeling,
        plans,
        experiments,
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
            "engine": cfg.engine,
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
