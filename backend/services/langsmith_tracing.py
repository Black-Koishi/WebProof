"""LangSmith 可观测性配置、脱敏与运行上下文。"""
from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, fields, is_dataclass
from typing import Iterator

from dotenv import load_dotenv
from langsmith import Client, tracing_context
from pydantic import BaseModel


load_dotenv()

logger = logging.getLogger(__name__)

_TRUE_VALUES = {"1", "true", "yes", "on"}
_SENSITIVE_KEYS = {
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "cookies",
    "password",
    "secret",
    "token",
}
_IMAGE_KEYS = {"image", "image_url", "initial_screenshot"}
_DATA_IMAGE_PREFIX = "data:image/"
_LIKELY_BASE64 = re.compile(r"^[A-Za-z0-9+/=\r\n]+$")


@dataclass(frozen=True)
class LangSmithTracingConfig:
    """LangSmith Trace 的运行时配置。"""

    enabled: bool
    api_key: str
    project: str
    endpoint: str
    workspace_id: str
    sampling_rate: float
    hide_inputs: bool
    hide_outputs: bool
    hide_metadata: bool


def _truthy(value: str | None) -> bool:
    """把环境变量中常见的布尔真值转换为 Python 布尔值。

    Args:
        value: 环境变量原始文本。

    Returns:
        文本是否表示启用。
    """
    return (value or "").strip().casefold() in _TRUE_VALUES


def _sampling_rate(value: str | None) -> float:
    """解析并限制 LangSmith Trace 采样率到 0 至 1。

    Args:
        value: 采样率环境变量原始文本。

    Returns:
        合法的采样率；非法值回退为 1。
    """
    try:
        return min(1.0, max(0.0, float(value or "1")))
    except (TypeError, ValueError):
        return 1.0


def get_langsmith_config() -> LangSmithTracingConfig:
    """从官方 LangSmith 环境变量读取当前 Trace 配置。

    Returns:
        包含开关、项目、端点和采样率的配置。
    """
    api_key = os.getenv("LANGSMITH_API_KEY", "").strip()
    requested = _truthy(os.getenv("LANGSMITH_TRACING"))
    return LangSmithTracingConfig(
        enabled=bool(requested and api_key),
        api_key=api_key,
        project=os.getenv("LANGSMITH_PROJECT", "web-test-agent").strip()
        or "web-test-agent",
        endpoint=os.getenv("LANGSMITH_ENDPOINT", "").strip(),
        workspace_id=os.getenv("LANGSMITH_WORKSPACE_ID", "").strip(),
        sampling_rate=_sampling_rate(os.getenv("LANGSMITH_TRACING_SAMPLING_RATE")),
        hide_inputs=_truthy(os.getenv("LANGSMITH_HIDE_INPUTS")),
        hide_outputs=_truthy(os.getenv("LANGSMITH_HIDE_OUTPUTS")),
        hide_metadata=_truthy(os.getenv("LANGSMITH_HIDE_METADATA")),
    )


def _looks_like_image_payload(value: str) -> bool:
    """判断字符串是否为应从 Trace 中移除的图片或超长 Base64 数据。

    Args:
        value: 待检查的字符串。

    Returns:
        字符串是否像图片数据。
    """
    stripped = value.strip()
    if stripped.casefold().startswith(_DATA_IMAGE_PREFIX):
        return True
    return len(stripped) > 4096 and bool(_LIKELY_BASE64.fullmatch(stripped))


def _sanitize_value(value, *, key: str = "", depth: int = 0):
    """递归脱敏 Trace 值，同时保留排查决策问题所需的文本与状态。

    Args:
        value: 待脱敏的任意 Trace 值。
        key: 该值在父对象中的字段名。
        depth: 当前递归深度。

    Returns:
        不包含高风险密钥或图片载荷的新值。
    """
    normalized_key = key.casefold()
    if normalized_key in _SENSITIVE_KEYS or any(
        token in normalized_key for token in ("api_key", "password", "secret")
    ):
        return "[REDACTED]"
    if depth >= 12:
        return "[MAX_DEPTH]"
    if isinstance(value, BaseModel):
        return _sanitize_value(value.model_dump(mode="json"), key=key, depth=depth + 1)
    if is_dataclass(value) and not isinstance(value, type):
        return {
            item.name: _sanitize_value(
                getattr(value, item.name), key=item.name, depth=depth + 1,
            )
            for item in fields(value)
        }
    if isinstance(value, Mapping):
        return {
            str(item_key): _sanitize_value(item_value, key=str(item_key), depth=depth + 1)
            for item_key, item_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(item, key=key, depth=depth + 1) for item in value]
    if isinstance(value, str):
        if normalized_key in _IMAGE_KEYS or _looks_like_image_payload(value):
            return f"[IMAGE_DATA_OMITTED length={len(value)}]"
        return value
    return value


def sanitize_trace_payload(payload: dict) -> dict:
    """复制并脱敏 LangSmith 即将上传的输入、输出或元数据。

    Args:
        payload: LangSmith Client 提供的 Trace 字典。

    Returns:
        可安全上传且不修改原对象的脱敏字典。
    """
    sanitized = _sanitize_value(payload)
    return sanitized if isinstance(sanitized, dict) else {}


def _build_client(config: LangSmithTracingConfig) -> Client:
    """创建带脱敏和采样策略的 LangSmith Client。

    Args:
        config: 当前 LangSmith Trace 配置。

    Returns:
        不上传图片载荷和高风险密钥的客户端。
    """
    return Client(
        api_url=config.endpoint or None,
        api_key=config.api_key,
        workspace_id=config.workspace_id or None,
        tracing_sampling_rate=config.sampling_rate,
        hide_inputs=True if config.hide_inputs else sanitize_trace_payload,
        hide_outputs=True if config.hide_outputs else sanitize_trace_payload,
        hide_metadata=True if config.hide_metadata else sanitize_trace_payload,
    )


@contextmanager
def langsmith_trace_context(
    *,
    metadata: dict | None = None,
    tags: list[str] | None = None,
) -> Iterator[None]:
    """在启用时建立 LangSmith Trace 上下文，关闭或配置失败时不影响测试执行。

    Args:
        metadata: 用于关联本地执行的非敏感元数据。
        tags: 用于在 LangSmith 中筛选 Trace 的标签。

    Yields:
        被跟踪或直接透传的执行上下文。
    """
    config = get_langsmith_config()
    if not config.enabled:
        # 显式覆盖全局环境开关：密钥缺失时不允许自动 Tracer 绕过脱敏客户端。
        with tracing_context(enabled=False):
            yield
        return
    try:
        client = _build_client(config)
        trace_scope = tracing_context(
            enabled=True,
            client=client,
            project_name=config.project,
            tags=["web-test-agent", *(tags or [])],
            metadata=sanitize_trace_payload(metadata or {}),
        )
        trace_scope.__enter__()
    except Exception as exc:
        logger.warning("LangSmith Trace 初始化失败，本次执行继续不上报：%s", exc)
        with tracing_context(enabled=False):
            yield
        return
    try:
        yield
    except BaseException as exc:
        try:
            trace_scope.__exit__(type(exc), exc, exc.__traceback__)
        except Exception as trace_exc:
            logger.warning("LangSmith Trace 收尾失败，保留原执行异常：%s", trace_exc)
        raise
    else:
        try:
            trace_scope.__exit__(None, None, None)
        except Exception as exc:
            logger.warning("LangSmith Trace 收尾失败，不影响本次执行结果：%s", exc)
