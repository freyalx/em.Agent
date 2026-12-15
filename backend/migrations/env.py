from alembic import context
from app.core.config import Settings
from app.db.base import engine_for
from app.db.schema import metadata
from app.modules.plans.models import UTCDateTime


def render_item(kind, value, auto):
    if kind == "type" and isinstance(value, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


settings = Settings()
options = {"target_metadata": metadata, "render_item": render_item}
if context.is_offline_mode():
    context.configure(url=settings.database_url, literal_binds=True, **options)
    with context.begin_transaction():
        context.run_migrations()
else:
    if settings.database_url == "sqlite:///.local/workspace.db":
        from pathlib import Path

        Path(".local").mkdir(exist_ok=True)
    engine = engine_for(settings.database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, **options)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
