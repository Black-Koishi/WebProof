"""模型设置的 SQLite 持久化操作。"""
from __future__ import annotations

from typing import Optional

from backend.infra import db


def get_model_setting(kind: str) -> Optional[dict]:
    row = db.query(lambda conn: conn.execute(
        "SELECT * FROM model_settings WHERE kind = ?", (kind,)
    ).fetchone())
    return dict(row) if row is not None else None


def save_model_setting(
    *,
    kind: str,
    enabled: bool,
    model_name: str,
    base_url: str,
    api_key: str,
    protocol: str,
    connection_status: str,
    last_tested_at: str | None,
    updated_at: str,
) -> None:
    db.write(lambda conn: conn.execute(
        "INSERT INTO model_settings "
        "(kind, enabled, model_name, base_url, api_key, protocol, connection_status, last_error, "
        "last_tested_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?) "
        "ON CONFLICT(kind) DO UPDATE SET enabled=excluded.enabled, "
        "model_name=excluded.model_name, base_url=excluded.base_url, api_key=excluded.api_key, "
        "protocol=excluded.protocol, connection_status=excluded.connection_status, last_error='', "
        "last_tested_at=excluded.last_tested_at, updated_at=excluded.updated_at",
        (
            kind,
            int(enabled),
            model_name,
            base_url,
            api_key,
            protocol,
            connection_status,
            last_tested_at,
            updated_at,
        ),
    ))
