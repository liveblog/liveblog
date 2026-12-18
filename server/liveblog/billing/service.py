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
    GO_NEW_EVENT_GAP_DAYS,
    GO_PREP_CAP_DAYS,
    GO_PREP_CAP_WARNING_DAYS,
    STRIPE_BILLABLE_LEVELS,
    SUBSCRIPTION_LEVEL_GO,
    SUBSCRIPTION_LEVEL_SOLO,
)

logger = logging.getLogger(__name__)

VALID_LEVELS = STRIPE_BILLABLE_LEVELS

SUBSCRIPTION_PLAN_LEVELS = VALID_LEVELS - {SUBSCRIPTION_LEVEL_GO}

PLAN_INTERVALS = ("month", "year")

# Subscription statuses that allow full access to the app.
ACTIVE_STATUSES = {"active", "trialing", "past_due"}

# Statuses where the user has a Stripe relationship but needs
# to fix payment — redirect to Customer Portal.
RECOVERABLE_STATUSES = {"incomplete", "unpaid", "paused"}

# Terminal statuses — subscription is gone.
TERMINAL_STATUSES = {"canceled", "incomplete_expired"}

# Not `incomplete_expired`: its first payment failed, so the plan never started.
FORMER_SUBSCRIBER_STATUSES = {"canceled"}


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
    """``unit_amount`` is in the smallest currency unit. Needs ``stripe.api_key`` set."""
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

        # Tiered and custom prices have no single amount.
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
    """Uses a similar active price when the old one is archived.

    Needs ``stripe.api_key`` set.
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
    """Asks Stripe, because the webhook may not have arrived yet.

    Needs ``stripe.api_key`` set.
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
    """The tenant kept changing while a purchase was being applied."""


def _new_prep_period(now, duration_days):
    """Tenant fields of a purchase that opens a preparation period. Everything
    a previous period or plan left behind is cleared, so its counters, start,
    expiry and schedule do not carry over."""
    return {
        "plan_paid_at": now,
        "plan_paid_days": duration_days,
        "plan_started_at": None,
        "plan_expires_at": None,
        "plan_scheduled_start": None,
        "go_prep_published_posts": 0,
        "go_prep_edits": 0,
        "go_prep_post_ids": [],
        "go_prep_last_edit": None,
        "go_prep_warning_sent_for": None,
    }


