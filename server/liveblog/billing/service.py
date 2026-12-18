"""
Billing service — business logic for subscription management.

Handles subscription state resolution, tenant updates from Stripe events,
and billing status checks for access gating.
"""
import datetime
import logging
import stripe

from bson import ObjectId
from superdesk import get_resource_service
from superdesk.utc import utcnow
from settings import (
    GO_EXPIRY_WARNING_HOURS,
    STRIPE_BILLABLE_LEVELS,
    SUBSCRIPTION_LEVEL_GO,
)

logger = logging.getLogger(__name__)

VALID_LEVELS = STRIPE_BILLABLE_LEVELS

# Levels sold as recurring subscriptions, offered in the in-app plan picker.
SUBSCRIPTION_PLAN_LEVELS = VALID_LEVELS - {SUBSCRIPTION_LEVEL_GO}

PLAN_INTERVALS = ("month", "year")

# Subscription statuses that allow full access to the app.
ACTIVE_STATUSES = {"active", "trialing", "past_due"}

# Statuses where the user has a Stripe relationship but needs
# to fix payment — redirect to Customer Portal.
RECOVERABLE_STATUSES = {"incomplete", "unpaid", "paused"}

# Terminal statuses — subscription is gone.
TERMINAL_STATUSES = {"canceled", "incomplete_expired"}


def _ensure_object_id(id_value):
    """Ensure an ID is a BSON ObjectId.

    Elasticsearch returns _id as a string, but MongoDB requires ObjectId
    for update queries to match documents. Without this conversion,
    system_update silently no-ops (zero documents matched).
    """
    if isinstance(id_value, ObjectId):
        return id_value
    return ObjectId(id_value)


def get_subscription_level(subscription):
    """Extract subscription level from a Stripe Subscription object.

    Reads the `subscription_level` metadata key from the Product
    attached to the first line item. Returns None if not found
    or not a valid level.
    """
    items = subscription.get("items", {}).get("data", [])
    if not items:
        return None

    product = items[0].get("price", {}).get("product", {})

    if isinstance(product, dict):
        metadata = product.get("metadata", {})
    else:
        product_obj = stripe.Product.retrieve(product)
        metadata = product_obj.get("metadata", {})

    level = metadata.get("subscription_level")
    if level and level not in VALID_LEVELS:
        logger.warning("Invalid subscription_level '%s' in product metadata", level)
        return None
    return level


def get_plan_duration_days(metadata):
    """Extract plan duration from Product metadata.

    Returns the number of days as an int, or None for regular subscriptions.
    """
    duration = metadata.get("plan_duration_days")
    if duration:
        try:
            return int(duration)
        except (ValueError, TypeError):
            return None
    return None


def resolve_extend_price_id(price_id):
    """Return an active one-time price to extend a time-limited plan with.

    Uses ``price_id`` (the tenant's last purchased price) while it is active.
    Once it has been archived in Stripe, falls back to the product's current
    default price. Returns None when neither is purchasable as a one-time plan,
    including when the price no longer exists. Other Stripe errors propagate so
    the caller can tell a transient failure from a missing price.
    Expects ``stripe.api_key`` to be set by the caller.
    """
    if not price_id:
        return None

    try:
        price = stripe.Price.retrieve(price_id, expand=["product.default_price"])
    except stripe.error.InvalidRequestError as e:
        if e.code != "resource_missing":
            raise
        logger.warning("Price %s no longer exists in Stripe", price_id)
        return None

    if price.get("active"):
        return price["id"]

    product = price.get("product")
    if not isinstance(product, dict) or not product.get("active"):
        return None

    default_price = product.get("default_price")
    if (
        isinstance(default_price, dict)
        and default_price.get("active")
        and default_price.get("type") == "one_time"
    ):
        return default_price["id"]

    return None


