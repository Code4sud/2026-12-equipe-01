"""Database availability probe.

Returns `False` while the PostgreSQL layer is not wired (next step):
`/health` reflects it honestly instead of pretending.
"""
from __future__ import annotations

import os

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine

_engine = None


def _get_engine():
    global _engine
    if _engine is None:
        url = os.getenv("DATABASE_URL")
        if not url:
            return None
        _engine = create_async_engine(url, pool_pre_ping=True)
    return _engine


def check_database() -> bool:
    """Try a `SELECT 1`. Any error returns `False`."""
    engine = _get_engine()
    if engine is None:
        return False
    try:
        import asyncio

        async def _ping() -> bool:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True

        return asyncio.run(_ping())
    except (SQLAlchemyError, OSError, RuntimeError):
        return False
