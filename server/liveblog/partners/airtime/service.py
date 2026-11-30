"""
Airtime station operations behind the partner API routes.

A station is a blog carrying an `airtime` sub-document with the station
state (`station_id`, `account_id`, `status`, `delete_after`).
"""

import contextlib
import datetime
import hashlib
import logging
import re
import secrets

import flask
from flask import current_app as app
from pymongo import ReturnDocument
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError
from superdesk.utc import utcnow
from superdesk.utils import get_random_string
from werkzeug.exceptions import Conflict

from liveblog.billing.service import BILLING_PROVIDER_AIRTIME
from liveblog.auth.sessions import create_session, session_response
from liveblog.blogs.tasks import publish_blog_embeds_on_s3
from liveblog.blogs.utils import build_embed_code, build_embed_url
from liveblog.tenancy.registration import RegistrationService
from settings import SUBSCRIPTION_LEVEL_AIRTIME_ONAIR

from .errors import (
    ACCOUNT_MISMATCH,
    EMAIL_IN_USE,
    STATION_CANCELLED,
    STATION_NOT_FOUND,
    STATION_SUSPENDED,
    PartnerApiError,
)

logger = logging.getLogger(__name__)

STATUS_ACTIVE = "active"
STATUS_SUSPENDED = "suspended"
STATUS_CANCELLED = "cancelled"

# How long a cancelled station is kept before the purge deletes it.
CANCEL_GRACE = datetime.timedelta(days=30)

LOGIN_TOKENS = "airtime_login_tokens"
LOGIN_LINK_TTL = datetime.timedelta(seconds=60)
LOGIN_ROUTE = "/#/airtime-login?token="


def format_datetime(value):
    """ISO 8601 in UTC with a `Z` suffix; naive datetimes are taken as UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def serialize_station(blog, notices=None):
    """The contract's `Station` for a blog that carries station state."""
    station = blog["airtime"]
    return {
        "station_id": station["station_id"],
        "account_id": station["account_id"],
        "status": station["status"],
        "blog_id": str(blog["_id"]),
        "embed_url": build_embed_url(blog),
        "embed_code": build_embed_code(blog),
        "notices": list(notices or []),
        "delete_after": format_datetime(station.get("delete_after")),
        "created_at": format_datetime(blog.get("_created")),
        "updated_at": format_datetime(blog.get("_updated")),
    }


def _collection(resource):
    # Partner ids are arbitrary strings, and Eve's query path would turn one
    # that looks like an ObjectId or a date into that type, so look them up
    # on the collection directly.
    return app.data.get_mongo_collection(resource)


def find_station_blog(station_id):
    return _collection("blogs").find_one({"airtime.station_id": station_id})


def as_utc(value):
    """Mongo hands back naive UTC datetimes."""
    if value is not None and value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value


def is_station_gone(blog, now=None):
    """A cancelled station past `delete_after` (or already being purged) no
    longer exists for the partner, whether or not the purge has run."""
    station = blog["airtime"]
    if station.get("purge_started_at"):
        return True
    delete_after = as_utc(station.get("delete_after"))
    return (
        station["status"] == STATUS_CANCELLED
        and delete_after is not None
        and delete_after <= (now or utcnow())
    )


def _live_station_blog(station_id):
    blog = find_station_blog(station_id)
    if blog is None or is_station_gone(blog):
        raise PartnerApiError(404, STATION_NOT_FOUND, "Station not found")
    return blog


def get_station(station_id):
    return serialize_station(_live_station_blog(station_id))


def provision_station(station_id, payload):
    """Return `(station, created)`."""
    blog = find_station_blog(station_id)
    if blog is not None and is_station_gone(blog):
        # The contract treats it as deleted from `delete_after` on, so a PUT
        # gets a new, empty blog. The old one is detached from the station id
        # and left to the beat purge.
        _detach_gone_station(blog)
        blog = None
    if blog is not None:
        return _existing_station(blog, payload), False

    tenant = _get_or_create_account(payload)
    keep_account(tenant["_id"])
    user = account_owner(tenant)
    try:
        blog = _create_station_blog(station_id, payload, user)
    except Conflict:
        # A concurrent call created the station first (unique station_id).
        blog = find_station_blog(station_id)
        if blog is None:
            raise
        return _existing_station(blog, payload), False
    return serialize_station(blog), True


