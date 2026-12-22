"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Header, HTTPException, Request, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.security_service import TOKEN_HEADER_NAME, tokens_match


async def require_local_token(
    request: Request,
    provided_token: Annotated[str | None, Header(alias=TOKEN_HEADER_NAME)] = None,
) -> None:
    """Reject any request that does not carry the per-launch backend token."""

    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Backend is not ready",
        )

    expected_token = settings.token.get_secret_value()
    if not tokens_match(expected_token, provided_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Token"},
        )


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield one database session per request."""

    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not ready",
        )

    session: AsyncSession = session_factory()
    try:
        yield session
    except SQLAlchemyError:
        await session.rollback()
        raise
    finally:
        await session.close()
