"""Alembic environment (async). The URL comes from app settings; metadata = core models + every pack's models.

Convention: ONE migrations folder for the whole platform (core and packs). A pack that changes its tables adds a
revision here (`alembic revision --autogenerate -m "interview: add x"`); name the message with the pack prefix.
"""
import asyncio
import importlib
import json
from pathlib import Path

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import settings
from app.db.base import Base
import app.models  # noqa: F401  (core tables)

# Import every pack's model module so its tables are part of the metadata.
for _manifest in sorted(Path(settings.packs_dir).glob("*/pack.json")):
    _pack = json.loads(_manifest.read_text(encoding="utf-8"))
    _mod = _pack["module"].rsplit(".", 1)[0] + ".models"
    try:
        importlib.import_module(_mod)
    except ModuleNotFoundError as e:  # pack without models.py
        if e.name != _mod:
            raise

config = context.config
target_metadata = Base.metadata


def _opts() -> dict:
    return dict(target_metadata=target_metadata, compare_type=True)


def run_offline() -> None:
    context.configure(url=settings.database_url, literal_binds=True, dialect_opts={"paramstyle": "named"}, **_opts())
    with context.begin_transaction():
        context.run_migrations()


def _do_run(connection) -> None:
    context.configure(connection=connection, **_opts())
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    engine = create_async_engine(config.attributes.get("url") or settings.database_url)
    try:
        async with engine.connect() as conn:
            await conn.run_sync(_do_run)
            await conn.commit()
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    asyncio.run(run_online())
