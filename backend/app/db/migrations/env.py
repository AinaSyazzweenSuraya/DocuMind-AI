"""Alembic environment (design 8.5).

Operator step (the app never migrates silently):
    cd backend; .\\.venv\\Scripts\\alembic.exe upgrade head

URL resolution: ``config.attributes["connection"]`` (an open Connection, used by
tests) wins, then the ``sqlalchemy.url`` option, then Settings.DATABASE_URL.
Settings is imported lazily so tests never need the real required env vars.
"""
from __future__ import annotations

from logging.config import fileConfig

from alembic import context

from app.db.session import Base, create_db_engine

config = context.config
if config.config_file_name is not None and config.attributes.get("connection") is None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Model modules must be imported here so Base.metadata is populated (tasks 5.3+).
from app.models import document as _document  # noqa: E402,F401
from app.models import processing_job as _processing_job  # noqa: E402,F401
from app.models import audit_log as _audit_log  # noqa: E402,F401
from app.models import ocr_result as _ocr_result  # noqa: E402,F401
from app.models import extraction_record as _extraction_record  # noqa: E402,F401
from app.models import validation_result as _validation_result  # noqa: E402,F401
from app.models import review_record as _review_record  # noqa: E402,F401
from app.models import document_chunk as _document_chunk  # noqa: E402,F401
from app.models import chat as _chat  # noqa: E402,F401

target_metadata = Base.metadata


def _url_and_timeout() -> tuple[str, int]:
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url, 5000
    from app.config import get_settings

    s = get_settings()
    return s.DATABASE_URL, s.SQLITE_BUSY_TIMEOUT_MS


def _configure(**kw) -> None:  # noqa: ANN003
    context.configure(target_metadata=target_metadata, render_as_batch=True, **kw)


def run_migrations_offline() -> None:
    url, _ = _url_and_timeout()
    _configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
        return
    url, timeout = _url_and_timeout()
    engine = create_db_engine(url, timeout)
    try:
        with engine.connect() as conn:
            _configure(connection=conn)
            with context.begin_transaction():
                context.run_migrations()
            conn.commit()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