def list_subscription_plans():
    """Return the active recurring prices of the Solo and Team products.

    Each plan is a dict with ``price_id``, ``level``, ``product_name``,
    ``interval``, ``unit_amount`` (in the currency's minor unit) and
    ``currency``. Stripe errors propagate.
    Expects ``stripe.api_key`` to be set by the caller.
    """
    prices = stripe.Price.list(
        active=True, type="recurring", expand=["data.product"], limit=100
    )
    plans = []
    for price in prices.auto_paging_iter():
        product = price.get("product")
        if not isinstance(product, dict) or not product.get("active"):
            continue

        metadata = product.get("metadata") or {}
        level = metadata.get("subscription_level")
        if level not in SUBSCRIPTION_PLAN_LEVELS or get_plan_duration_days(metadata):
            continue

        recurring = price.get("recurring") or {}
        interval = recurring.get("interval")
        if interval not in PLAN_INTERVALS or recurring.get("interval_count", 1) != 1:
            continue

        # Tiered and custom prices have no single amount to show.
        if price.get("unit_amount") is None:
            continue

        plans.append(
            {
                "price_id": price["id"],
                "level": level,
                "product_name": product.get("name", ""),
                "interval": interval,
                "unit_amount": price.get("unit_amount"),
                "currency": price.get("currency", ""),
            }
        )

    plans.sort(
        key=lambda plan: (
            plan["level"],
            plan["product_name"],
            PLAN_INTERVALS.index(plan["interval"]),
            plan["unit_amount"],
        )
    )
    return plans


def _is_subscription_plan_product(product):
    if not isinstance(product, dict) or not product.get("active"):
        return False
    metadata = product.get("metadata") or {}
    return metadata.get(
        "subscription_level"
    ) in SUBSCRIPTION_PLAN_LEVELS and not get_plan_duration_days(metadata)


def _billing_period(price):
    recurring = price.get("recurring") or {}
    return (
        recurring.get("interval"),
        recurring.get("interval_count") or 1,
        price.get("currency"),
    )


def resolve_resubscribe_price_id(subscription_id):
    """Return an active price to start the tenant's ended subscription again.

    Uses the price of the subscription's first item while it is active.
    Once it has been archived in Stripe, falls back to an active recurring
    price of the same product with the same interval, interval count and
    currency, preferring the product's default price. Returns None when there
    is none, when the product is not a Solo or Team plan, or when the
    subscription no longer exists. Other Stripe errors propagate.
    Expects ``stripe.api_key`` to be set by the caller.
    """
    if not subscription_id:
        return None

    try:
        subscription = stripe.Subscription.retrieve(
            subscription_id, expand=["items.data.price.product"]
        )
    except stripe.error.InvalidRequestError as e:
        if e.code != "resource_missing":
            raise
        logger.warning("Subscription %s no longer exists in Stripe", subscription_id)
        return None

    items = (subscription.get("items") or {}).get("data") or []
    if not items:
        return None

    price = items[0].get("price") or {}
    product = price.get("product")
    if not _is_subscription_plan_product(product):
        return None

    if price.get("active"):
        return price["id"]

    period = _billing_period(price)
    candidates = [
        candidate
        for candidate in stripe.Price.list(
            product=product["id"], active=True, type="recurring", limit=100
        ).auto_paging_iter()
        if _billing_period(candidate) == period
    ]
    if not candidates:
        return None

    default_price_id = product.get("default_price")
    for candidate in candidates:
        if candidate["id"] == default_price_id:
            return candidate["id"]
    return candidates[0]["id"]


def has_open_subscription(customer_id):
    """Whether Stripe holds a subscription for the customer that has not ended.

    Catches a subscription the tenant fields do not show yet, such as one
    created by a second Checkout whose webhook has not arrived.
    Stripe errors propagate. Expects ``stripe.api_key`` to be set by the caller.
    """
    subscriptions = stripe.Subscription.list(
        customer=customer_id, status="all", limit=100
    )
    return any(
        subscription.get("status") not in TERMINAL_STATUSES
        for subscription in subscriptions.auto_paging_iter()
    )


def find_tenant_by_customer(customer_id):
    """Find a tenant by Stripe customer ID. Returns None if not found."""
    return get_resource_service("tenants").find_one(
        req=None, stripe_customer_id=customer_id
    )


FULFIL_ATTEMPTS = 5


class PlanFulfilmentConflict(Exception):
    """The tenant's plan expiry kept changing while a purchase was being applied."""


