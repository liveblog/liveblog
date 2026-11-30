"""
Login links for Airtime accounts.

The partner API hands out a single-use link to the client route
`#/airtime-login?token=...`; the client trades the token here for a
session. This endpoint is public: the token is the credential.
"""

import superdesk
from flask import Blueprint, request
from flask_cors import cross_origin
from superdesk.resource import Resource

from liveblog.utils.api import api_error, api_response

from . import service

LOGIN_PATH = "/api/airtime_login"

airtime_login_blueprint = Blueprint("airtime_login", __name__)


class LoginTokensResource(Resource):
    """Pending login link tokens, keyed by the SHA-256 of the token."""

    internal_resource = True
    datasource = {"source": service.LOGIN_TOKENS}
    schema = {
        "user": Resource.rel("users"),
        "blog": Resource.rel("blogs"),
        "station_id": {"type": "string"},
        "expires_at": {"type": "datetime"},
    }
    mongo_indexes = {
        "expires_at_ttl": ([("expires_at", 1)], {"expireAfterSeconds": 0}),
    }


def init_resource(app):
    LoginTokensResource(
        service.LOGIN_TOKENS,
        app=app,
        service=superdesk.Service(
            service.LOGIN_TOKENS, backend=superdesk.get_backend()
        ),
    )


@airtime_login_blueprint.route(LOGIN_PATH, methods=["POST", "OPTIONS"])
@cross_origin()
def exchange_login_token():
    body = request.get_json(force=True, silent=True)
    token = body.get("token") if isinstance(body, dict) else None
    result = service.exchange_login_token(token)
    if result is None:
        return api_error("This login link is invalid or has expired", 401)
    return api_response(result, 200)
