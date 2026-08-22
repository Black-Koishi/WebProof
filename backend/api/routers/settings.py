from typing import Literal

from fastapi import APIRouter

from backend.api.schemas import ModelSettingIn
from backend.reasoning.llm import clear_caches
from backend.services import settings_service

router = APIRouter(prefix="/api/settings/models", tags=["settings"])


@router.get("")
def get_model_settings() -> dict:
    return settings_service.list_public_settings()


@router.post("/{kind}/test")
def test_model_setting(kind: Literal["agent", "vision"], body: ModelSettingIn) -> dict:
    return settings_service.test_connection(kind, **body.model_dump())


@router.put("/{kind}")
def save_model_setting(kind: Literal["agent", "vision"], body: ModelSettingIn) -> dict:
    result = settings_service.save_setting(kind, **body.model_dump())
    clear_caches()
    return result
