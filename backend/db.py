# -*- coding: utf-8 -*-
"""TradeFlow 6.0 PostgreSQL 16 + SQLAlchemy 2.0 引擎与会话管理。"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PG_URL = "postgresql+psycopg://tradeflow:tradeflow_dev_2026@127.0.0.1:5432/tradeflow"


def _load_env_url() -> str:
    if os.environ.get("DATABASE_URL"):
        return os.environ["DATABASE_URL"].strip()
    env_file = ROOT / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and line.startswith("DATABASE_URL="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return DEFAULT_PG_URL


def resolve_database_url(db_hint: Path | str | None = None) -> str:
    """支持默认 PostgreSQL 16，同时允许测试/单机显式传入独立库 URL 或临时 SQLite 路径。"""
    if isinstance(db_hint, str) and ("://" in db_hint):
        return db_hint
    if isinstance(db_hint, Path) and db_hint.name != "workbench.db":
        return f"sqlite:///{db_hint.as_posix()}"
    return _load_env_url()


class Base(DeclarativeBase):
    pass


_ENGINE_CACHE: dict[str, Engine] = {}
_INIT_DONE: set[str] = set()


def get_engine(db_hint: Path | str | None = None) -> Engine:
    url = resolve_database_url(db_hint)
    eng = _ENGINE_CACHE.get(url)
    if eng is None:
        kwargs = {"pool_pre_ping": True, "future": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False, "timeout": 15}
        elif url.startswith("postgresql"):
            # 数据库不可达时快速失败：默认会一直等到操作系统 TCP 超时（本机实测约 130 秒）
            kwargs["connect_args"] = {"connect_timeout": 5}
        eng = create_engine(url, **kwargs)
        if url.startswith("sqlite"):
            @event.listens_for(eng, "connect")
            def _set_sqlite_pragma(dbapi_conn, _record):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA busy_timeout=5000")
                cur.execute("PRAGMA foreign_keys=ON")
                cur.close()
        _ENGINE_CACHE[url] = eng
    if url not in _INIT_DONE:
        import backend.models  # noqa: F401
        Base.metadata.create_all(bind=eng)
        _INIT_DONE.add(url)
    return eng


@contextmanager
def get_session(db_hint: Path | str | None = None) -> Iterator[Session]:
    eng = get_engine(db_hint)
    SessionLocal = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    with SessionLocal() as sess:
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise


def db_ping(db_hint: Path | str | None = None) -> str:
    """Cheap liveness probe for /api/health: returns the dialect name, raises if the DB is unreachable."""
    eng = get_engine(db_hint)
    with eng.connect() as conn:
        conn.execute(text("SELECT 1"))
    return eng.dialect.name


def db_health_info(db_hint: Path | str | None = None) -> dict[str, str]:
    eng = get_engine(db_hint)
    dialect = eng.dialect.name
    ver = ""
    with eng.connect() as conn:
        if dialect == "postgresql":
            ver = str(conn.execute(text("SELECT version()")).scalar() or "").split(",")[0]
        else:
            ver = f"SQLite {conn.execute(text('SELECT sqlite_version()')).scalar()}"
    return {"dialect": dialect, "version": ver}
