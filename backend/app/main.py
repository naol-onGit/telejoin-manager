"""FastAPI application factory for the local TeleJoin Manager backend.

Startup order:
  1. Create runtime directories under the data directory.
  2. Configure rotating JSON logging with token redaction.
  3. Back up an existing database if migrations are pending, then migrate.
  4. Create the async SQLite engine and session factory.
  5. Serve the loopback-only API until shutdown is requested.

No interactive API docs or public endpoints are exposed.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import __version__
from app.api.routes import api_router
from app.config import Settings
from app.database import checkpoint_database, create_database_engine, create_session_factory
from app.logging_config import configure_logging, reset_logging
from app.middleware import RequestBodyLimitMiddleware
from app.services.collected_link_service import CollectedLinkService
from app.services.migration_service import run_migrations
from app.services.queue_service import QueueService
from app.services.settings_service import SettingsService
from app.services.telegram_auth_service import ClientFactory, TelegramAuthService
from app.workers.queue_worker import Clock, QueueWorker

ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

QueueWorkerFactory = Callable[[QueueService, TelegramAuthService], QueueWorker]


def create_app(
    settings: Settings | None = None,
    *,
    telegram_client_factory: ClientFactory | None = None,
    queue_clock: Clock | None = None,
    queue_worker_factory: QueueWorkerFactory | None = None,
) -> FastAPI:
    """Create the FastAPI application.

    When ``settings`` is omitted, settings are loaded from ``TELEJOIN_*``
    environment variables during startup. ``telegram_client_factory``,
    ``queue_clock``, and ``queue_worker_factory`` exist only so tests can
    supply fakes.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved_settings = settings or Settings()
        resolved_settings.ensure_directories()
        logger = configure_logging(
            resolved_settings.logs_dir,
            resolved_settings.log_level,
            secrets=[resolved_settings.token.get_secret_value()],
        )
        # Telethon logs connection details at INFO. Keep its logger quiet so
        # no protocol or session material can reach the application log.
        logging.getLogger("telethon").setLevel(logging.WARNING)

        app.state.settings = resolved_settings
        app.state.engine = None
        app.state.session_factory = None
        app.state.telegram_auth = None
        app.state.collected_link_service = None
        app.state.queue_service = None
        app.state.queue_worker = None
        app.state.settings_service = None
        app.state.schema_revision = None
        app.state.started_at = time.monotonic()
        app.state.shutdown_event = asyncio.Event()

        logger.info(
            "Backend starting (version=%s, data_dir=%s)",
            __version__,
            resolved_settings.data_dir,
        )

        try:
            migration = await asyncio.to_thread(
                run_migrations,
                resolved_settings.database_path,
                resolved_settings.backups_dir,
                keep_backups=resolved_settings.backup_keep,
                data_dir=resolved_settings.data_dir,
            )
            logger.info(
                "Database ready (revision=%s, migrated=%s, backup=%s)",
                migration.current_revision,
                migration.migrated,
                migration.backup_path.name if migration.backup_path else "none",
            )

            engine: AsyncEngine = create_database_engine(resolved_settings.database_path)
            session_factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
            app.state.engine = engine
            app.state.session_factory = session_factory
            app.state.schema_revision = migration.current_revision
            telegram_auth = TelegramAuthService(
                resolved_settings,
                session_factory,
                client_factory=telegram_client_factory,
            )
            app.state.telegram_auth = telegram_auth
            collected_link_service = CollectedLinkService(
                resolved_settings,
                session_factory,
                telegram_auth=telegram_auth,
            )
            app.state.collected_link_service = collected_link_service
            queue_service = QueueService(resolved_settings, session_factory)
            await queue_service.recover_interrupted()
            app.state.settings_service = SettingsService(session_factory)
            if queue_worker_factory is not None:
                queue_worker = queue_worker_factory(queue_service, telegram_auth)
            else:
                queue_worker = QueueWorker(queue_service, telegram_auth, now=queue_clock)
            app.state.queue_service = queue_service
            app.state.queue_worker = queue_worker
            queue_worker.start()
            yield
        except Exception:
            logger.exception("Backend startup failed")
            raise
        finally:
            queue_worker = getattr(app.state, "queue_worker", None)
            if queue_worker is not None:
                try:
                    await queue_worker.shutdown()
                except Exception:
                    logger.warning("Queue worker shutdown failed")
            queue_service = getattr(app.state, "queue_service", None)
            if queue_service is not None:
                try:
                    await queue_service.shutdown()
                except Exception:
                    logger.warning("Queue shutdown failed")
            telegram_auth = getattr(app.state, "telegram_auth", None)
            if telegram_auth is not None:
                try:
                    await telegram_auth.shutdown()
                except Exception:
                    logger.warning("Telegram client shutdown failed")
            engine = getattr(app.state, "engine", None)
            if engine is not None:
                try:
                    await checkpoint_database(engine)
                except Exception:
                    logger.warning("SQLite checkpoint failed during shutdown")
                await engine.dispose()
            logger.info("Backend stopped")
            reset_logging()

    app = FastAPI(
        title="TeleJoin Manager Backend",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    # Safe defaults until lifespan startup fills these in. Requests that arrive
    # before startup completes receive 503 instead of an internal error.
    app.state.settings = settings
    app.state.engine = None
    app.state.session_factory = None
    app.state.telegram_auth = None
    app.state.collected_link_service = None
    app.state.queue_service = None
    app.state.queue_worker = None
    app.state.settings_service = None
    app.state.schema_revision = None
    app.state.started_at = time.monotonic()
    app.state.shutdown_event = None

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.add_middleware(RequestBodyLimitMiddleware)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
        )
        response.headers.setdefault(
            "Permissions-Policy",
            "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), "
            "microphone=(), payment=(), usb=()",
        )
        return response

    app.include_router(api_router)
    return app
