"""Error taxonomy and exception handlers (design 12.2, 14.4).

Every error response has the shape {"error": {"code", "message", "fields"?}}.
Unhandled exceptions return INTERNAL_ERROR with no traceback or file paths;
the stack is logged server-side only.
"""
import traceback
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import log_event

INTERNAL_MESSAGE = "An unexpected error occurred."


class AppError(Exception):
    """Base domain error. Subclasses set code and status."""

    code: str = "INTERNAL_ERROR"
    status: int = 500
    default_message: str = INTERNAL_MESSAGE

    def __init__(
        self,
        message: str | None = None,
        fields: dict[str, str] | None = None,
        *,
        status: int | None = None,
        code: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.fields = fields
        self.headers = headers
        if status is not None:
            self.status = status
        if code is not None:
            self.code = code
        super().__init__(self.message)


class ValidationAppError(AppError):
    code, status, default_message = "VALIDATION_ERROR", 422, "One or more fields are invalid."


class NotFoundError(AppError):
    code, status, default_message = "NOT_FOUND", 404, "The requested resource was not found."


class UnsupportedFileTypeError(AppError):
    code, status, default_message = "UNSUPPORTED_FILE_TYPE", 400, "Unsupported file type."


class EmptyFileError(AppError):
    code, status, default_message = "EMPTY_FILE", 400, "The uploaded file is empty or missing."


class FileTooLargeError(AppError):
    code, status, default_message = "FILE_TOO_LARGE", 413, "The file exceeds the maximum upload size."


class PdfTooManyPagesError(AppError):
    code, status, default_message = "PDF_TOO_MANY_PAGES", 422, "The PDF has too many pages."


class PdfEncryptedError(AppError):
    code, status, default_message = "PDF_ENCRYPTED", 422, "The PDF is password-protected."


class PdfCorruptError(AppError):
    code, status, default_message = "PDF_CORRUPT", 422, "The PDF is corrupt or its page count cannot be read."


class InsufficientResourcesError(AppError):
    code, status, default_message = "INSUFFICIENT_RESOURCES", 503, "Insufficient system resources."


class QueueFullError(AppError):
    code, status = "QUEUE_FULL", 429
    default_message = (
        "The processing queue is full (MAX_QUEUED_JOBS reached). Please retry later."
    )


class ConflictError(AppError):
    code, status, default_message = "CONFLICT", 409, "The request conflicts with the current state."

    @classmethod
    def for_status(cls, current_status: str, detail: str = "Operation not permitted") -> "ConflictError":
        return cls(f"{detail}: the document status is {current_status}.")


class DocumentNotEligibleError(AppError):
    code, status, default_message = "DOCUMENT_NOT_ELIGIBLE", 422, "The document is not eligible for this operation."


class UpstreamUnavailableError(AppError):
    code, status, default_message = "UPSTREAM_UNAVAILABLE", 502, "An upstream service is unavailable."


class LlmUnavailableError(UpstreamUnavailableError):
    code, status, default_message = "LLM_UNAVAILABLE", 502, "The language model is unavailable."


class SearchUnavailableError(UpstreamUnavailableError):
    code, status, default_message = "SEARCH_UNAVAILABLE", 503, "Search is unavailable."


class AuthRequiredError(AppError):
    code, status, default_message = "AUTH_REQUIRED", 401, "A valid API token is required."


class DeletePartialFailureError(AppError):
    code, status, default_message = "DELETE_PARTIAL_FAILURE", 500, "Some parts of the delete failed."


class InternalError(AppError):
    code, status, default_message = "INTERNAL_ERROR", 500, INTERNAL_MESSAGE


def error_body(code: str, message: str, fields: dict[str, str] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"code": code, "message": message}
    if fields:
        body["fields"] = fields
    return {"error": body}


def _http_code(status: int) -> tuple[str, str]:
    if status == 401:
        return "AUTH_REQUIRED", "A valid API token is required."
    if status == 404:
        return "NOT_FOUND", "The requested resource was not found."
    if status == 405:
        return "VALIDATION_ERROR", "Method not allowed for this resource."
    if status >= 500:
        return "INTERNAL_ERROR", INTERNAL_MESSAGE
    return "VALIDATION_ERROR", "The request is not valid."


def _field_name(loc: tuple) -> str:
    parts = [str(p) for p in loc if p != "body"]
    return ".".join(parts) or "body"


def validation_fields(exc: RequestValidationError) -> dict[str, str]:
    fields: dict[str, str] = {}
    for err in exc.errors():
        msg = str(err.get("msg", "invalid value"))
        if msg.startswith("Value error, "):
            msg = msg[len("Value error, "):]
        fields.setdefault(_field_name(tuple(err.get("loc", ()))), msg)
    return fields


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        if exc.status >= 500:
            log_event("app_error", level="error", code=exc.code, path=request.url.path)
        return JSONResponse(
            error_body(exc.code, exc.message, exc.fields),
            status_code=exc.status,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            error_body("VALIDATION_ERROR", "One or more fields are invalid.", validation_fields(exc)),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code, message = _http_code(exc.status_code)
        headers = dict(exc.headers) if exc.headers else None
        return JSONResponse(error_body(code, message), status_code=exc.status_code, headers=headers)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        stack = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        log_event(
            "unhandled_exception",
            level="error",
            path=request.url.path,
            method=request.method,
            exception=type(exc).__name__,
            stack=stack,
        )
        return JSONResponse(error_body("INTERNAL_ERROR", INTERNAL_MESSAGE), status_code=500)
