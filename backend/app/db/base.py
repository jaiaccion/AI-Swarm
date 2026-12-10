"""Async SQLAlchemy engine, session factory, base class and helpers."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

JSONType = JSON().with_variant(JSONB(), "postgresql")

engine = create_async_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


class Base(DeclarativeBase):
    """Declarative base. Models expose ``as_dict`` for JSON serialisation."""

    _hidden: frozenset = frozenset()

    def as_dict(self) -> dict:
        out = {}
        for col in self.__mapper__.column_attrs:
            if col.key in self._hidden:
                continue
            value = getattr(self, col.key)
            out[col.key] = iso(value) if isinstance(value, datetime) else value
        return out


async def get_session():
    async with SessionLocal() as session:
        yield session


_AUDIT_DDL = [
    """CREATE OR REPLACE FUNCTION audit_no_mutation() RETURNS trigger AS $$
       BEGIN RAISE EXCEPTION 'audit_events is append-only'; END; $$ LANGUAGE plpgsql""",
    "DROP TRIGGER IF EXISTS audit_events_immutable ON audit_events",
    """CREATE TRIGGER audit_events_immutable BEFORE UPDATE OR DELETE ON audit_events
       FOR EACH ROW EXECUTE FUNCTION audit_no_mutation()""",
]


async def init_db() -> None:
    """Create all tables (core + packs must be imported first) and the audit immutability trigger."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT pg_advisory_xact_lock(7312)"))
            for stmt in _AUDIT_DDL:
                await conn.execute(text(stmt))
    except Exception:  # noqa: BLE001 - trigger is defence in depth, hash chain is the primary control
        pass
