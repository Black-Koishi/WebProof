"""旧导入路径兼容：应用装配已迁至 backend.api.app。"""
from backend.api.app import app, create_app

__all__ = ["app", "create_app"]
