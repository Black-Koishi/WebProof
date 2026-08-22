"""SQLite 连接和事务所有权。"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Callable, TypeVar

from backend.persistence.sqlite.schema import migrate

T = TypeVar("T")

ROOT = Path(__file__).resolve().parents[3]
_database_path = Path(os.getenv("WEB_TEST_AGENT_DB", str(ROOT / "web_test_agent.db")))
_write_lock = threading.Lock()


class SQLiteDatabase:
    """单文件 SQLite Adapter；写事务在进程内串行化。"""

    def __init__(self, path: str | Path, write_lock: threading.Lock | None = None):
        """绑定数据库路径，并允许注入共享写锁。"""
        self.path = Path(path)
        self._write_lock = write_lock or threading.Lock()

    def connect(self) -> sqlite3.Connection:
        """创建启用字典式行访问的短生命周期连接。"""
        connection = sqlite3.connect(str(self.path), timeout=30)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        """在写锁保护下执行幂等增量迁移。"""
        with self._write_lock:
            with closing(self.connect()) as connection:
                migrate(connection)
                connection.commit()

    def write(self, operation: Callable[..., T], *args, **kwargs) -> T:
        """串行执行写操作，并负责提交或异常回滚。"""
        with self._write_lock:
            with closing(self.connect()) as connection:
                result = operation(connection, *args, **kwargs)
                connection.commit()
                return result

    def query(self, operation: Callable[..., T], *args, **kwargs) -> T:
        """使用独立只读连接执行查询回调。"""
        with closing(self.connect()) as connection:
            return operation(connection, *args, **kwargs)


# ── 进程默认数据库 ──────────────────────────────────

def configure_database(path: str | Path) -> None:
    """切换进程默认数据库；主要用于隔离集成测试。"""
    global _database_path
    _database_path = Path(path)


def current_database() -> SQLiteDatabase:
    """返回绑定当前默认路径和共享写锁的 SQLite Adapter。"""
    return SQLiteDatabase(_database_path, write_lock=_write_lock)


def connect() -> sqlite3.Connection:
    """创建由调用方负责关闭的原始数据库连接。"""
    return current_database().connect()


def initialize() -> None:
    """初始化并迁移进程默认数据库。"""
    current_database().initialize()


def write(operation: Callable[..., T], *args, **kwargs) -> T:
    """在进程默认数据库上执行串行写事务。"""
    return current_database().write(operation, *args, **kwargs)


def query(operation: Callable[..., T], *args, **kwargs) -> T:
    """在进程默认数据库上执行读取。"""
    return current_database().query(operation, *args, **kwargs)