def fulfil_time_limited_plan(tenant_id, session_id, level, price_id, duration_days):
    """Apply a paid Checkout Session once. False when it was already applied.

    The first purchase of a tenant that never had such a plan only records the
    paid days: the plan starts later (see ``start_coverage``). So does a
    purchase made more than ``GO_NEW_EVENT_GAP_DAYS`` after the previous plan
    expired, which opens a new preparation period. A purchase while the plan
    has not started adds to the paid days. Otherwise it adds ``duration_days``
    to an expiry still in the future, or counts from now. A subscriber never
    opens a preparation period.
    The update only matches while the session is not yet recorded and the plan
    fields and subscription status are still the ones it was computed from, so
    a redelivered event changes nothing and two sessions paid at the same
    moment both count.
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

        now = utcnow()
        subscribed = tenant.get("stripe_subscription_status") in ACTIVE_STATUSES
        existing_expiry = tenant.get("plan_expires_at")
        paid_days = tenant.get("plan_paid_days")

        if is_awaiting_start(tenant):
            due = plan_start_at(tenant)
            if due is not None and due <= now:
                start_coverage(tenant_id, "purchase")
                continue
            changes = {"plan_paid_days": paid_days + duration_days}
            outcome = "{} paid days, not started".format(changes["plan_paid_days"])
        elif not subscribed and (
            not existing_expiry or is_new_event(existing_expiry, now)
        ):
            changes = _new_prep_period(now, duration_days)
            outcome = "{} paid days, not started".format(duration_days)
        else:
            base = existing_expiry if existing_expiry and existing_expiry > now else now
            changes = {"plan_expires_at": base + datetime.timedelta(days=duration_days)}
            outcome = "plan_expires_at {} ({} days from {})".format(
                changes["plan_expires_at"], duration_days, base
            )

        changes["_updated"] = now
        if subscribed:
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
                "plan_paid_days": paid_days,
                "plan_started_at": tenant.get("plan_started_at"),
                "stripe_subscription_status": tenant.get("stripe_subscription_status"),
            },
            update={
                "$set": changes,
                "$push": {"fulfilled_checkout_sessions": session_id},
            },
        )
        if updated:
            logger.info(
                "Tenant %s plan updated by %s: %s", tenant_id, session_id, outcome
            )
            if "plan_paid_at" in changes:
                recompute_scheduled_start(tenant_id)
            return True

    raise PlanFulfilmentConflict(
        "Could not apply checkout session {} to tenant {}".format(session_id, tenant_id)
    )


def is_time_limited_plan_active(tenant):
    """Check if a tenant has an active time-limited plan (not expired)."""
    expires = tenant.get("plan_expires_at")
    return expires is not None and expires > utcnow()


def active_plan_expiry(state):
    """None with a subscription, even if an old ``plan_expires_at`` is still stored."""
    if state["access_allowed"]:
        return state.get("plan_expires_at")
    return None


def expiry_warning_window():
    from flask import current_app

    hours = current_app.config.get("GO_EXPIRY_WARNING_HOURS", GO_EXPIRY_WARNING_HOURS)
    return datetime.timedelta(hours=hours)


def expires_soon(expiry):
    return expiry is not None and expiry - utcnow() <= expiry_warning_window()


def _config(name, default):
    from flask import current_app

    return current_app.config.get(name, default)


def prep_cap():
    return datetime.timedelta(days=_config("GO_PREP_CAP_DAYS", GO_PREP_CAP_DAYS))


def new_event_gap():
    days = _config("GO_NEW_EVENT_GAP_DAYS", GO_NEW_EVENT_GAP_DAYS)
    return datetime.timedelta(days=days)


def is_new_event(expired_at, now=None):
    """Whether a purchase now, for a plan that expired at ``expired_at``,
    opens a new preparation period instead of extending."""
    return (now or utcnow()) - expired_at > new_event_gap()


def prep_cap_warning_window():
    days = _config("GO_PREP_CAP_WARNING_DAYS", GO_PREP_CAP_WARNING_DAYS)
    return datetime.timedelta(days=days)


def is_awaiting_start(tenant):
    """Whether the tenant paid for a time-limited plan whose days have not
    been started yet, ignoring when it will start by itself."""
    return bool(tenant.get("plan_paid_at")) and not tenant.get("plan_started_at")


def plan_auto_start_at(tenant):
    """When a paid, not started plan starts at the latest."""
    return tenant["plan_paid_at"] + prep_cap()


def plan_start_at(tenant):
    """When a paid, not started plan starts by itself: its scheduled start or
    the prep cap, whichever comes first. None when it is not waiting to start,
    or while an active subscription pauses the wait (see
    ``_restart_wait_after_subscription``).
    """
    if not is_awaiting_start(tenant):
        return None
    if tenant.get("stripe_subscription_status") in ACTIVE_STATUSES:
        return None
    auto_start = plan_auto_start_at(tenant)
    scheduled = tenant.get("plan_scheduled_start")
    return min(scheduled, auto_start) if scheduled else auto_start


def resolve_plan_expiry(tenant, now=None):
    """The tenant's ``plan_expires_at``, counting a start that is due but not
    saved yet. None while the plan has not started."""
    starts_at = plan_start_at(tenant)
    if starts_at is None:
        return tenant.get("plan_expires_at")
    if starts_at > (now or utcnow()):
        return None
    return starts_at + datetime.timedelta(days=tenant["plan_paid_days"])


def coverage_window(tenant, now=None):
    """``(started_at, expires_at)`` that starting the paid days at ``now``
    gives: a start that is already due keeps its time."""
    now = now or utcnow()
    due = plan_start_at(tenant)
    started_at = min(now, due) if due else now
    return started_at, started_at + datetime.timedelta(days=tenant["plan_paid_days"])


def go_prep_state(tenant, now=None):
    """Details of a paid time-limited plan that has not started, or None.

    None as well for a tenant with an active subscription, which decides
    access on its own, and once the start is due, even if not saved yet.
    """
    if not tenant or tenant.get("stripe_subscription_status") in ACTIVE_STATUSES:
        return None
    starts_at = plan_start_at(tenant)
    now = now or utcnow()
    if starts_at is None or starts_at <= now:
        return None
    would_start_at, would_expire_at = coverage_window(tenant, now)
    return {
        "plan_paid_days": tenant["plan_paid_days"],
        "plan_scheduled_start": tenant.get("plan_scheduled_start"),
        "plan_auto_start_at": plan_auto_start_at(tenant),
        "would_start_at": would_start_at,
        "would_expire_at": would_expire_at,
    }


def start_coverage(tenant_id, reason):
    """Start the days of a paid, not started time-limited plan.

    The plan starts now, or at its scheduled start or prep cap when that has
    already passed, so a late call does not move a start that was due. Only
    the first call starts it; the update matches only while the plan fields
    are still the ones the expiry was computed from, so a purchase applied at
    the same moment is not lost.
    Returns ``(plan_expires_at, started)``: ``started`` is True only for the
    call that started the plan. ``plan_expires_at`` is None when the tenant has
    no paid plan to start.
    """
    tenant_id = _ensure_object_id(tenant_id)
    tenants_service = get_resource_service("tenants")

    for _ in range(FULFIL_ATTEMPTS):
        tenant = tenants_service.find_one(req=None, _id=tenant_id)
        if not tenant:
            raise LookupError("Tenant {} not found".format(tenant_id))
        if not is_awaiting_start(tenant):
            return tenant.get("plan_expires_at"), False

        now = utcnow()
        started_at, expires_at = coverage_window(tenant, now)
        updated = tenants_service.find_and_modify(
            query={
                "_id": tenant_id,
                "plan_started_at": None,
                "plan_paid_at": tenant["plan_paid_at"],
                "plan_paid_days": tenant["plan_paid_days"],
                "plan_scheduled_start": tenant.get("plan_scheduled_start"),
            },
            update={
                "$set": {
                    "plan_started_at": started_at,
                    "plan_expires_at": expires_at,
                    "_updated": now,
                }
            },
        )
        if updated:
            logger.info(
                "Tenant %s plan started at %s (%s), expires at %s",
                tenant_id,
                started_at,
                reason,
                expires_at,
            )
            return expires_at, True

    raise PlanFulfilmentConflict(
        "Could not start the plan of tenant {}".format(tenant_id)
    )


def _persist_due_start(tenant):
    """Save a plan start that became due without anyone starting it.

    Best effort: readers derive the start from the timestamps anyway.
    """
    if not tenant.get("_id"):
        return
    try:
        start_coverage(tenant["_id"], "due")
    except Exception:
        logger.exception("Could not save the plan start of tenant %s", tenant["_id"])


def _billing_required():
    return bool(_config("STRIPE_BILLING_REQUIRED", False))


def _as_utc(value):
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=datetime.timezone.utc)


def _earliest_coverage_start(tenant_id, after, until):
    from flask import current_app

    blogs = current_app.data.driver.db["blogs"]
    blog = blogs.find_one(
        {
            "tenant_id": tenant_id,
            "blog_status": "open",
            "start_date": {"$gt": after, "$lte": until},
        },
        projection={"start_date": 1},
        sort=[("start_date", 1)],
    )
    return _as_utc(blog["start_date"]) if blog else None


def recompute_scheduled_start(tenant_id):
    """Set ``plan_scheduled_start`` of a paid plan waiting to start to the
    earliest future coverage start among the tenant's open blogs.

    Starts after the prep cap are left out: the cap comes first. A tenant
    whose start is already due keeps its schedule, so the start that was due
    is not moved by a later blog change.
    """
    if not tenant_id or not _billing_required():
        return
    tenant_id = _ensure_object_id(tenant_id)
    tenants_service = get_resource_service("tenants")
    tenant = tenants_service.find_one(req=None, _id=tenant_id)
    now = utcnow()
    prep = go_prep_state(tenant, now)
    if not prep:
        return

    current = prep["plan_scheduled_start"]
    scheduled = _earliest_coverage_start(tenant_id, now, prep["plan_auto_start_at"])
    if scheduled == current:
        return

    updated = tenants_service.find_and_modify(
        query={
            "_id": tenant_id,
            "plan_started_at": None,
            "plan_paid_at": tenant["plan_paid_at"],
            "plan_scheduled_start": {"$eq": current, "$gt": now} if current else None,
            "stripe_subscription_status": {"$nin": list(ACTIVE_STATUSES)},
        },
        update={"$set": {"plan_scheduled_start": scheduled, "_updated": now}},
    )
    if updated:
        logger.info(
            "Tenant %s plan start scheduled for %s from its blogs", tenant_id, scheduled
        )


def _restart_wait_after_subscription(tenant, new_status):
    """Changes that restart the wait of a paid, not started plan when the
    subscription that paused it ends.

    While a subscription is active the paid days are not used and nothing
    starts them by itself. When it ends, the wait starts over: the prep cap
    counts from then, so a cap or scheduled start that passed during the
    subscription does not start, and expire, the plan at once.
    """
    if (
        not tenant
        or not is_awaiting_start(tenant)
        or tenant.get("stripe_subscription_status") not in ACTIVE_STATUSES
        or new_status in ACTIVE_STATUSES
    ):
        return {}
    return {"plan_paid_at": utcnow(), "plan_scheduled_start": None}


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
    if status not in ACTIVE_STATUSES and tenant and is_awaiting_start(tenant):
        updates["subscription_level"] = SUBSCRIPTION_LEVEL_GO
    restart = _restart_wait_after_subscription(tenant, status)
    updates.update(restart)
    tenants_service.system_update(tenant_id, updates, tenant)
    logger.info(
        "Tenant %s subscription updated: level=%s status=%s",
        tenant_id,
        level,
        status,
    )
    if restart:
        recompute_scheduled_start(tenant_id)


def reset_tenant_subscription(tenant_id):
    """Mark a tenant's subscription as canceled.

    We intentionally reset ``subscription_level`` to ``solo`` because the
    field is used as the tenant's current entitlement level across the app,
    not as billing history. We keep ``stripe_subscription_id`` so the last
    Stripe subscription remains traceable for support/debugging. A tenant
    with paid Go days not started yet is back on those, so it gets the Go
    level instead.
    """
    tenant_id = _ensure_object_id(tenant_id)
    tenants_service = get_resource_service("tenants")
    tenant = tenants_service.find_one(req=None, _id=tenant_id)
    level = (
        SUBSCRIPTION_LEVEL_GO
        if tenant and is_awaiting_start(tenant)
        else SUBSCRIPTION_LEVEL_SOLO
    )
    restart = _restart_wait_after_subscription(tenant, "canceled")
    updates = {"subscription_level": level, "stripe_subscription_status": "canceled"}
    updates.update(restart)
    tenants_service.system_update(tenant_id, updates, tenant)
    logger.info("Tenant %s subscription reset to %s", tenant_id, level)
    if restart:
        recompute_scheduled_start(tenant_id)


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
        - status (str|None): the Stripe subscription status, or "active",
          "expired" or "scheduled" (paid, not started) for Go plans
        - plan_expires_at (str|None): ISO datetime for Go plans
        - plan_paid_days, plan_scheduled_start, plan_auto_start_at,
          would_start_at, would_expire_at: only for "scheduled", see
          ``go_prep_state``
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

    # Checked before the time-limited plan because plan_expires_at is kept
    # after a Go tenant moves to a subscription.
    if sub_status in ACTIVE_STATUSES:
        return {
            "access_allowed": True,
            "redirect": None,
            "status": sub_status,
            "plan_expires_at": None,
        }

    now = utcnow()
    prep = go_prep_state(tenant, now)
    if prep:
        state = {
            "access_allowed": True,
            "redirect": None,
            "status": "scheduled",
            "plan_expires_at": None,
        }
        state.update(prep)
        return state

    expires = resolve_plan_expiry(tenant, now)
    if expires and is_awaiting_start(tenant):
        _persist_due_start(tenant)

    if expires and expires > now:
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

    # Former subscribers get Resubscribe, even if they also bought Go.
    if sub_id and sub_status in FORMER_SUBSCRIBER_STATUSES:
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
