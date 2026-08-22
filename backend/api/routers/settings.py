"""模型设置 HTTP 接口：脱敏查询、连接测试与保存。"""
from typing import Literal

from fastapi import APIRouter

from backend.api.schemas import ModelSettingIn
from backend.reasoning.llm import clear_caches
from backend.services import settings_service

router = APIRouter(prefix="/api/settings/models", tags=["settings"])

# ── 模型配置 ────────────────────────────────────────

@router.get("")
def get_model_settings() -> dict:
    """返回 Agent 与视觉模型的脱敏配置状态。

    Returns:
        处理得到的结构化数据。
    """
    return settings_service.list_public_settings()


@router.post("/{kind}/test")
def test_model_setting(kind: Literal["agent", "vision"], body: ModelSettingIn) -> dict:
    """使用候选配置验证真实结构化模型调用。

    Args:
        kind: 配置、校验或模型能力的类型。
        body: 已经通过接口模型校验的请求体。

    Returns:
        处理得到的结构化数据。
    """
    return settings_service.test_connection(kind, **body.model_dump())


@router.put("/{kind}")
def save_model_setting(kind: Literal["agent", "vision"], body: ModelSettingIn) -> dict:
    """保存服务端模型配置并清除进程内客户端缓存。

    Args:
        kind: 配置、校验或模型能力的类型。
        body: 已经通过接口模型校验的请求体。

    Returns:
        处理得到的结构化数据。
    """
    result = settings_service.save_setting(kind, **body.model_dump())
    clear_caches()
    return result
