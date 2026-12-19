"""Safe automatic database upgrade on server start.

A Postgres advisory lock makes sure only one server instance runs the upgrade
at a time, even if several start together."""
import os

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.core.db import engine
from app.core.logging import log

_LOCK_ID = 727_201_901  # any fixed number unique to MarketMind
_done = False


def upgrade_database() -> None:
    global _done
    if _done:
        return
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    cfg = Config(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "alembic"))
    cfg.attributes["skip_logging_config"] = True
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _LOCK_ID})
        try:
            command.upgrade(cfg, "head")
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK_ID})
            conn.commit()
    _done = True
    log.info("database upgraded to latest version")
