"""HTTP 输入模型。领域与持久化 Module 不依赖这些传输类型。"""
from typing import Literal, Optional

from pydantic import BaseModel, Field


class ProjectIn(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    base_url: str = Field(default="http://localhost:8000", min_length=1)


class TestCaseCreateIn(BaseModel):
    project_id: int
    name: str = Field(min_length=1)
    start_url: str = ""
    goal: str = Field(min_length=1)
    assertions: list[dict] = Field(default_factory=list)
    max_steps: int = Field(default=25, ge=1, le=100)
    timeout: int = Field(default=120, ge=1, le=3600)


class TestCaseUpdateIn(BaseModel):
    name: str = Field(min_length=1)
    start_url: str = ""
    goal: str = Field(min_length=1)
    assertions: list[dict] = Field(default_factory=list)
    max_steps: int = Field(default=25, ge=1, le=100)
    timeout: int = Field(default=120, ge=1, le=3600)


class RunIn(BaseModel):
    test_case_id: int
    max_steps: Optional[int] = Field(default=None, ge=1, le=100)
    timeout: Optional[int] = Field(default=None, ge=1, le=3600)


class RunTaskCaseIn(BaseModel):
    test_case_id: int
    max_steps: Optional[int] = Field(default=None, ge=1, le=100)
    timeout: Optional[int] = Field(default=None, ge=1, le=3600)


class RunTaskIn(BaseModel):
    project_id: int
    name: str = ""
    description: str = ""
    test_cases: list[RunTaskCaseIn] = Field(min_length=1)
    concurrency: int = Field(default=1, ge=1, le=20)


class BatchIn(BaseModel):
    project_id: int
    name: str = Field(min_length=1)
    description: str = ""
    test_case_ids: list[int] = Field(min_length=1)
    concurrency: int = Field(default=1, ge=1, le=20)
    run_configs: Optional[dict] = None


class ReviewIn(BaseModel):
    verdict: Literal["passed", "failed"]
    note: str = ""


class ModelSettingIn(BaseModel):
    enabled: bool = True
    model_name: str = ""
    base_url: str = ""
    api_key: str = ""
    protocol: Literal["openai", "anthropic"] = "openai"
