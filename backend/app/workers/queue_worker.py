"""Single in-process sequential queue worker.

One asyncio task drains the persistent queue one invitation at a time using a
single Telethon client created from the encrypted session. Pause and stop are
cooperative: an in-flight Telegram call is allowed to finish and its result is
saved before the worker stops before the next item. Start/resume/retry only
wake the worker; the queue service decides what is due.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from app.models.enums import LinkType
from app.services.queue_service import QueueService, WorkerClaim
from app.services.session_crypto import SecretStorageError
from app.services.telegram_auth_service import TelegramAuthError, TelegramAuthService
from app.telegram.join_engine import (
    FATAL_AUTH_CODES,
    JoinOutcome,
    join_private_invite,
    join_public_link,
    map_exception,
)

logger = logging.getLogger("telejoin.worker")

MAX_WAIT_SECONDS = 30.0
SHUTDOWN_TIMEOUT_SECONDS = 45.0
Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class QueueWorker:
    """Drains a running queue sequentially through the local backend."""

    def __init__(
        self,
        queue_service: QueueService,
        telegram_auth: TelegramAuthService,
        *,
        now: Clock | None = None,
        wait_cap_seconds: float = MAX_WAIT_SECONDS,
        shutdown_timeout: float = SHUTDOWN_TIMEOUT_SECONDS,
    ) -> None:
        self._queue_service = queue_service
        self._telegram_auth = telegram_auth
        self._now = now or _utcnow
        self._wait_cap = max(0.01, float(wait_cap_seconds))
        self._shutdown_timeout = max(1.0, float(shutdown_timeout))
        self._wake = asyncio.Event()
        self._stopping = False
        self._task: asyncio.Task[None] | None = None
        self._client: Any | None = None
        self._client_account_id: int | None = None

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stopping = False
        self._wake.clear()
        self._task = asyncio.create_task(self._run(), name="telejoin-queue-worker")

    def notify(self) -> None:
        """Wake the worker after a queue transition or new work arrives."""

        self._wake.set()

    async def shutdown(self, timeout: float | None = None) -> None:
        """Stop the loop, let an active call settle, and disconnect."""

        self._stopping = True
        self._wake.set()
        task = self._task
        if task is not None:
            limit = self._shutdown_timeout if timeout is None else max(0.01, float(timeout))
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=limit)
            except asyncio.TimeoutError:
                logger.warning("Queue worker did not stop in time; cancelling active work")
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning(
                    "Queue worker stopped with an error (%s)",
                    type(error).__name__,
                )
            finally:
                self._task = None
        await self._disconnect_client()

    async def _run(self) -> None:
        try:
            while not self._stopping:
                try:
                    step = await self._queue_service.worker_next(now=self._now())
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    logger.error(
                        "Queue worker could not read queue state (%s)",
                        type(error).__name__,
                    )
                    await self._wait(1.0)
                    continue

                if self._stopping:
                    if step.kind == "process" and step.claim is not None:
                        try:
                            await self._queue_service.release_claim(
                                step.claim,
                                now=self._now(),
                            )
                        except Exception as error:
                            logger.warning(
                                "Queue worker could not release an unstarted claim (%s)",
                                type(error).__name__,
                            )
                    break
                if step.kind == "idle":
                    await self._disconnect_client()
                    await self._wait(None)
                elif step.kind == "complete":
                    await self._disconnect_client()
                elif step.kind == "wait":
                    await self._wait(step.wait_seconds)
                elif step.kind == "continue":
                    continue
                elif step.kind == "process" and step.claim is not None:
                    await self._process(step.claim)
                else:
                    await self._wait(0.5)
        except asyncio.CancelledError:
            raise
        finally:
            await self._disconnect_client()

    async def _wait(self, seconds: float | None) -> None:
        if self._stopping:
            return
        if seconds is None:
            await self._wake.wait()
            self._wake.clear()
            return
        delay = max(0.01, min(float(seconds), self._wait_cap))
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass
        self._wake.clear()

    async def _process(self, claim: WorkerClaim) -> None:
        try:
            client = await self._ensure_client(claim.account_id)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            outcome = self._connection_failure(error)
            logger.warning(
                "Queue worker could not open a Telegram client (%s)",
                outcome.error_code or "connection_error",
            )
            result = await self._queue_service.worker_record_outcome(
                claim,
                outcome,
                now=self._now(),
                complete_queue=not self._stopping,
                pause_queue=True,
            )
            if result.recorded and self._should_invalidate(error, outcome):
                await self._invalidate_account(claim.account_id)
            return

        try:
            if claim.link_type == LinkType.PUBLIC_USERNAME.value:
                outcome = await join_public_link(
                    client,
                    claim.public_username or "",
                    now=self._now(),
                )
            else:
                outcome = await join_private_invite(
                    client,
                    claim.invite_url or "",
                    now=self._now(),
                )
        except asyncio.CancelledError:
            raise
        except Exception as error:
            outcome = map_exception(error)

        result = await self._queue_service.worker_record_outcome(
            claim,
            outcome,
            now=self._now(),
            complete_queue=not self._stopping,
        )
        if result.recorded and result.fatal_auth:
            await self._invalidate_account(claim.account_id)

    async def _ensure_client(self, account_id: int | None) -> Any:
        if self._client is not None and self._client_account_id == account_id:
            return self._client
        if self._client is not None:
            await self._disconnect_client()
        client = await self._telegram_auth.open_background_client(account_id)
        self._client = client
        self._client_account_id = account_id
        return client

    async def _disconnect_client(self) -> None:
        client = self._client
        self._client = None
        self._client_account_id = None
        if client is None:
            return
        try:
            await client.disconnect()
        except Exception as error:
            logger.warning(
                "Queue worker could not disconnect Telegram client (%s)",
                type(error).__name__,
            )

    @staticmethod
    def _connection_failure(error: BaseException) -> JoinOutcome:
        if isinstance(error, SecretStorageError):
            return JoinOutcome(
                status="failed",
                error_code="storage_error",
                error_message=(
                    "The encrypted Telegram session could not be read. Sign in again."
                ),
            )
        if isinstance(error, TelegramAuthError):
            code = error.code or "telegram_not_connected"
            return JoinOutcome(
                status="failed",
                error_code=code,
                error_message=error.message,
                fatal_auth=code in FATAL_AUTH_CODES,
            )
        mapped = map_exception(error)
        return mapped

    @staticmethod
    def _should_invalidate(error: BaseException, outcome: JoinOutcome) -> bool:
        if outcome.fatal_auth:
            return True
        if isinstance(error, SecretStorageError):
            return True
        if isinstance(error, TelegramAuthError):
            return error.code in FATAL_AUTH_CODES or error.code in {
                "not_connected",
                "credentials_missing",
                "storage_error",
            }
        return False

    async def _invalidate_account(self, account_id: int | None) -> None:
        try:
            await self._telegram_auth.mark_unauthorized(account_id)
        except Exception as error:
            logger.warning(
                "Could not mark Telegram account unauthorized (%s)",
                type(error).__name__,
            )
