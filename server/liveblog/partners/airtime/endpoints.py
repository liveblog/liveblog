"""
Airtime partner API, mounted at `URL_PREFIX`.

Server to server only: authenticated with a shared bearer token from
`AIRTIME_API_TOKENS`, no CORS, and every error answered in the contract's
`{"error": {"code", "message"}}` shape.
"""

import hmac
import logging

from flask import Blueprint, current_app, request
from superdesk.errors import SuperdeskApiError
from werkzeug.exceptions import BadRequest, default_exceptions

from liveblog.utils.api import api_response

from . import service
from .errors import (
    INVALID_REQUEST,
    PartnerApiError,
    RATE_LIMITED,
    SERVER_ERROR,
    UNAUTHORIZED,
    code_for_status,
    error_response,
)
from .rate_limit import check_rate_limit
from .validation import validate_provision_request

logger = logging.getLogger(__name__)

URL_PREFIX = "/api/partners/airtime/v1"
ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]

airtime_blueprint = Blueprint("airtime_partner", __name__, url_prefix=URL_PREFIX)


def _bearer_token():
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    return token


def _is_known_token(token):
    candidate = token.encode("utf-8")
    matched = False
    # Compare against every token, without stopping at a match, so the
    # timing does not tell which of the rotated tokens was hit.
    for configured in current_app.config.get("AIRTIME_API_TOKENS") or []:
        matched |= hmac.compare_digest(candidate, configured.encode("utf-8"))
    return matched


def _authenticate():
    token = _bearer_token()
    if token is None or not _is_known_token(token):
        return error_response(401, UNAUTHORIZED, "Missing or invalid API token")

    retry_after = check_rate_limit(token)
    if retry_after is not None:
        return error_response(
            429,
            RATE_LIMITED,
            "Too many requests",
            headers={"Retry-After": str(retry_after)},
        )


airtime_blueprint.before_request(_authenticate)


def http_error_response(error):
    status_code = error.code or 500
    return error_response(status_code, code_for_status(status_code), error.description)


def _partner_error(error):
    return error_response(error.status_code, error.code, error.message, error.headers)


def _superdesk_error(error):
    status_code = error.status_code
    if status_code >= 500:
        logger.error("Airtime partner API error: %s", error.message)
        return error_response(status_code, SERVER_ERROR, "Internal server error")
    message = error.message or "Request failed"
    return error_response(status_code, code_for_status(status_code), message)


def _unhandled_error(error):
    logger.exception("Unhandled error in the Airtime partner API")
    return error_response(500, SERVER_ERROR, "Internal server error")


# Flask 0.12 looks up handlers for HTTP errors by status code only, so a
# handler registered for HTTPException would never be called.
for _code in default_exceptions:
    airtime_blueprint.register_error_handler(_code, http_error_response)
airtime_blueprint.register_error_handler(PartnerApiError, _partner_error)
airtime_blueprint.register_error_handler(SuperdeskApiError, _superdesk_error)
airtime_blueprint.register_error_handler(Exception, _unhandled_error)


def _json_body():
    try:
        return request.get_json(force=True)
    except BadRequest:
        raise PartnerApiError(400, INVALID_REQUEST, "Request body is not valid JSON")


@airtime_blueprint.route("/stations/<station_id>", methods=["PUT"])
def provision_station(station_id):
    payload = validate_provision_request(_json_body())
    station, created = service.provision_station(station_id, payload)
    return api_response(station, 201 if created else 200)


@airtime_blueprint.route("/stations/<station_id>", methods=["GET"])
def get_station(station_id):
    return api_response(service.get_station(station_id), 200)


@airtime_blueprint.route("/stations/<station_id>", methods=["DELETE"])
def cancel_station(station_id):
    return api_response(service.cancel_station(station_id), 200)


@airtime_blueprint.route("/stations/<station_id>/suspend", methods=["POST"])
def suspend_station(station_id):
    return api_response(service.suspend_station(station_id), 200)


@airtime_blueprint.route("/stations/<station_id>/resume", methods=["POST"])
def resume_station(station_id):
    return api_response(service.resume_station(station_id), 200)


@airtime_blueprint.route("/stations/<station_id>/login-link", methods=["POST"])
def create_login_link(station_id):
    return api_response(service.create_login_link(station_id), 200)


# Unknown paths and wrong methods under the prefix (Werkzeug matches the more
# specific routes above first). Without it they fail in routing, before the
# blueprint is known, and get Eve's error shape.
@airtime_blueprint.route("/", defaults={"path": ""}, methods=ALL_METHODS)
@airtime_blueprint.route("/<path:path>", methods=ALL_METHODS)
def unknown_route(path):
    raise PartnerApiError(404, INVALID_REQUEST, "Unknown route")
