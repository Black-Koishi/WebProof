"""表现层：HTTP 路由（FastAPI app 与请求模型）。

对外只暴露 app 实例（uvicorn backend.api:app 入口保持不变）。
"""
from backend.api.routes import app

__all__ = ["app"]
