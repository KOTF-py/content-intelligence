"""Async PostgreSQL session management via SQLAlchemy and Alembic."""

import asyncio
import logging
from pathlib import Path

from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from alembic import command
from config import settings

logger = logging.getLogger(__name__)


def database_engine_options() -> dict:
    return {
        "echo": settings.db_echo,
        "pool_pre_ping": True,
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout,
        "pool_recycle": settings.db_pool_recycle,
    }


engine = create_async_engine(settings.database_url, **database_engine_options())
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def to_sync_database_url(database_url: str) -> str:
    if database_url.startswith("postgresql+asyncpg://"):
        return database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    return database_url


def get_alembic_config() -> Config:
    project_root = Path(__file__).resolve().parent.parent
    alembic_config = Config(str(project_root / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(project_root / "alembic"))
    alembic_config.set_main_option("sqlalchemy.url", to_sync_database_url(settings.database_url))
    return alembic_config


_MIGRATION_ADVISORY_LOCK_ID = 73291


def run_migrations() -> None:
    command.upgrade(get_alembic_config(), "head")


async def init_db():
    """Run Alembic migrations with advisory lock to prevent races in multi-replica deployments."""
    async with engine.begin() as conn:
        await conn.execute(text("SELECT pg_advisory_lock(:lock_id)"), {"lock_id": _MIGRATION_ADVISORY_LOCK_ID})
        try:
            logger.info("Acquired migration advisory lock, running Alembic upgrade...")
            await asyncio.to_thread(run_migrations)
            logger.info("Alembic migration complete.")
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:lock_id)"), {"lock_id": _MIGRATION_ADVISORY_LOCK_ID})


async def get_db() -> AsyncSession:  # type: ignore[misc]
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