def _existing_station(blog, payload):
    if blog["airtime"]["account_id"] != payload["account_id"]:
        raise PartnerApiError(
            409, ACCOUNT_MISMATCH, "Station belongs to another account"
        )
    keep_account(blog["tenant_id"])
    if blog["airtime"]["status"] == STATUS_CANCELLED:
        return serialize_station(restore_cancelled_station(blog))
    return serialize_station(_apply_status(blog))


def _detach_gone_station(blog):
    # One conditional write: the sparse unique index on `airtime.station_id`
    # skips the renamed field, so the station id is free for a new blog. A
    # blog the purge has claimed is not detached; the caller retries.
    detached = _collection("blogs").update_one(
        {
            "_id": blog["_id"],
            "airtime.station_id": blog["airtime"]["station_id"],
            "airtime.status": STATUS_CANCELLED,
            "airtime.delete_after": {"$lte": utcnow()},
            "airtime.purge_started_at": {"$exists": False},
        },
        {"$rename": {"airtime.station_id": "airtime.detached_station_id"}},
    )
    if not detached.matched_count:
        raise RuntimeError(
            f"Airtime station {blog['airtime']['station_id']} is being purged"
        )
    logger.info(
        "Airtime station %s detached from blog %s for re-provisioning",
        blog["airtime"]["station_id"],
        blog["_id"],
    )


def restore_cancelled_station(blog):
    """Bring a cancelled station back to active with its content; return the blog."""
    station_id = blog["airtime"]["station_id"]
    # Not once the purge has claimed the blog, nor past `delete_after`.
    restored = _set_status(
        blog,
        STATUS_ACTIVE,
        extra_filter={
            "airtime.purge_started_at": {"$exists": False},
            "$or": [
                {"airtime.delete_after": None},
                {"airtime.delete_after": {"$gt": utcnow()}},
            ],
        },
        extra_set={"airtime.delete_after": None},
    )
    if restored is None:
        restored = find_station_blog(station_id)
        if restored is None or restored["airtime"]["status"] != STATUS_ACTIVE:
            raise RuntimeError(f"Airtime station {station_id} could not be restored")
    return _apply_status(restored)


def _email(payload):
    # Internal posts skip the users schema `coerce` that lowercases emails.
    return payload["user"]["email"].lower()


def _find_user_by_email(email):
    pattern = re.compile("^" + re.escape(email) + "$", re.IGNORECASE)
    return _collection("users").find_one({"email": pattern})


def _email_in_use():
    return PartnerApiError(
        409, EMAIL_IN_USE, "user.email belongs to another Live Blog account"
    )


def _find_account(account_id):
    return _collection("tenants").find_one({"airtime_account_id": account_id})


def _account_of_existing_email(account_id):
    # The user may be this account's, created by a concurrent call after
    # the account lookup.
    tenant = _find_account(account_id)
    if tenant is None:
        raise _email_in_use()
    return tenant


def _account_user_data(payload):
    return {
        "username": "airtime-" + secrets.token_hex(8),
        "email": _email(payload),
        # Never handed out: these users log in only through login links, and
        # a user without a password makes password login fail with a 500.
        "password": get_random_string(40),
        "first_name": payload["user"]["first_name"],
        "last_name": payload["user"]["last_name"],
        "is_active": True,
        "needs_activation": False,
    }


def _get_or_create_account(payload):
    account_id = payload["account_id"]
    tenant = _find_account(account_id)
    if tenant is not None:
        return tenant

    email = _email(payload)
    if _find_user_by_email(email):
        return _account_of_existing_email(account_id)

    try:
        result = RegistrationService().register_new_user(
            _account_user_data(payload),
            tenant_name=payload["account_name"],
            subscription_level=SUBSCRIPTION_LEVEL_AIRTIME_ONAIR,
            create_stripe_customer=False,
            tenant_fields={
                "airtime_account_id": account_id,
                "billing_provider": BILLING_PROVIDER_AIRTIME,
            },
        )
    except (SuperdeskApiError, Conflict):
        # A concurrent call took the email or created the account first
        # (unique `airtime_account_id`).
        if _find_user_by_email(email):
            return _account_of_existing_email(account_id)
        tenant = _find_account(account_id)
        if tenant is None:
            raise
        return tenant

    return _collection("tenants").find_one({"_id": result["tenant_id"]})