def fulfil_time_limited_plan(tenant_id, session_id, level, price_id, duration_days):
    """Apply a paid Checkout Session for a time-limited plan, once per session.

    Adds ``duration_days`` to an expiry still in the future, otherwise counts
    from now. The update only matches while the session is not yet recorded
    and the expiry and subscription status are still the ones it was computed
    from, so a redelivered event changes nothing and two sessions paid at the
    same moment both count.
    Returns False when the session had already been fulfilled.
    """
    tenant_id = _ensure_object_id(tenant_id)
    tenants_service = get_resource_service("tenants")

    for _ in range(FULFIL_ATTEMPTS):
        tenant = tenants_service.find_one(req=None, _id=tenant_id)
        if not tenant:
            raise LookupError("Tenant {} not found".format(tenant_id))
        if session_id in (tenant.get("fulfilled_checkout_sessions") or []):
            logger.info(
                "Checkout session %s already fulfilled for tenant %s",
                session_id,
                tenant_id,
            )
            return False

        existing_expiry = tenant.get("plan_expires_at")
        now = utcnow()
        base = existing_expiry if existing_expiry and existing_expiry > now else now
        new_expiry = base + datetime.timedelta(days=duration_days)

        changes = {"plan_expires_at": new_expiry, "_updated": now}
        if tenant.get("stripe_subscription_status") in ACTIVE_STATUSES:
            # A pricing table opened through /billing/customer-session creates
            # sessions at Stripe directly, so a subscriber can still pay for a
            # time-limited plan. The subscription keeps deciding the level.
            logger.warning(
                "Tenant %s paid checkout session %s for %s while subscribed; "
                "keeping the subscription level",
                tenant_id,
                session_id,
                level,
            )
        else:
            changes.update({"subscription_level": level, "plan_price_id": price_id})

        updated = tenants_service.find_and_modify(
            query={
                "_id": tenant_id,
                "fulfilled_checkout_sessions": {"$ne": session_id},
                "plan_expires_at": existing_expiry,
                "stripe_subscription_status": tenant.get("stripe_subscription_status"),
            },
            update={
                "$set": changes,
                "$push": {"fulfilled_checkout_sessions": session_id},
            },
        )
        if updated:
            logger.info(
                "Tenant %s plan_expires_at set to %s (%d days from %s) by %s",
                tenant_id,
                new_expiry,
                duration_days,
                base,
                session_id,
            )
            return True

    raise PlanFulfilmentConflict(
        "Could not apply checkout session {} to tenant {}".format(session_id, tenant_id)
    )


def is_time_limited_plan_active(tenant):
    """Check if a tenant has an active time-limited plan (not expired)."""
    expires = tenant.get("plan_expires_at")
    return expires is not None and expires > utcnow()


def active_plan_expiry(state):
    """Expiry of the time-limited plan the tenant is on, None for anything else.

    Takes a ``get_billing_state`` result: ``plan_expires_at`` on the tenant is
    kept after a Go tenant moves to a subscription, so it is not enough alone.
    """
    if state["access_allowed"]:
        return state.get("plan_expires_at")
    return None


def expiry_warning_window():
    from flask import current_app

    hours = current_app.config.get("GO_EXPIRY_WARNING_HOURS", GO_EXPIRY_WARNING_HOURS)
    return datetime.timedelta(hours=hours)


def expires_soon(expiry):
    return expiry is not None and expiry - utcnow() <= expiry_warning_window()


def update_tenant_subscription(tenant_id, subscription):
    """Update a tenant's subscription fields from a Stripe Subscription."""
    level = get_subscription_level(subscription)
    status = subscription.get("status")

    updates = {
        "stripe_subscription_id": subscription.get("id"),
        "stripe_subscription_status": status,
    }
    if level:
        updates["subscription_level"] = level

    tenant_id = _ensure_object_id(tenant_id)
    tenants_service = get_resource_service("tenants")
    tenant = tenants_service.find_one(req=None, _id=tenant_id)
    tenants_service.system_update(tenant_id, updates, tenant)
    logger.info(
        "Tenant %s subscription updated: level=%s status=%s",
        tenant_id,
        level,
        status,
    )


def reset_tenant_subscription(tenant_id):
    """Mark a tenant's subscription as canceled.

    We intentionally reset ``subscription_level`` to ``solo`` because the
    field is used as the tenant's current entitlement level across the app,
    not as billing history. We keep ``stripe_subscription_id`` so the last
    Stripe subscription remains traceable for support/debugging.
    """
    tenant_id = _ensure_object_id(tenant_id)
    tenants_service = get_resource_service("tenants")
    tenant = tenants_service.find_one(req=None, _id=tenant_id)
    tenants_service.system_update(
        tenant_id,
        {
            "subscription_level": "solo",
            "stripe_subscription_status": "canceled",
        },
        tenant,
    )
    logger.info("Tenant %s subscription reset to solo", tenant_id)


