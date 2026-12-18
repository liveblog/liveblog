"""
Billing API endpoints.

Provides HTTP endpoints for billing status, Stripe Checkout,
Customer Portal, and webhook reception.
"""
import json
import flask
import logging
import stripe

from urllib.parse import urlsplit, urlunsplit

from flask import Blueprint, abort, request, current_app as app
from flask_cors import CORS
from superdesk.users.services import current_user_has_privilege

from liveblog.auth.token_auth import (
    get_authenticated_user_from_context,
    get_request_auth_token,
    hydrate_request_context_from_token,
)
from liveblog.tenancy import get_tenant
from liveblog.utils.api import api_error, api_response

from . import prep, service
from .webhooks import handle_webhook

logger = logging.getLogger(__name__)
billing_blueprint = Blueprint("billing", __name__)
CORS(billing_blueprint)


def _billing_auth():
    """Require auth for all endpoints except webhook and config.

    /webhook — verified by Stripe signature, not user auth.
    /config — public, returns only global config flags (no tenant data).
    All other endpoints require authenticated user.
    """
    public_suffixes = ("/webhook", "/config", "/plan-info")
    if any(request.path.endswith(s) for s in public_suffixes):
        return

    user = get_authenticated_user_from_context()
    if not user:
        user = hydrate_request_context_from_token(
            get_request_auth_token(),
            method=request.method,
            touch_session=True,
        )

    if not user:
        return abort(401, "Authorization failed.")


billing_blueprint.before_request(_billing_auth)


def _get_tenant_for_request():
    """Get the current tenant with a valid Stripe Customer.

    Creates a Stripe Customer lazily if the tenant doesn't have one.
    """
    tenant = get_tenant(required=False)
    if not tenant:
        return None, api_error("Authentication required", 401)

    user = flask.g.get("user", {})
    customer_id, error = service.ensure_stripe_customer(
        tenant,
        user_email=user.get("email", ""),
    )
    if error:
        return None, api_error(error, 500)

    return tenant, None


def _require_terms_acceptance():
    """Return an error response unless the tenant has a terms acceptance record.

    Guards every endpoint that can lead to a purchase. Call it before
    _get_tenant_for_request, which creates a Stripe Customer, so nothing
    reaches Stripe for an account that has not agreed to the terms.
    """
    tenant = get_tenant(required=False)
    if tenant and not tenant.get("terms_acceptance"):
        return api_error(
            "You must agree to the Terms of Use and the Privacy Policy "
            "before purchasing a plan. Please contact support.",
            403,
        )
    return None


def _require_stripe():
    """Return the Stripe API key or an error response."""
    key = app.config.get("STRIPE_SECRET_KEY")

    if not key:
        return None, api_error("Billing not configured", 500)
    return key, None


@billing_blueprint.route("/api/billing/plan-info", methods=["GET"])
def plan_info():
    """Public endpoint returning product and price info for a given price_id.

    Used by the registration page to display a plan summary panel.
    """
    stripe_key, error = _require_stripe()
    if error:
        return error

    price_id = request.args.get("price_id")
    if not price_id:
        return api_error("price_id is required", 400)

    stripe.api_key = stripe_key

    try:
        price = stripe.Price.retrieve(price_id, expand=["product"])
    except stripe.error.StripeError:
        return api_error("Invalid price_id", 400)

    product = price.get("product", {})
    if not isinstance(product, dict):
        return api_error("Unable to resolve product", 400)

    product_metadata = product.get("metadata", {})
    price_metadata = price.get("metadata", {})
    discount_original = product_metadata.get("original_amount") or price_metadata.get(
        "original_amount"
    )
    discount_ends = product_metadata.get("offer_ends_at") or price_metadata.get(
        "offer_ends_at"
    )
    level = product_metadata.get("subscription_level")
    if not level or level not in service.VALID_LEVELS:
        return api_error("Invalid plan", 400)

    recurring = price.get("recurring") or {}

    return api_response(
        {
            "productName": product.get("name", ""),
            "tagline": product_metadata.get(
                "tagline", "Everything you need to go live. Simple, no overhead."
            ),
            "subtitle": product_metadata.get(
                "subtitle",
                "Powerful tools for newsrooms and storytellers, included with your account.",
            ),
            "description": product.get("description", ""),
            "marketingFeatures": product.get("marketing_features", []),
            "price": {
                "amount": (price.get("unit_amount") or 0) / 100,
                "currency": price.get("currency", ""),
                "interval": recurring.get("interval"),
                "intervalCount": recurring.get("interval_count"),
            },
            "metadata": {
                "subscriptionLevel": level,
                "planDurationDays": product_metadata.get("plan_duration_days"),
            },
            "discount": {
                "originalAmount": (int(discount_original) / 100)
                if discount_original
                else None,
                "offerEndsAt": discount_ends,
            },
        },
        200,
    )


