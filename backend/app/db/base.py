"""Async SQLAlchemy engine, session factory, base class and helpers."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON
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
