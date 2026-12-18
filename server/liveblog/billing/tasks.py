import logging

from flask import current_app as app, render_template
from superdesk import get_resource_service
from superdesk.celery_app import celery
from superdesk.emails import send_email
from superdesk.utc import utcnow

from liveblog.tenancy.celery import SystemTask
from . import service

logger = logging.getLogger(__name__)


@celery.task(base=SystemTask)
def send_go_expiry_reminders():
    """Email the owner of each tenant whose time-limited plan ends soon.

    Sent once per expiry: an extension moves the expiry and arms it again.
    """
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

        # Claimed before sending, so overlapping runs cannot email twice.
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


def _owner(tenant):
    owner_id = tenant.get("owner_user_id")
    owner = (
        get_resource_service("users").find_one(req=None, _id=owner_id)
        if owner_id
        else None
    )
    if not owner or not owner.get("email"):
        logger.warning(
            "No owner email for tenant %s, plan expiry reminder skipped", tenant["_id"]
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
