import superdesk

from flask import current_app, request
from superdesk.errors import SuperdeskApiError
from superdesk.notification import push_notification

from liveblog.auth.token_auth import (
    get_authenticated_user_from_context,
    get_request_auth_token,
    hydrate_request_context_from_token,
)

from .endpoints import billing_blueprint
from . import service


# Paths excluded from billing enforcement — must remain accessible
# regardless of subscription status.
# TODO: Prefix matching is convenient but brittle: new routes can be
# unintentionally exempted if they share one of these prefixes.
# Consider switching to explicit endpoint/blueprint allowlisting.
BILLING_EXEMPT_PREFIXES = (
    "/api/billing/",
    "/api/auth_db",
    "/api/auth",
    "/api/register",
    "/api/prepopulate",
    "/api/client_",
    "/api/syndication/webhook",
    # Support tools are self-gated on is_support and must work regardless of
    # the tenant's subscription state, e.g. stopping an impersonation of a
    # tenant whose subscription expired
    "/api/support/",
    # Partner APIs authenticate with their own bearer tokens, which the gate
    # would otherwise try to resolve as user sessions
    "/api/partners/",
    # Airtime login links open a session; no session exists yet to gate
    "/api/airtime_login",
)


def _check_billing_gate():
    """Block mutating requests for tenants without an active subscription.

    Registered as an app-level before_request hook so it applies to both
    Eve resources and custom Flask blueprints.

    Raises SuperdeskApiError(403) with a _billing payload so the
    frontend interceptor can show a subscription prompt.
    """
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return

    if not current_app.config.get("STRIPE_BILLING_REQUIRED"):
        return

    path = request.path
    if any(path.startswith(prefix) for prefix in BILLING_EXEMPT_PREFIXES):
        return

    user = get_authenticated_user_from_context()
    if not user:
        user = hydrate_request_context_from_token(
            get_request_auth_token(),
            method=request.method,
            touch_session=False,
        )
    if not user or not user.get("tenant_id"):
        return

    from liveblog.tenancy import get_tenant

    tenant = get_tenant(required=False)
    if not tenant:
        return

    state = service.get_billing_state(tenant)
    if not state["access_allowed"]:
        if state["redirect"] == "extend":
            push_notification("billing:plan_expired")

        raise SuperdeskApiError.forbiddenError(
            message="Active subscription required",
            payload={
                "billing_error": "SUBSCRIPTION_REQUIRED",
                "redirect": state["redirect"],
                "status": state["status"],
            },
        )


def init_app(app):
    app.register_blueprint(billing_blueprint)
    app.before_request(_check_billing_gate)


superdesk.privilege(
    name="billing",
    label="Billing",
    description="Manage billing and subscriptions",
)