@billing_blueprint.route("/api/billing/config", methods=["GET"])
def billing_config():
    """Public endpoint returning global billing configuration.

    No tenant data exposed — safe for unauthenticated callers.
    Used by the login screen and the register page to decide whether to offer
    sign-up and whether to redirect to pricing.
    """
    return api_response(
        {
            "billing_required": app.config.get("STRIPE_BILLING_REQUIRED", False),
            "pricing_url": app.config.get("STRIPE_PRICING_URL", ""),
            "registration_enabled": bool(app.config.get("REGISTRATION_ENABLED")),
            "conversions": _conversions_config(),
        },
        200,
    )


def _conversions_config():
    """Ad conversion tags the client fires on signup and purchase, keyed by network."""
    tag_id = app.config.get("GOOGLE_ADS_TAG_ID")
    if not tag_id:
        return {}

    return {
        "google_ads": {
            "tag_id": tag_id,
            "signup_label": app.config.get("GOOGLE_ADS_SIGNUP_LABEL", ""),
            "purchase_label": app.config.get("GOOGLE_ADS_PURCHASE_LABEL", ""),
        }
    }


def _checkout_success_url(return_url):
    """Mark the return from a paid Checkout so the client can report the purchase.

    `{CHECKOUT_SESSION_ID}` is a Stripe placeholder filled in on redirect, so it
    must reach Stripe unencoded. Do not build this query with urlencode.
    """
    parts = urlsplit(return_url)
    marker = "checkout=success&session_id={CHECKOUT_SESSION_ID}"
    query = "&".join(part for part in (parts.query, marker) if part)
    return urlunsplit(parts._replace(query=query))


def _extend_price_id(tenant):
    stripe.api_key = app.config.get("STRIPE_SECRET_KEY")
    stored_price_id = tenant.get("plan_price_id")
    try:
        return service.resolve_extend_price_id(stored_price_id)
    except stripe.error.StripeError as e:
        # Still offer Extend when Stripe fails. Checkout checks the price again.
        logger.warning("Could not resolve extend price %s: %s", stored_price_id, e)
        return stored_price_id


@billing_blueprint.route("/api/billing/status", methods=["GET"])
def billing_status():
    """Authenticated endpoint returning tenant billing state.

    Used by the dashboard to gate access based on subscription status.
    """
    billing_required = app.config.get("STRIPE_BILLING_REQUIRED", False)

    if not billing_required:
        return api_response(
            {
                "billing_required": False,
                "access_allowed": True,
                "redirect": None,
                "status": None,
            },
            200,
        )

    tenant = get_tenant(required=True)
    tenant = service.sync_subscription_from_stripe(tenant)
    state = service.get_billing_state(tenant)

    response = {
        "billing_required": True,
        # Lets the client remember per tenant which notices were dismissed.
        "tenant_id": str(tenant["_id"]),
        "access_allowed": state["access_allowed"],
        "redirect": state["redirect"],
        "status": state["status"],
        "pricing_url": app.config.get("STRIPE_PRICING_URL", ""),
        "plan_expires_at": state.get("plan_expires_at"),
    }

    if state["status"] == "scheduled":
        for field in (
            "plan_paid_days",
            "plan_scheduled_start",
            "plan_auto_start_at",
            "would_start_at",
            "would_expire_at",
        ):
            response[field] = state[field]
        response.update(prep.status_fields(tenant))

    if state["redirect"] == "extend":
        response["new_event"] = service.is_new_event(state["plan_expires_at"])
        price_id = _extend_price_id(tenant)
        if price_id:
            response["checkout_price_id"] = price_id
        else:
            response["redirect"] = "pricing"

    response["expires_soon"] = service.expires_soon(service.active_plan_expiry(state))
    if response["expires_soon"]:
        price_id = _extend_price_id(tenant)
        if price_id:
            response["checkout_price_id"] = price_id

    sub_status = tenant.get("stripe_subscription_status")
    has_subscription = sub_status in (
        service.ACTIVE_STATUSES | service.RECOVERABLE_STATUSES
    )
    ended_subscription = bool(
        state["redirect"] == "pricing"
        and state["status"] in service.TERMINAL_STATUSES
        and tenant.get("stripe_subscription_id")
    )
    # A time-limited plan (not started, active or expired) or an ended
    # subscription: both may start a subscription from the in-app plan picker.
    response["can_choose_plan"] = not has_subscription and bool(
        state.get("plan_expires_at")
        or state["status"] == "scheduled"
        or ended_subscription
    )
    response["can_resubscribe"] = (
        ended_subscription and state["status"] in service.FORMER_SUBSCRIBER_STATUSES
    )

    return api_response(response, 200)


