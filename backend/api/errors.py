"""领域错误到 HTTP 错误的统一转换。"""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.domain.errors import ConflictError, ModelNotConfiguredError, NotFoundError


def install_exception_handlers(app: FastAPI) -> None:
    """注册领域异常到稳定 HTTP 错误结构的映射。

    Args:
        app: 要注册处理器的 FastAPI 应用。

    Returns:
        无返回值。
    """

    @app.exception_handler(ModelNotConfiguredError)
    async def model_not_configured(_request: Request, exc: ModelNotConfiguredError):
        """模型缺失属于可恢复的业务冲突。

        Args:
            _request: 触发异常的 HTTP 请求；处理器不读取其内容。
            exc: 当前捕获到的异常。

        Returns:
            与领域异常对应的统一 JSON HTTP 响应。
        """
        return _response(409, "MODEL_NOT_CONFIGURED", str(exc))

    @app.exception_handler(ConflictError)
    async def conflict(_request: Request, exc: ConflictError):
        """返回资源当前状态导致的冲突。

        Args:
            _request: 触发异常的 HTTP 请求；处理器不读取其内容。
            exc: 当前捕获到的异常。

        Returns:
            与领域异常对应的统一 JSON HTTP 响应。
        """
        return _response(409, "CONFLICT", str(exc))

    @app.exception_handler(NotFoundError)
    async def not_found(_request: Request, exc: NotFoundError):
        """返回领域对象不存在。

        Args:
            _request: 触发异常的 HTTP 请求；处理器不读取其内容。
            exc: 当前捕获到的异常。

        Returns:
            与领域异常对应的统一 JSON HTTP 响应。
        """
        return _response(404, "NOT_FOUND", str(exc))

    @app.exception_handler(ValueError)
    async def invalid_request(_request: Request, exc: ValueError):
        """将业务参数校验错误映射为 400。

        Args:
            _request: 触发异常的 HTTP 请求；处理器不读取其内容。
            exc: 当前捕获到的异常。

        Returns:
            与领域异常对应的统一 JSON HTTP 响应。
        """
        return _response(400, "INVALID_REQUEST", str(exc))


def _response(status: int, code: str, message: str) -> JSONResponse:
    """生成前端可稳定识别的统一错误响应。

    Args:
        status: 要返回的 HTTP 状态码。
        code: 供调用方稳定识别的错误代码。
        message: 面向调用方的错误信息。

    Returns:
        采用统一错误结构的 HTTP 响应。
    """
    return JSONResponse(status_code=status, content={"detail": {"code": code, "message": message}})
