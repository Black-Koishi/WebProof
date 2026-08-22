"""旧数据库入口的兼容门面。

新持久化代码位于 backend.persistence.sqlite；现有调用仍可通过本 Module
使用 init_db/write/query，并继续支持测试临时替换 DB_PATH。
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from backend.persistence.sqlite.database import SQLiteDatabase

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("WEB_TEST_AGENT_DB", str(ROOT / "web_test_agent.db")))

_write_lock = threading.Lock()


def current_database() -> SQLiteDatabase:
    """返回绑定当前 DB_PATH 的 Adapter；DB_PATH 兼容旧测试动态替换。"""
    return SQLiteDatabase(DB_PATH, write_lock=_write_lock)


def get_db_connection():
    return current_database().connect()


def init_db() -> None:
    current_database().initialize()


def write(fn, *args, **kwargs):
    return current_database().write(fn, *args, **kwargs)


def query(fn, *args, **kwargs):
    return current_database().query(fn, *args, **kwargs)