def keep_account(tenant_id):
    """Cancel the deletion the purge of the account's last station marked.

    One write against the purge's claim (`purge._claim_account`): a PUT
    either unmarks the account first or answers 500 (retry) until the
    deletion has finished, and the retry creates a fresh account.
    """
    kept = _collection("tenants").update_one(
        {"_id": tenant_id, "airtime_deleting_at": {"$exists": False}},
        {"$unset": {"airtime_delete_marked_at": ""}},
    )
    if not kept.matched_count:
        raise RuntimeError(
            f"Airtime account tenant {tenant_id} is being deleted or gone"
        )


def account_owner(tenant):
    """The account's user: the tenant owner, else its first user (the owner
    is recorded after the user is created)."""
    users = _collection("users")
    user = users.find_one(
        {"tenant_id": tenant["_id"], "_id": tenant.get("owner_user_id")}
    ) or users.find_one({"tenant_id": tenant["_id"]}, sort=[("_created", 1)])
    if user is None:
        raise RuntimeError(f"Airtime account tenant {tenant['_id']} has no user")
    return user


@contextlib.contextmanager
def _acting_as(user):
    """Run as `user`, so blog hooks and tenant-aware tasks see their tenant."""
    flask.g.user = user
    # get_tenant caches the tenant, even a missing one, per app context.
    flask.g.pop("tenant_cached", None)
    try:
        yield
    finally:
        flask.g.pop("user", None)
        flask.g.pop("tenant_cached", None)


def _create_station_blog(station_id, payload, user):
    doc = {
        "title": payload["station_name"],
        # As the editor's create form sends it; the embed's JSON-LD needs it.
        "description": "",
        "airtime": {
            "station_id": station_id,
            "account_id": payload["account_id"],
            "status": STATUS_ACTIVE,
            "delete_after": None,
        },
    }
    with _acting_as(user):
        blog_id = get_resource_service("blogs").post([doc])[0]
    return _collection("blogs").find_one({"_id": blog_id})


def _station_user(blog):
    tenant = _collection("tenants").find_one({"_id": blog["tenant_id"]})
    if tenant is None:
        raise RuntimeError(
            f"Tenant of Airtime station {blog['airtime']['station_id']} not found"
        )
    return account_owner(tenant)


def _set_status(blog, to_status, extra_filter=None, extra_set=None):
    """Compare-and-set the station status from the one `blog` shows; the
    updated blog, or None when the station changed in between."""
    return _collection("blogs").find_one_and_update(
        {
            "_id": blog["_id"],
            "airtime.station_id": blog["airtime"]["station_id"],
            "airtime.status": blog["airtime"]["status"],
            **(extra_filter or {}),
        },
        {
            "$set": {
                "airtime.status": to_status,
                "_updated": utcnow(),
                **(extra_set or {}),
            }
        },
        return_document=ReturnDocument.AFTER,
    )


def _apply_status(blog):
    """Apply what follows from the station status: Elastic, the public post
    cache, the published embed, and the account's sessions after its last
    cancel. Idempotent, and run on every lifecycle call and PUT, so a call
    after a failure finishes what the failed one left."""
    blog_id = blog["_id"]
    # No hooks. Reindexes the stored document, whose status is written raw.
    get_resource_service("blogs").system_update(
        blog_id, {"_updated": blog["_updated"]}, blog
    )
    # After the status write: a public read that checked the status before
    # it may have filled the cache.
    app.blog_cache.invalidate(str(blog_id))
    publish_blog_embeds_on_s3.apply_async(
        args=[str(blog_id)], kwargs={"save": True}, countdown=2
    )
    if blog["airtime"]["status"] == STATUS_CANCELLED:
        _end_sessions_if_all_cancelled(blog)
    # The status may have moved meanwhile; that call applied its own.
    return _collection("blogs").find_one({"_id": blog_id})


