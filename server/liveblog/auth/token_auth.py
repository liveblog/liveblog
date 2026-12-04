import flask
from datetime import timedelta
from flask import request, current_app as app
from apps.auth import SuperdeskTokenAuth
from superdesk import get_resource_service
from superdesk.utc import utcnow


def _touch_auth_session(auth_service, auth_token, method):
    """Refresh the auth session timestamp at most once per request."""
    if flask.g.get("auth_session_touched"):
        return

    # NOTE: `?auto=...` is inherited from Superdesk auth/session handling.
    # It appears to skip session-touching for automatic GET requests, but
    # it is not a known LiveBlog convention.
    # TODO: Verify whether LiveBlog still needs this inherited behavior.
    if method in ("POST", "PUT", "PATCH") or (
        method == "GET" and not request.args.get("auto")
    ):
        now = utcnow()
        if auth_token[app.config["LAST_UPDATED"]] + timedelta(seconds=30) < now:
            # Sync twin of core's async `AuthService.update_session`.
            auth_service.system_update(
                auth_token["_id"], {app.config["LAST_UPDATED"]: now}, auth_token
            )

    flask.g.auth_session_touched = True


def get_authenticated_user_from_context():
    """Return the authenticated user already stored on the current request."""
    return flask.g.get("user")


def is_support_user(user=None):
    """Check if the given user (or the request user when omitted) has support rights."""
    if user is None:
        user = get_authenticated_user_from_context()
    return bool(user and user.get("is_support", False))


def get_request_auth_token():
    """Return the current request auth token using Superdesk/Eve parsing rules."""
    # Werkzeug parses "Bearer <token>" too, into an object without a username.
    auth = getattr(request, "authorization", None)
    if getattr(auth, "username", None):
        return auth.username

    token = request.headers.get("Authorization")
    if not token:
        return None

    token = token.strip()
    if token.lower().startswith(("token ", "bearer ")):
        return token.split(" ", 1)[1]

    return token


def _get_role(user):
    """Sync twin of core's async `UsersService.get_role`."""
    role_id = user.get("role")
    if not role_id:
        return None
    return get_resource_service("roles").find_one(req=None, _id=role_id)


def hydrate_request_context_from_token(token, method=None, touch_session=True):
    """Populate flask.g auth context from an auth token.

    Returns the resolved user dict or None if the token is invalid.
    """
    if not token:
        return None

    existing_auth = flask.g.get("auth")
    existing_user = get_authenticated_user_from_context()

    if (
        existing_auth
        and isinstance(existing_user, dict)
        and existing_auth.get("token") == token
    ):
        auth_service = get_resource_service("auth")
        if touch_session and method:
            _touch_auth_session(auth_service, existing_auth, method)
        return existing_user

    auth_service = get_resource_service("auth")
    auth_token = auth_service.find_one(token=token, req=None)
    if not auth_token:
        return None

    user_service = get_resource_service("users")
    user_id = str(auth_token["user"])
    user = user_service.find_one(req=None, _id=user_id)
    if not user:
        return None

    role = _get_role(user)
    user_service.set_privileges(user, role)
    flask.g.user = user
    flask.g.role = role
    flask.g.auth = auth_token
    flask.g.auth_value = auth_token["user"]
    if hasattr(flask.g, "tenant_cached"):
        del flask.g.tenant_cached

    if touch_session and method:
        _touch_auth_session(auth_service, auth_token, method)

    return user


class LiveBlogTokenAuth(SuperdeskTokenAuth):
    """
    Token authentication for LiveBlog.

    The user is looked up through the system-level users service, which has no
    tenant filtering: authentication happens before any tenant context exists.
    """

    async def authorized(self, allowed_roles, resource, method):
        # Core's `authorized` is not used here: it also accepts a token from the
        # session cookie, and LiveBlog authenticates by Authorization header only.
        if not resource:
            return True
        token = get_request_auth_token()
        if not token:
            return False
        return await self.check_auth(token, allowed_roles, resource, method)

    async def check_auth(self, token, allowed_roles, resource, method):
        # Core's `check_auth` is not used here: it also stores the token in the
        # session cookie.
        user = hydrate_request_context_from_token(
            token, method=method, touch_session=True
        )
        if not user:
            return False
        return await self.check_permissions(resource, method, user)
