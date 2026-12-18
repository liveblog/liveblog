"""
Schema definition for the tenants resource.

Tenants represent isolated workspaces in the multi-tenant LiveBlog system.
Each tenant has its own isolated set of blogs, posts, items, and other
resources.

NOTE: Consider adding a `status` field to the tenant lifecycle:

    "status": {
        "type": "string",
        "allowed": ["pending", "active", "suspended", "deactivated"],
        "default": "pending",
    }

This would unify multiple concerns into a single state machine:

    pending      -> Registration complete, no active subscription yet.
                    Tenant exists but access is limited.
                    Transitions to "active" when Stripe subscription
                    reaches "active" or "trialing" status.

    active       -> Subscription is healthy, full access.
                    This is where the tenant spends most of its life.

    suspended    -> Payment issue (Stripe: past_due, unpaid, incomplete).
                    Access could be read-only or blocked, with a banner
                    prompting the user to fix payment via Customer Portal.
                    Transitions back to "active" when payment is resolved,
                    or to "deactivated" after a grace period.

    deactivated  -> Subscription cancelled or expired.
                    Access fully blocked. Data retained for a configurable
                    period before permanent deletion.

Benefits:
- Server-side billing enforcement (the TODO in billing/__init__.py)
  becomes a simple check: tenant.status != "active" -> 403.
- Decouples billing state from access control — the status field is
  the single source of truth for "can this tenant use the app?"
- Stripe webhook handlers just update status based on subscription
  events, and all enforcement reads from status.
- Supports non-Stripe scenarios: admin can manually suspend a tenant,
  or a tenant can be deactivated for ToS violations.
- The FeaturesService can use status to further restrict features
  (e.g., suspended tenants get read-only access).
"""
from settings import SUBSCRIPTION_LEVELS

tenants_schema = {
    "name": {
        "type": "string",
        "required": True,
        "minlength": 1,
        "maxlength": 100,
        "unique": False,
    },
    "organization_name": {
        "type": "string",
        "maxlength": 200,
        "nullable": True,
    },
    "subscription_level": {
        "type": "string",
        "allowed": SUBSCRIPTION_LEVELS,
        "default": "solo",
    },
    "settings": {"type": "dict", "mapping": {"type": "object", "enabled": False}},
    "owner_user_id": {
        "type": "objectid",
        "nullable": True,
        "data_relation": {"resource": "users", "field": "_id"},
    },
    "plan_expires_at": {"type": "datetime", "nullable": True},
    # Proof that the account agreed to the Terms of Use and the Privacy Policy.
    # Checkout refuses tenants without it. `accepted_at` is only set when the
    # acceptance happened in the app ("registration"); for accounts that
    # agreed on the website ("website") the time is not known.
    "terms_acceptance": {
        "type": "dict",
        "nullable": True,
        "schema": {
            "version": {"type": "string"},
            "source": {"type": "string", "allowed": ["registration", "website"]},
            "accepted_at": {"type": "datetime"},
        },
    },
    # Price ID used for the last one-time plan purchase, used by the "Extend" button.
    # TODO: handle the case where this price is archived in Stripe (validate before checkout)
    "plan_price_id": {"type": "string", "nullable": True},
    # Stops a repeated webhook from adding the days twice. Do not make it nullable:
    # `$push` fails on null.
    "fulfilled_checkout_sessions": {"type": "list", "schema": {"type": "string"}},
    # The expiry date we last sent a reminder for.
    "go_expiry_reminder_sent_for": {"type": "datetime", "nullable": True},
    # A first time-limited plan purchase, or one made more than
    # `GO_NEW_EVENT_GAP_DAYS` after the previous plan expired, is "paid, not
    # started": the payment time and the paid days are stored, the previous
    # start and expiry are cleared and `plan_expires_at` stays empty until the
    # plan starts (`billing.service.start_coverage`). `plan_paid_days` is not
    # updated by purchases made after the start. An active subscription
    # pauses the wait; when it ends `plan_paid_at` moves to that moment, so the
    # prep cap counts from there.
    "plan_paid_at": {"type": "datetime", "nullable": True},
    "plan_paid_days": {"type": "integer", "nullable": True},
    # Earliest future coverage start among the tenant's open blogs, kept while
    # the plan has not started. The plan starts then, unless started earlier.
    "plan_scheduled_start": {"type": "datetime", "nullable": True},
    "plan_started_at": {"type": "datetime", "nullable": True},
    # The automatic start the owner was warned about by email.
    "go_prep_warning_sent_for": {"type": "datetime", "nullable": True},
    # What the tenant showed readers before the plan started, see
    # `liveblog.billing.prep`. Only ever increased within a preparation period;
    # a new one starts from zero.
    "go_prep_published_posts": {"type": "integer"},
    "go_prep_post_ids": {"type": "list", "schema": {"type": "string"}},
    "go_prep_edits": {"type": "integer"},
    # The last counted edit, {"post": id, "at": datetime}.
    "go_prep_last_edit": {"type": "dict", "nullable": True},
    "stripe_customer_id": {
        "type": "string",
        "nullable": True,
    },
    "stripe_subscription_id": {
        "type": "string",
        "nullable": True,
    },
    "stripe_subscription_status": {
        "type": "string",
        "nullable": True,
        "allowed": [
            None,
            "active",
            "trialing",
            "past_due",
            "canceled",
            "unpaid",
            "incomplete",
            "incomplete_expired",
            "paused",
        ],
    },
}