def _change_status(station_id, to_status, allowed_from, extra_set=None):
    blog = _live_station_blog(station_id)
    status = blog["airtime"]["status"]
    if status != to_status:
        if status not in allowed_from:
            raise PartnerApiError(
                409,
                STATION_CANCELLED,
                "Station is cancelled; provision it to restore it",
            )
        blog = _set_status(blog, to_status, extra_set=extra_set)
        if blog is None:
            raise RuntimeError(f"Airtime station {station_id} changed concurrently")
    return serialize_station(_apply_status(blog))


def suspend_station(station_id):
    return _change_status(station_id, STATUS_SUSPENDED, (STATUS_ACTIVE,))


def resume_station(station_id):
    return _change_status(station_id, STATUS_ACTIVE, (STATUS_SUSPENDED,))


def cancel_station(station_id):
    return _change_status(
        station_id,
        STATUS_CANCELLED,
        (STATUS_ACTIVE, STATUS_SUSPENDED),
        extra_set={"airtime.delete_after": utcnow() + CANCEL_GRACE},
    )


def _end_sessions_if_all_cancelled(blog):
    # The contract: once every station of an account is cancelled, its user
    # can no longer log in. Login links already refuse; this ends the
    # sessions opened before.
    open_stations = _collection("blogs").count_documents(
        {
            "tenant_id": blog["tenant_id"],
            "airtime.status": {"$in": [STATUS_ACTIVE, STATUS_SUSPENDED]},
        }
    )
    if open_stations:
        return
    user_ids = [
        user["_id"]
        for user in _collection("users").find(
            {"tenant_id": blog["tenant_id"]}, {"_id": 1}
        )
    ]
    _collection("auth").delete_many({"user": {"$in": user_ids}})


def _hash_login_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_login_link(station_id):
    """Return the contract's `LoginLink`."""
    blog = _live_station_blog(station_id)
    status = blog["airtime"]["status"]
    if status == STATUS_SUSPENDED:
        raise PartnerApiError(409, STATION_SUSPENDED, "Station is suspended")
    if status == STATUS_CANCELLED:
        raise PartnerApiError(409, STATION_CANCELLED, "Station is cancelled")

    user = _station_user(blog)

    token = secrets.token_urlsafe(32)
    expires_at = utcnow() + LOGIN_LINK_TTL
    # Only the hash is stored, so a database read does not yield usable links.
    _collection(LOGIN_TOKENS).insert_one(
        {
            "_id": _hash_login_token(token),
            "user": user["_id"],
            "blog": blog["_id"],
            "station_id": station_id,
            "expires_at": expires_at,
        }
    )
    return {
        "url": app.config["CLIENT_URL"].rstrip("/") + LOGIN_ROUTE + token,
        "expires_at": format_datetime(expires_at),
    }


def _can_log_in(user, blog):
    return (
        user.get("is_active", False)
        and user.get("is_enabled", True)
        and not user.get("needs_activation", False)
        and user.get("tenant_id") == blog.get("tenant_id")
    )


def exchange_login_token(token):
    """Consume a login link token and open a session for its user.

    Return `{session, identity, blog_id}`, or None when the token is unknown,
    used, expired, or its station or user can no longer log in.
    """
    if not isinstance(token, str) or not token:
        return None

    # Consumed before the checks below, so a refused token is burnt as well.
    # The TTL index removes expired tokens only every minute or so; the
    # `expires_at` filter is what enforces the expiry.
    login = _collection(LOGIN_TOKENS).find_one_and_delete(
        {"_id": _hash_login_token(token), "expires_at": {"$gt": utcnow()}}
    )
    if login is None:
        return None

    blog = _collection("blogs").find_one({"_id": login["blog"]})
    if not blog or (blog.get("airtime") or {}).get("status") != STATUS_ACTIVE:
        logger.info(
            "Airtime login refused: station %s is not active", login["station_id"]
        )
        return None
    user = _collection("users").find_one({"_id": login["user"]})
    if not user or not _can_log_in(user, blog):
        logger.info("Airtime login refused: user %s cannot log in", login["user"])
        return None

    session = create_session(user)
    logger.info(
        "Airtime login: user %s, station %s, session %s",
        user["_id"],
        login["station_id"],
        session["_id"],
    )
    return dict(session_response(session, user), blog_id=blog["_id"])
