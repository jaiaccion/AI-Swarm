"""Run Alembic programmatically at startup (safe for concurrent starts via a Postgres advisory lock).

- empty DB                                  -> upgrade head
- legacy DB (tables, no alembic_version)    -> stamp 0001_baseline, then upgrade head
- versioned DB                              -> upgrade head
"""
import asyncio
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.db.base import engine

log = logging.getLogger("migrate")
BACKEND_DIR = Path(__file__).resolve().parents[2]
BASELINE = "0001_baseline"
_LOCK = 7313


def _cfg() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return cfg


def _upgrade(stamp_baseline: bool) -> None:
    cfg = _cfg()
    if stamp_baseline:
        command.stamp(cfg, BASELINE)
    command.upgrade(cfg, "head")


async def upgrade_to_head() -> None:
    # Session-level advisory lock on a dedicated connection serialises concurrent starts.
    async with engine.connect() as lock_conn:
        await lock_conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _LOCK})
        try:
            has = (await lock_conn.execute(text(
                "SELECT to_regclass('public.alembic_version') IS NOT NULL, to_regclass('public.agents') IS NOT NULL"))).one()
            legacy = (not has[0]) and has[1]
            if legacy:
                log.info("existing schema without alembic_version: stamping %s", BASELINE)
            await asyncio.to_thread(_upgrade, legacy)
        finally:
            await lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK})
            await lock_conn.commit()
