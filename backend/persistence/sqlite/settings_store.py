"""模型设置的 SQLite 持久化操作。"""
from __future__ import annotations

from typing import Optional

from backend.persistence.sqlite import database

# ── 模型配置持久化 ──────────────────────────────────

def get_model_setting(kind: str) -> Optional[dict]:
    """读取指定用途的完整服务端模型配置。

    Args:
        kind: 配置、校验或模型能力的类型。

    Returns:
        查询到的结构化数据；不存在时返回 `None`。
    """
    row = database.query(lambda conn: conn.execute(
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
    """新增或覆盖模型配置；密钥始终只在服务端数据库保存。

    Args:
        kind: 配置、校验或模型能力的类型。
        enabled: 是否启用该模型能力。
        model_name: 模型服务中的模型名称。
        base_url: 项目对应的网站基础地址。
        api_key: 调用模型服务使用的密钥。
        protocol: 模型服务采用的接口协议。
        connection_status: 模型服务最近一次连接状态。
        last_tested_at: 模型连接最近一次测试时间。
        updated_at: 记录更新时间。

    Returns:
        无返回值。
    """
    database.write(lambda conn: conn.execute(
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
