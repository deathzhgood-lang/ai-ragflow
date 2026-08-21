from __future__ import annotations

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ServiceAPIError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        request_id: str | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.request_id = request_id


def error_payload(code: str, message: str, retryable: bool, request_id: str | None) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "retryable": retryable,
            "request_id": request_id,
        }
    }


def install_service_api_errors(app) -> None:
    @app.exception_handler(ServiceAPIError)
    async def service_api_error(_request: Request, exc: ServiceAPIError):
        app.state.service_api_logger.warning(
            "service_api_error",
            extra={"request_id": exc.request_id, "error_code": exc.code, "status_code": exc.status_code},
        ) if hasattr(app.state, "service_api_logger") else None
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.code, exc.message, exc.retryable, exc.request_id),
        )

    previous_validation_handler = app.exception_handlers.get(RequestValidationError)

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(request: Request, exc: RequestValidationError):
        if request.url.path == "/api/v1/retrieval/query":
            request_id = request.headers.get("X-Request-ID") or getattr(request.state, "request_id", None)
            return JSONResponse(
                status_code=422,
                content=error_payload(
                    "invalid_request",
                    "The request body does not match the retrieval API schema.",
                    False,
                    request_id,
                ),
            )
        if previous_validation_handler:
            return await previous_validation_handler(request, exc)
        from fastapi.exception_handlers import request_validation_exception_handler

        return await request_validation_exception_handler(request, exc)
