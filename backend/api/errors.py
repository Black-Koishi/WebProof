"""领域错误到 HTTP 错误的统一转换。"""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.domain.errors import ConflictError, ModelNotConfiguredError, NotFoundError


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ModelNotConfiguredError)
    async def model_not_configured(_request: Request, exc: ModelNotConfiguredError):
        return _response(409, "MODEL_NOT_CONFIGURED", str(exc))

    @app.exception_handler(ConflictError)
    async def conflict(_request: Request, exc: ConflictError):
        return _response(409, "CONFLICT", str(exc))

    @app.exception_handler(NotFoundError)
    async def not_found(_request: Request, exc: NotFoundError):
        return _response(404, "NOT_FOUND", str(exc))

    @app.exception_handler(ValueError)
    async def invalid_request(_request: Request, exc: ValueError):
        return _response(400, "INVALID_REQUEST", str(exc))


def _response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": {"code": code, "message": message}})
