"""Isolated, file-backed SQLite DB per test, with independent request sessions."""

import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

# Keep these imports local to the standalone harness.
tests = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(tests.parent), str(tests)]
from app.modules.plans.models import PlansBase  # noqa: E402
from app.modules.plans.service import PlanService  # noqa: E402
from zpj_stubs import FakeAuthProvider, FakeConfirmedModelReader  # noqa: E402

del sys.path[:2]


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'plans.db'}")

    @event.listens_for(engine, "connect")
    def enable_fk(connection, _):
        connection.execute("PRAGMA foreign_keys = ON")

    PlansBase.metadata.create_all(engine)
    try:
        yield sessionmaker(engine)
    finally:
        engine.dispose()


@pytest.fixture
def db(sessions):
    with sessions() as session:
        yield session


@pytest.fixture
def auth():
    return FakeAuthProvider("A")


@pytest.fixture
def reader():
    return FakeConfirmedModelReader()


@pytest.fixture
def service(auth, reader):
    return PlanService(auth, reader)


@pytest.fixture
def draft_data():
    return {
        "title": "退款处理",
        "model_version_id": "refund-v1",
        "config": {
            "task_allocations": [
                {"task_type": "退款", "handler_type": "human", "role_id": "support"}
            ],
            "review_rules": [
                {"name": "财务复核", "trigger": "退款前", "reviewer_role_id": "finance"}
            ],
            "notes": {"region": ["华南"]},
        },
    }
