"""跨表现层、应用层和持久化层共享的领域错误。"""


class ConflictError(ValueError):
    """当前对象状态不允许执行该操作。"""


class ModelNotConfiguredError(ValueError):
    """Agent 模型尚未配置。"""


class NotFoundError(ValueError):
    """请求的领域对象不存在。"""
