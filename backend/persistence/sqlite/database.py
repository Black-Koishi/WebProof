"""SQLite 连接和事务所有权。"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Callable, TypeVar

from backend.persistence.sqlite.schema import migrate

T = TypeVar("T")


class SQLiteDatabase:
    """单文件 SQLite Adapter；写事务在进程内串行化。"""

    def __init__(self, path: str | Path, write_lock: threading.Lock | None = None):
        self.path = Path(path)
        self._write_lock = write_lock or threading.Lock()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=30)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        with self._write_lock:
            with closing(self.connect()) as connection:
                migrate(connection)
                connection.commit()

    def write(self, operation: Callable[..., T], *args, **kwargs) -> T:
        with self._write_lock:
            with closing(self.connect()) as connection:
                result = operation(connection, *args, **kwargs)
                connection.commit()
                return result

    def query(self, operation: Callable[..., T], *args, **kwargs) -> T:
        with closing(self.connect()) as connection:
            return operation(connection, *args, **kwargs)
