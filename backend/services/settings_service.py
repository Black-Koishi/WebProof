"""本地模型设置：数据库优先，环境变量兼容回退。"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from typing import Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from dotenv import load_dotenv

from backend.domain.contracts import Action
from backend.infra import db
from backend.reasoning.model_calls import clear_structured_output_cache, invoke_structured

load_dotenv()


KINDS = {"agent", "vision"}
_verified_configs: dict[str, str] = {}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _env_config(kind: str) -> dict:
    prefix = "LLM" if kind == "agent" else "VISION"
    base_url = os.getenv(f"{prefix}_BASE_URL", "")
    return {
        "kind": kind,
        "enabled": True if kind == "agent" else bool(os.getenv("VISION_MODEL")),
        "model_name": os.getenv(f"{prefix}_MODEL", ""),
        "base_url": base_url,
        "api_key": os.getenv(f"{prefix}_API_KEY", ""),
        "protocol": "anthropic" if _is_anthropic(base_url) else "openai",
        "connection_status": "configured" if os.getenv(f"{prefix}_API_KEY") else "untested",
        "last_error": "",
        "last_tested_at": None,
        "source": "environment",
    }


def _db_config(kind: str) -> Optional[dict]:
    row = db.query(lambda conn: conn.execute(
        "SELECT * FROM model_settings WHERE kind = ?", (kind,)
    ).fetchone())
    if row is None:
        return None
    out = dict(row)
    out["enabled"] = bool(out["enabled"])
    out["source"] = "database"
    return out


def get_effective_config(kind: str) -> dict:
    """返回运行时配置（含密钥，仅供后端内部使用）。"""
    if kind not in KINDS:
        raise ValueError(f"unknown model kind: {kind}")
    return _db_config(kind) or _env_config(kind)


def _public_config(config: dict) -> dict:
    key = config.get("api_key") or ""
    return {
        "kind": config["kind"],
        "enabled": bool(config.get("enabled")),
        "model_name": config.get("model_name") or "",
        "base_url": config.get("base_url") or "",
        "protocol": config.get("protocol", "openai"),
        "api_key_configured": bool(key),
        "api_key_hint": f"••••{key[-4:]}" if key else "",
        "connection_status": config.get("connection_status") or "untested",
        "last_error": config.get("last_error") or "",
        "last_tested_at": config.get("last_tested_at"),
        "source": config.get("source", "database"),
    }


def list_public_settings() -> dict:
    return {
        "agent": _public_config(get_effective_config("agent")),
        "vision": _public_config(get_effective_config("vision")),
    }


def is_agent_configured() -> bool:
    cfg = get_effective_config("agent")
    return bool(cfg.get("enabled") and cfg.get("model_name") and cfg.get("api_key"))


def _digest(kind: str, enabled: bool, model_name: str, base_url: str, api_key: str,
            protocol: str = "openai") -> str:
    raw = json.dumps([kind, enabled, model_name.strip(), base_url.strip(), api_key, protocol],
                     ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _merge_candidate(kind: str, enabled: bool, model_name: str, base_url: str,
                     api_key: str = "", protocol: str = "openai") -> dict:
    current = get_effective_config(kind)
    return {
        "kind": kind,
        "enabled": enabled,
        "model_name": model_name.strip(),
        "base_url": base_url.strip(),
        "api_key": api_key or current.get("api_key", ""),
        "protocol": protocol if protocol in ("openai", "anthropic") else current.get("protocol", "openai"),
    }


def _friendly_error(exc: Exception) -> str:
    text = str(exc)
    low = text.lower()
    if "401" in text or "unauthorized" in low or "invalid api key" in low:
        return "401 · API 密钥无效"
    if "403" in text or "forbidden" in low:
        return "403 · 当前密钥无访问权限"
    if "timeout" in low or "timed out" in low:
        return "连接超时"
    if "404" in text:
        return "404 · API 地址或模型名称不存在"
    if "response_format" in low or "structured output" in low:
        return "模型接口不支持 Agent 所需的结构化输出"
    return f"{type(exc).__name__} · {text[:160]}"


def _is_anthropic(base_url: str) -> bool:
    """按 base_url 判断是否为 Anthropic 原生接口（/v1/messages 格式，非 OpenAI 兼容）。"""
    url = (base_url or "").casefold()
    return "anthropic.com" in url or "anthropic" in url


def build_client(kind: str, *, protocol: str = "openai", model_name: str, base_url: str, api_key: str,
                 request_timeout: float = 60.0, max_retries: int = 0):
    """按协议选择客户端：protocol=anthropic（Anthropic 类接口）用 ChatAnthropic，
    否则用 ChatOpenAI（OpenAI 兼容）。

    protocol 缺失/非法时按 base_url 是否含 anthropic 兜底推断（兼容旧数据）。
    设置页显式选择「Anthropic 类」即可支持任何走 /v1/messages 格式的第三方接口。
    """
    base_url = (base_url or "").strip()
    if protocol not in ("openai", "anthropic"):
        protocol = "anthropic" if _is_anthropic(base_url) else "openai"
    if kind == "agent" and protocol == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(
            model=model_name,
            api_key=api_key,
            anthropic_api_url=base_url or None,
            request_timeout=request_timeout,
            max_retries=max_retries,
        )
    return ChatOpenAI(
        model=model_name,
        api_key=api_key,
        base_url=base_url or None,
        request_timeout=request_timeout,
        max_retries=max_retries,
    )


def test_connection(kind: str, *, enabled: bool, model_name: str, base_url: str,
                    api_key: str = "", protocol: str = "openai") -> dict:
    """测试候选配置；成功配置只在本进程中登记，供紧接着的保存请求核验。"""
    if kind not in KINDS:
        raise ValueError(f"unknown model kind: {kind}")
    candidate = _merge_candidate(kind, enabled, model_name, base_url, api_key, protocol)
    if not candidate["enabled"] and kind == "vision":
        return {"ok": True, "message": "未启用"}
    if not candidate["model_name"] or not candidate["api_key"]:
        return {"ok": False, "message": "模型名称和 API 密钥不能为空"}
    try:
        client = build_client(
            kind,
            protocol=candidate["protocol"],
            model_name=candidate["model_name"],
            base_url=candidate["base_url"],
            api_key=candidate["api_key"],
            request_timeout=30.0,
        )
        # 连接测试必须覆盖真实运行的关键能力。普通文本回复成功并不代表
        # Agent 的 Action 结构化决策可用（这正是批量任务曾全部 400 的原因）。
        clear_structured_output_cache()
        invoke_structured(client, Action, [
            SystemMessage(content="这是 Agent 模型连接测试。请严格返回一个可执行动作。"),
            HumanMessage(content=(
                "返回等待动作：action=wait，text=100，reason=连接测试。"
                "不要执行其他任务。"
            )),
        ])
        _verified_configs[kind] = _digest(**candidate)
        return {"ok": True, "message": "连接正常"}
    except Exception as exc:
        return {"ok": False, "message": _friendly_error(exc)}


def save_setting(kind: str, *, enabled: bool, model_name: str, base_url: str,
                 api_key: str = "", protocol: str = "openai") -> dict:
    if kind not in KINDS:
        raise ValueError(f"unknown model kind: {kind}")
    candidate = _merge_candidate(kind, enabled, model_name, base_url, api_key, protocol)
    if kind == "agent" and (not candidate["model_name"] or not candidate["api_key"]):
        raise ValueError("Agent 模型名称和 API 密钥不能为空")
    if kind == "vision" and enabled and (not candidate["model_name"] or not candidate["api_key"]):
        raise ValueError("启用视觉复核时，模型名称和 API 密钥不能为空")

    verified = _verified_configs.get(kind) == _digest(**candidate)
    status = "connected" if verified else ("disabled" if not enabled else "untested")
    tested_at = _now() if verified else None

    def _write(conn):
        conn.execute(
            "INSERT INTO model_settings "
            "(kind, enabled, model_name, base_url, api_key, protocol, connection_status, last_error, "
            "last_tested_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?) "
            "ON CONFLICT(kind) DO UPDATE SET enabled=excluded.enabled, "
            "model_name=excluded.model_name, base_url=excluded.base_url, api_key=excluded.api_key, "
            "protocol=excluded.protocol, connection_status=excluded.connection_status, last_error='', "
            "last_tested_at=excluded.last_tested_at, updated_at=excluded.updated_at",
            (kind, int(enabled), candidate["model_name"], candidate["base_url"],
             candidate["api_key"], candidate["protocol"], status, tested_at, _now()),
        )
    db.write(_write)
    return _public_config(get_effective_config(kind))
