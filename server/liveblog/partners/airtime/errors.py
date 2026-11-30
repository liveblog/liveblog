from liveblog.utils.api import api_response

INVALID_REQUEST = "invalid_request"
UNAUTHORIZED = "unauthorized"
STATION_NOT_FOUND = "station_not_found"
ACCOUNT_MISMATCH = "account_mismatch"
EMAIL_IN_USE = "email_in_use"
STATION_SUSPENDED = "station_suspended"
STATION_CANCELLED = "station_cancelled"
RATE_LIMITED = "rate_limited"
SERVER_ERROR = "server_error"


class PartnerApiError(Exception):
    """An error answered as is, in the contract's error shape."""

    def __init__(self, status_code, code, message, headers=None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers or {}


def error_response(status_code, code, message, headers=None):
    response = api_response({"error": {"code": code, "message": message}}, status_code)
    for name, value in (headers or {}).items():
        response.headers[name] = value
    return response


def code_for_status(status_code):
    """Contract code for an error that does not carry one of its own."""
    if status_code in (401, 403):
        return UNAUTHORIZED
    if status_code == 429:
        return RATE_LIMITED
    if status_code >= 500:
        return SERVER_ERROR
    # The contract has no generic not-found or method code; a wrong URL or
    # method is a call to fix, which is what invalid_request means.
    return INVALID_REQUEST