@billing_blueprint.route("/api/billing/plans", methods=["GET"])
def subscription_plans():
    stripe_key, error = _require_stripe()
    if error:
        return error

    if not get_tenant(required=False):
        return api_error("Authentication required", 401)

    stripe.api_key = stripe_key
    try:
        plans = service.list_subscription_plans()
    except stripe.error.StripeError as e:
        logger.error("Stripe plans error: %s", e)
        return api_error("Unable to load plans. Please try again later.", 502)

    return api_response({"plans": plans}, 200)


@billing_blueprint.route("/api/billing/start-coverage", methods=["POST"])
def start_coverage():
    """Start the days of the tenant's paid, not started time-limited plan now.

    Answers 200 with the expiry, and ``started`` False when the plan had
    already started, so a repeated click is harmless. 400 when there is no
    paid plan to start, 403 for a user without the billing privilege.
    """
    if not app.config.get("STRIPE_BILLING_REQUIRED", False):
        return api_error("Billing is not enabled", 400)
    if not current_user_has_privilege(prep.BILLING_PRIVILEGE):
        return api_error("Only users who manage billing can start the plan", 403)

    tenant = get_tenant(required=True)
    expires_at, started = service.start_coverage(tenant["_id"], "requested")
    if expires_at is None:
        return api_error("There is no paid plan to start", 400)

    return api_response({"plan_expires_at": expires_at, "started": started}, 200)


@billing_blueprint.route("/api/billing/checkout", methods=["POST"])
def create_checkout_session():
    """Create a Stripe Checkout session for subscribing to or purchasing a plan.

    Uses mode="payment" for time-limited plans (Go) and mode="subscription"
    for recurring plans (Solo, Team).

    Request body:
        {"price_id": "price_...", "return_url": "https://..."}
    """
    stripe_key, error = _require_stripe()
    if error:
        return error

    data = request.get_json(silent=True) or {}
    price_id = data.get("price_id")
    return_url = data.get("return_url", request.host_url)

    if not price_id:
        return api_error("price_id is required", 400)

    error = _require_terms_acceptance()
    if error:
        return error

    tenant, error = _get_tenant_for_request()
    if error:
        return error

    stripe.api_key = stripe_key
    return _checkout_response(tenant, price_id, return_url)


@billing_blueprint.route("/api/billing/resubscribe", methods=["POST"])
def resubscribe():
    stripe_key, error = _require_stripe()
    if error:
        return error

    data = request.get_json(silent=True) or {}
    return_url = data.get("return_url", request.host_url)

    error = _require_terms_acceptance()
    if error:
        return error

    tenant, error = _get_tenant_for_request()
    if error:
        return error

    subscription_id = tenant.get("stripe_subscription_id")
    if (
        not subscription_id
        or tenant.get("stripe_subscription_status")
        not in service.FORMER_SUBSCRIBER_STATUSES
    ):
        return api_error("There is no ended subscription to start again", 400)

    stripe.api_key = stripe_key
    try:
        price_id = service.resolve_resubscribe_price_id(subscription_id)
    except stripe.error.StripeError as e:
        logger.error("Stripe resubscribe price error for %s: %s", subscription_id, e)
        return api_error("Unable to create checkout session", 502)

    if not price_id:
        return api_error(
            "Your previous plan is no longer available. Choose a plan.", 400
        )

    return _checkout_response(tenant, price_id, return_url)


