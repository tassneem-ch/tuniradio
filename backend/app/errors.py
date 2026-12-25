from __future__ import annotations

from flask import jsonify
from werkzeug.exceptions import HTTPException


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, *, status_code: int | None = None, code: str | None = None, details=None):
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code
        self.details = details


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class AuthError(AppError):
    status_code = 401
    code = "unauthorized"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class ValidationError(AppError):
    status_code = 422
    code = "validation_error"


class QuotaExceededError(AppError):
    status_code = 429
    code = "quota_exceeded"


class ProcessingUnavailableError(AppError):
    status_code = 503
    code = "processing_unavailable"


def error_response(code: str, message: str, status: int, details=None, request_id: str | None = None):
    payload = {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": request_id,
        }
    }
    response = jsonify(payload)
    response.status_code = status
    return response


def register_error_handlers(app):
    @app.errorhandler(AppError)
    def handle_app_error(error: AppError):
        from flask import g

        return error_response(error.code, error.message, error.status_code, error.details, getattr(g, "request_id", None))

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        from flask import g

        code = {
            400: "bad_request",
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            405: "method_not_allowed",
            409: "conflict",
            413: "payload_too_large",
            429: "rate_limited",
        }.get(error.code, "http_error")
        return error_response(code, error.description or "Request failed.", error.code or 500, None, getattr(g, "request_id", None))

    @app.errorhandler(Exception)
    def handle_unexpected(error: Exception):
        from flask import current_app, g

        current_app.logger.exception("Unhandled error request_id=%s", getattr(g, "request_id", None))
        return error_response(
            "internal_error",
            "An unexpected error occurred.",
            500,
            None,
            getattr(g, "request_id", None),
        )