def sync_subscription_from_stripe(tenant):
    """Fetch the latest subscription from Stripe and sync to tenant.

    Safety net for missed webhooks. Only calls Stripe when the tenant
    has a customer but subscription data is missing or stale.
    Returns the updated tenant dict.
    """
    customer_id = tenant.get("stripe_customer_id")
    if not customer_id:
        return tenant

    sub_id = tenant.get("stripe_subscription_id")
    sub_status = tenant.get("stripe_subscription_status")

    needs_sync = (not sub_id and not sub_status) or sub_status in TERMINAL_STATUSES
    if not needs_sync:
        return tenant

    try:
        from flask import current_app

        stripe.api_key = current_app.config.get("STRIPE_SECRET_KEY")
        if not stripe.api_key:
            return tenant

        subs = stripe.Subscription.list(customer=customer_id, limit=1)
        if subs.data:
            update_tenant_subscription(tenant["_id"], subs.data[0])
            tenant["stripe_subscription_id"] = subs.data[0].id
            tenant["stripe_subscription_status"] = subs.data[0].status
            level = get_subscription_level(subs.data[0])
            if level:
                tenant["subscription_level"] = level
            logger.info(
                "Synced subscription %s from Stripe for tenant %s",
                subs.data[0].id,
                tenant["_id"],
            )
    except stripe.error.StripeError as e:
        logger.warning("Failed to sync subscription from Stripe: %s", e)

    return tenant


def ensure_stripe_customer(tenant, user_email="", tenant_name=""):
    """Ensure the tenant has a Stripe Customer, creating one if needed.

    Returns (customer_id, error_message). If error_message is not None,
    the caller should return it as an API error.
    """
    if tenant.get("stripe_customer_id"):
        return tenant["stripe_customer_id"], None

    from flask import current_app

    stripe.api_key = current_app.config.get("STRIPE_SECRET_KEY")
    if not stripe.api_key:
        return None, "Billing not configured"

    try:
        customer = stripe.Customer.create(
            email=user_email,
            name=tenant_name or tenant.get("name", ""),
            metadata={"tenant_id": str(tenant["_id"])},
        )
        tenant_id = _ensure_object_id(tenant["_id"])
        get_resource_service("tenants").system_update(
            tenant_id,
            {"stripe_customer_id": customer.id},
            tenant,
        )
        tenant["stripe_customer_id"] = customer.id
        logger.info(
            "Created Stripe customer %s for tenant %s",
            customer.id,
            tenant["_id"],
        )
        return customer.id, None
    except stripe.error.StripeError as e:
        logger.error("Failed to create Stripe customer: %s", e)
        return None, "Unable to set up billing. Please try again."


def get_billing_state(tenant):
    """Determine the billing state for a tenant.

    Returns a dict with:
        - access_allowed (bool): whether the tenant can use the app
        - redirect (str|None): "pricing", "portal", "extend", or None
        - status (str|None): the Stripe subscription status
        - plan_expires_at (str|None): ISO datetime for Go plans
    """
    if not tenant:
        return {
            "access_allowed": False,
            "redirect": "pricing",
            "status": None,
            "plan_expires_at": None,
        }

    sub_status = tenant.get("stripe_subscription_status")
    sub_id = tenant.get("stripe_subscription_id")
    expires = tenant.get("plan_expires_at")

    # Checked before the time-limited plan because plan_expires_at is kept
    # after a Go tenant moves to a subscription.
    if sub_status in ACTIVE_STATUSES:
        return {
            "access_allowed": True,
            "redirect": None,
            "status": sub_status,
            "plan_expires_at": None,
        }

    if expires and expires > utcnow():
        return {
            "access_allowed": True,
            "redirect": None,
            "status": "active",
            "plan_expires_at": expires,
        }

    # Payment issue — fixable via Customer Portal
    if sub_status in RECOVERABLE_STATUSES:
        return {
            "access_allowed": False,
            "redirect": "portal",
            "status": sub_status,
            "plan_expires_at": None,
        }

    # A former subscriber resubscribes, even if they also bought Go once.
    if sub_id and sub_status in TERMINAL_STATUSES:
        return {
            "access_allowed": False,
            "redirect": "pricing",
            "status": sub_status,
            "plan_expires_at": None,
        }

    if expires:
        return {
            "access_allowed": False,
            "redirect": "extend",
            "status": "expired",
            "plan_expires_at": expires,
        }

    # Never subscribed
    if not sub_id and not sub_status:
        return {
            "access_allowed": False,
            "redirect": "pricing",
            "status": None,
            "plan_expires_at": None,
        }

    # Cancelled or expired — need to resubscribe
    return {
        "access_allowed": False,
        "redirect": "pricing",
        "status": sub_status,
        "plan_expires_at": None,
    }