def _checkout_response(tenant, price_id, return_url):
    """Needs ``stripe.api_key`` set and a Stripe Customer on the tenant."""
    try:
        price = stripe.Price.retrieve(price_id, expand=["product"])
        product = price.get("product", {})
        metadata = product.get("metadata", {}) if isinstance(product, dict) else {}
        level = metadata.get("subscription_level")

        if not level or level not in service.VALID_LEVELS:
            return api_error("Invalid plan", 400)
    except stripe.error.StripeError:
        return api_error("Invalid price_id", 400)

    # Stripe still returns archived prices but rejects them at checkout.
    if not price.get("active"):
        return api_error("This plan is no longer available", 400)

    duration_days = service.get_plan_duration_days(metadata)
    is_one_time = duration_days is not None
    sub_status = tenant.get("stripe_subscription_status")

    if sub_status in service.ACTIVE_STATUSES and is_one_time:
        return api_error("You already have an active subscription", 400)

    if not is_one_time:
        error = _refuse_second_subscription(tenant)
        if error:
            return error

    try:
        checkout_mode = "payment" if is_one_time else "subscription"
        session_params = {
            "customer": tenant["stripe_customer_id"],
            "mode": checkout_mode,
            "line_items": [{"price": price_id, "quantity": 1}],
            "success_url": _checkout_success_url(return_url),
            "cancel_url": return_url,
            "allow_promotion_codes": True,
        }
        if is_one_time:
            session_params["invoice_creation"] = {"enabled": True}

        session = stripe.checkout.Session.create(**session_params)
        return api_response({"url": session.url}, 200)
    except stripe.error.StripeError as e:
        logger.error("Stripe Checkout error: %s", e)
        return api_error("Unable to create checkout session", 500)


def _refuse_second_subscription(tenant):
    """Also asks Stripe, because our data is old until the webhook arrives."""
    sub_status = tenant.get("stripe_subscription_status")
    if sub_status in service.RECOVERABLE_STATUSES:
        return api_error(
            "Your subscription has a payment issue. "
            "Fix the payment in Manage subscription.",
            400,
        )

    try:
        subscribed = sub_status in service.ACTIVE_STATUSES or (
            service.has_open_subscription(tenant["stripe_customer_id"])
        )
    except stripe.error.StripeError as e:
        logger.error("Stripe subscription check error: %s", e)
        return api_error("Unable to create checkout session", 502)

    if subscribed:
        return api_error(
            "You already have an active subscription. "
            "Use Manage subscription to change it.",
            400,
        )
    return None


@billing_blueprint.route("/api/billing/extend", methods=["POST"])
def extend_plan():
    stripe_key, error = _require_stripe()
    if error:
        return error

    data = request.get_json(silent=True) or {}
    return_url = data.get("return_url", request.host_url)

    error = _require_terms_acceptance()
    if error:
        return error

    tenant, error = _get_tenant_for_request()
    if error:
        return error

    if not service.get_billing_state(tenant).get("plan_expires_at"):
        return api_error("There is no plan to extend", 400)

    price_id = _extend_price_id(tenant)
    if not price_id:
        return api_error(
            "This plan can no longer be extended. Please contact support.", 400
        )

    stripe.api_key = stripe_key
    return _checkout_response(tenant, price_id, return_url)


@billing_blueprint.route("/api/billing/portal", methods=["POST"])
def create_portal_session():
    """Create a Stripe Customer Portal session.

    Request body (optional):
        {"return_url": "https://..."}
    """
    stripe_key, error = _require_stripe()
    if error:
        return error

    data = request.get_json(silent=True) or {}
    return_url = data.get("return_url", request.host_url)

    tenant, error = _get_tenant_for_request()
    if error:
        return error

    stripe.api_key = stripe_key
    try:
        session = stripe.billing_portal.Session.create(
            customer=tenant["stripe_customer_id"],
            return_url=return_url,
        )
        return api_response({"url": session.url}, 200)
    except stripe.error.StripeError as e:
        logger.error("Stripe Portal error: %s", e)
        return api_error("Unable to create portal session", 500)


@billing_blueprint.route("/api/billing/customer-session", methods=["POST"])
def create_customer_session():
    """Create a Stripe Customer Session for embedded components."""
    stripe_key, error = _require_stripe()
    if error:
        return error

    # The pricing table this session unlocks creates Checkout Sessions on
    # Stripe's side, without going through /api/billing/checkout.
    error = _require_terms_acceptance()
    if error:
        return error

    tenant, error = _get_tenant_for_request()
    if error:
        return error

    stripe.api_key = stripe_key
    # TODO: Replace with stripe.CustomerSession.create() once available in
    # our pinned stripe SDK version. The APIRequestor is an internal API
    # that may break on library upgrades.
    try:
        resp, _ = stripe.api_requestor.APIRequestor().request(
            "post",
            "/v1/customer_sessions",
            {
                "customer": tenant["stripe_customer_id"],
                "components[pricing_table][enabled]": "true",
            },
        )
        data = json.loads(resp.body)

        return api_response(
            {
                "client_secret": data["client_secret"],
            },
            200,
        )
    except stripe.error.StripeError as e:
        logger.error("Customer session error: %s", e)
        return api_error("Unable to create customer session", 500)


@billing_blueprint.route("/api/billing/webhook", methods=["POST"])
def stripe_webhook():
    """Receive Stripe webhook events."""
    return handle_webhook()
