"""Application factory (design 3). ``app.main:app`` is built lazily so importing this module needs no env."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, load_settings_or_exit
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.offline import apply_offline_env


def create_app(settings: Settings | None = None, stages: Any | None = None) -> FastAPI:
    """Build the app. With ``settings=None`` they come from the environment or the process exits."""
    if settings is None:
        settings = load_settings_or_exit()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        apply_offline_env(settings)  # before any torch / paddle import
        configure_logging(settings.LOG_LEVEL)
        from app import bootstrap
        from app.db.session import create_db_engine, make_session_factory

        engine = create_db_engine(settings.DATABASE_URL, settings.SQLITE_BUSY_TIMEOUT_MS)
        app.state.engine = engine
        app.state.session_factory = make_session_factory(engine)
        bootstrap.register_all(app, settings)
        try:
            yield
        finally:
            from app.bootstrap import watchdog

            watchdog.shutdown(app)
            from app.bootstrap.ocr import shutdown_ocr_engine
            from app.bootstrap.vectors import close_vector_store

            shutdown_ocr_engine()
            close_vector_store()
            engine.dispose()

    app = FastAPI(title="DocuMind AI", lifespan=lifespan)
    app.state.settings = settings
    app.state.stages = stages
    register_exception_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,  # explicit list, never "*"
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    from app.api.registry import register_routers

    register_routers(app)
    return app


def __getattr__(name: str) -> Any:
    # Lazy module-level ``app`` for ``uvicorn app.main:app``.
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
