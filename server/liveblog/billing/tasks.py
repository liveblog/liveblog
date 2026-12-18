import logging

from flask import current_app as app, render_template
from superdesk import get_resource_service
from superdesk.celery_app import celery
from superdesk.emails import send_email
from superdesk.utc import utcnow

from liveblog.tenancy.celery import SystemTask
from . import prep, service

logger = logging.getLogger(__name__)


@celery.task(base=SystemTask)
def send_go_expiry_reminders():
    """Sent once per expiry date, so again after an extension."""
    if not app.config.get("STRIPE_BILLING_REQUIRED"):
        return

    now = utcnow()
    tenants_service = get_resource_service("tenants")
    candidates = tenants_service.get_from_mongo(
        req=None,
        lookup={
            "plan_expires_at": {
                "$gt": now,
                "$lte": now + service.expiry_warning_window(),
            }
        },
    )

    for tenant in candidates:
        expiry = service.active_plan_expiry(service.get_billing_state(tenant))
        if not expiry or tenant.get("go_expiry_reminder_sent_for") == expiry:
            continue

        owner = _owner(tenant)
        if not owner:
            continue

        # Marked before sending, so two runs cannot email twice.
        claimed = tenants_service.find_and_modify(
            query={
                "_id": tenant["_id"],
                "plan_expires_at": expiry,
                "go_expiry_reminder_sent_for": {"$ne": expiry},
            },
            update={"$set": {"go_expiry_reminder_sent_for": expiry}},
        )
        if claimed:
            _send_reminder(owner["email"], expiry)
            logger.info("Sent plan expiry reminder for tenant %s", tenant["_id"])


@celery.task(base=SystemTask)
def process_go_plan_starts():
    """Save plan starts that became due and warn before an automatic start.

    Access is derived from the timestamps, so this only keeps the stored
    ``plan_expires_at`` right for tenants nobody looked at. The warning goes
    to the owner once, when the prep cap is close and no earlier scheduled
    start applies.
    """
    if not app.config.get("STRIPE_BILLING_REQUIRED"):
        return

    tenants_service = get_resource_service("tenants")
    candidates = tenants_service.get_from_mongo(
        req=None,
        lookup={"plan_paid_at": {"$ne": None}, "plan_started_at": None},
    )

    for tenant in candidates:
        now = utcnow()
        starts_at = service.plan_start_at(tenant)
        if starts_at is None:
            continue
        if starts_at <= now:
            try:
                service.start_coverage(tenant["_id"], "due")
            except service.PlanFulfilmentConflict:
                logger.exception("Could not start the plan of tenant %s", tenant["_id"])
            continue

        try:
            if not prep.count_posts_gone_live(tenant):
                continue
        except Exception:
            logger.exception(
                "Could not count the posts gone live of tenant %s", tenant["_id"]
            )
            continue

        auto_start = service.plan_auto_start_at(tenant)
        if (
            starts_at != auto_start
            or auto_start - now > service.prep_cap_warning_window()
            or tenant.get("go_prep_warning_sent_for") == auto_start
            or service.get_billing_state(tenant)["status"] != "scheduled"
        ):
            continue

        owner = _owner(tenant)
        if not owner:
            continue

        claimed = tenants_service.find_and_modify(
            query={
                "_id": tenant["_id"],
                "plan_started_at": None,
                "plan_scheduled_start": tenant.get("plan_scheduled_start"),
                "go_prep_warning_sent_for": {"$ne": auto_start},
            },
            update={"$set": {"go_prep_warning_sent_for": auto_start}},
        )
        if claimed:
            _send_start_warning(owner["email"], auto_start, tenant["plan_paid_days"])
            logger.info("Sent plan auto start warning for tenant %s", tenant["_id"])


def _owner(tenant):
    owner_id = tenant.get("owner_user_id")
    owner = (
        get_resource_service("users").find_one(req=None, _id=owner_id)
        if owner_id
        else None
    )
    if not owner or not owner.get("email"):
        logger.warning(
            "No owner email for tenant %s, plan email skipped", tenant["_id"]
        )
        return None
    return owner


def _send_reminder(email, expiry):
    context = {
        "app_name": app.config["APPLICATION_NAME"],
        "expires_at": expiry.strftime("%d %B %Y, %H:%M UTC"),
        "url": app.config["CLIENT_URL"],
    }
    send_email.delay(
        subject=render_template("go_expiry_reminder_subject.txt", **context),
        sender=app.config["ADMINS"][0],
        recipients=[email],
        text_body=render_template("go_expiry_reminder.txt", **context),
        html_body=render_template("go_expiry_reminder.html", **context),
    )


def _send_start_warning(email, starts_at, days):
    context = {
        "app_name": app.config["APPLICATION_NAME"],
        "starts_at": starts_at.strftime("%d %B %Y, %H:%M UTC"),
        "days": days,
        "url": app.config["CLIENT_URL"],
    }
    send_email.delay(
        subject=render_template("go_start_reminder_subject.txt", **context),
        sender=app.config["ADMINS"][0],
        recipients=[email],
        text_body=render_template("go_start_reminder.txt", **context),
        html_body=render_template("go_start_reminder.html", **context),
    )
