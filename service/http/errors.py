"""Единый формат ошибок API и их описание для документации.

Любая ошибка (неизвестный трек, неверный запрос, несуществующий путь,
сбой внутри сервиса) возвращается как `ErrorResponse`:
`{"error": {"code": ..., "message": ..., "details": ...}}`.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from service.http.schemas import ErrorResponse
from service.use_cases import UnknownTrackError

logger = logging.getLogger(__name__)

_HTTP_CODES = {
    status.HTTP_404_NOT_FOUND: "not_found",
    status.HTTP_405_METHOD_NOT_ALLOWED: "method_not_allowed",
}


def _error(
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "details": details}}
    return JSONResponse(status_code=status_code, content=body)


def _example(code: str, message: str, details: Any = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


def _response(description: str, **examples: dict) -> dict[str, Any]:
    """Описание ответа-ошибки для параметра `responses` роута."""
    return {
        "model": ErrorResponse,
        "description": description,
        "content": {
            "application/json": {
                "examples": {
                    name: {"value": value} for name, value in examples.items()
                },
            },
        },
    }


UNKNOWN_TRACK = {
    status.HTTP_404_NOT_FOUND: _response(
        "Трека нет в каталоге",
        unknown_track=_example(
            "unknown_track", "track 999999999 is not in the catalog",
        ),
    ),
}

VALIDATION = {
    status.HTTP_422_UNPROCESSABLE_CONTENT: _response(
        "Некорректный запрос: параметр или поле тела вне допустимых "
        "значений, нет обязательного поля, неверный тип",
        validation_error=_example(
            "validation_error",
            "Некорректный запрос",
            [{
                "loc": ["query", "k"],
                "msg": "Input should be greater than or equal to 1",
                "type": "greater_than_equal",
            }],
        ),
    ),
}

INTERNAL = {
    status.HTTP_500_INTERNAL_SERVER_ERROR: _response(
        "Внутренняя ошибка сервиса (подробности в логе сервиса)",
        internal_error=_example("internal_error", "Внутренняя ошибка сервиса"),
    ),
}

COMMON = {**VALIDATION, **INTERNAL}


def register_exception_handlers(app: FastAPI) -> None:
    """Подключает обработчики, приводящие все ошибки к ErrorResponse."""

    @app.exception_handler(UnknownTrackError)
    async def unknown_track(
        request: Request, exc: UnknownTrackError,
    ) -> JSONResponse:
        return _error(
            status.HTTP_404_NOT_FOUND, "unknown_track", str(exc),
        )

    @app.exception_handler(RequestValidationError)
    async def validation(
        request: Request, exc: RequestValidationError,
    ) -> JSONResponse:
        details = [
            {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]}
            for e in exc.errors()
        ]
        return _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_error",
            "Некорректный запрос",
            details,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(
        request: Request, exc: StarletteHTTPException,
    ) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "http_error")
        return _error(exc.status_code, code, str(exc.detail))

    @app.exception_handler(Exception)
    async def internal(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error on %s %s", request.method,
                         request.url.path)
        return _error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_error",
            "Внутренняя ошибка сервиса",
        )
