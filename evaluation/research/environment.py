"""Disposable business/checkpoint database; share production search-account admission."""

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def isolated_database(original: Settings):
    url = make_url(original.database_url.get_secret_value())
    name = "spyglass_research_bench_" + uuid4().hex
    admin = url.set(drivername="postgresql", database="postgres").render_as_string(False)
    with psycopg.connect(admin, autocommit=True, connect_timeout=5) as db:
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        isolated = url.set(database=name).render_as_string(False)
        subprocess.run(
            [sys.executable, "-m", "alembic", "-c", "apps/api/alembic.ini", "upgrade", "head"],
            cwd=ROOT,
            env={**os.environ, "DATABASE_URL": isolated, "APP_ENV": "test"},
            check=True,
            capture_output=True,
            timeout=60,
        )
        # Keep the shared namespace: randomizing it would bypass account-level limits.
        yield Settings(**{**original.model_dump(), "database_url": isolated, "app_env": "test"})
    finally:
        if not name.startswith("spyglass_research_bench_") or len(name) != 56:
            raise RuntimeError("invalid_benchmark_database_name")
        with psycopg.connect(admin, autocommit=True, connect_timeout=5) as db:
            db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
