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
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError
from superdesk.utc import utcnow
from superdesk.utils import get_random_string
from werkzeug.exceptions import Conflict

from liveblog.billing.service import BILLING_PROVIDER_AIRTIME
from liveblog.auth.sessions import create_session, session_response
from liveblog.blogs.utils import build_embed_code, build_embed_url
from liveblog.tenancy.registration import RegistrationService
from liveblog.users.reserved import AIRTIME_USERNAME_PREFIX, allow_reserved_usernames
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

LOGIN_TOKENS = "airtime_login_tokens"
LOGIN_LINK_TTL = datetime.timedelta(seconds=60)
LOGIN_ROUTE = "/#/airtime-login?token="

_MISSING = object()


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


def get_station(station_id):
    blog = find_station_blog(station_id)
    if blog is None:
        raise PartnerApiError(404, STATION_NOT_FOUND, "Station not found")
    return serialize_station(blog)


def provision_station(station_id, payload):
    """Return `(station, created)`."""
    blog = find_station_blog(station_id)
    if blog is not None:
        return _existing_station(blog, payload), False

    tenant = _get_or_create_account(payload)
    # The payload's user is only used when the account is created (and only
    # checked there); an existing account keeps its own user.
    user = account_owner(tenant, payload["account_id"])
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
    if blog["airtime"]["status"] == STATUS_CANCELLED:
        blog = restore_cancelled_station(blog)
    return serialize_station(blog)


def restore_cancelled_station(blog):
    """Bring a cancelled station back to active with its content; return the blog."""
    raise NotImplementedError("Restoring a cancelled station is not implemented yet")


def airtime_username(account_id):
    """Deterministic username of an account's user.

    The hash keeps ids apart that only differ in characters replaced or
    lowercased here.
    """
    safe = re.sub(r"[^a-z0-9_.-]+", "_", account_id.lower())[:40]
    digest = hashlib.sha256(account_id.encode("utf-8")).hexdigest()[:10]
    return f"{AIRTIME_USERNAME_PREFIX}{safe}-{digest}"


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


def _mark_account(tenant, account_id):
    get_resource_service("tenants").patch(
        tenant["_id"],
        {
            "airtime_account_id": account_id,
            "billing_provider": BILLING_PROVIDER_AIRTIME,
        },
    )
    return _collection("tenants").find_one({"_id": tenant["_id"]})


def _find_account(account_id):
    tenant = _collection("tenants").find_one({"airtime_account_id": account_id})
    if tenant is not None:
        return tenant

    # register_new_user creates the tenant and its user before the tenant can
    # be marked with the account id. A failure in between, or a concurrent
    # call that has not marked it yet, leaves an account that only the
    # deterministic username points to.
    user = _collection("users").find_one({"username": airtime_username(account_id)})
    if not user or not user.get("tenant_id"):
        return None
    tenant = _collection("tenants").find_one({"_id": user["tenant_id"]})
    if tenant is None:
        return None
    if tenant.get("airtime_account_id") == account_id:
        return tenant
    is_airtime_plan = (
        tenant.get("subscription_level") == SUBSCRIPTION_LEVEL_AIRTIME_ONAIR
    )
    if not is_airtime_plan or tenant.get("airtime_account_id"):
        raise RuntimeError(
            f"Username {user['username']} of Airtime account {account_id} "
            f"belongs to tenant {tenant['_id']}, which is not that account"
        )
    logger.warning("Marking unmarked Airtime account tenant %s", tenant["_id"])
    return _mark_account(tenant, account_id)


def _account_of_existing_email(account_id):
    # The user may be this account's, created by a concurrent call after
    # the account lookup.
    tenant = _find_account(account_id)
    if tenant is None:
        raise _email_in_use()
    return tenant


def _get_or_create_account(payload):
    account_id = payload["account_id"]
    tenant = _find_account(account_id)
    if tenant is not None:
        return tenant

    email = _email(payload)
    if _find_user_by_email(email):
        return _account_of_existing_email(account_id)

    user_data = {
        "username": airtime_username(account_id),
        "email": email,
        # Never handed out: these users log in only through login links, and
        # a user without a password makes password login fail with a 500.
        "password": get_random_string(40),
        "first_name": payload["user"]["first_name"],
        "last_name": payload["user"]["last_name"],
        "is_active": True,
        "needs_activation": False,
    }
    try:
        with allow_reserved_usernames():
            result = RegistrationService().register_new_user(
                user_data,
                tenant_name=payload["account_name"],
                subscription_level=SUBSCRIPTION_LEVEL_AIRTIME_ONAIR,
                create_stripe_customer=False,
            )
    except (SuperdeskApiError, Conflict):
        if _find_user_by_email(email):
            return _account_of_existing_email(account_id)
        tenant = _find_account(account_id)
        if tenant is None:
            raise
        return tenant

    tenant = _collection("tenants").find_one({"_id": result["tenant_id"]})
    return _mark_account(tenant, account_id)


def account_owner(tenant, account_id):
    """The account's user: the tenant owner, else the deterministic username."""
    users = _collection("users")
    user = users.find_one(
        {"tenant_id": tenant["_id"], "_id": tenant.get("owner_user_id")}
    ) or users.find_one(
        {"tenant_id": tenant["_id"], "username": airtime_username(account_id)}
    )
    if user is None:
        raise RuntimeError(f"Airtime account tenant {tenant['_id']} has no user")
    return user


@contextlib.contextmanager
def _acting_as(user):
    """Run as `user`, so blog hooks and tenant-aware tasks see their tenant."""
    saved = {name: flask.g.get(name, _MISSING) for name in ("user", "tenant_cached")}
    flask.g.user = user
    # get_tenant caches the tenant, even a missing one, per app context.
    flask.g.pop("tenant_cached", None)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is _MISSING:
                flask.g.pop(name, None)
            else:
                setattr(flask.g, name, value)


def _create_station_blog(station_id, payload, user):
    doc = {
        "title": payload["station_name"],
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


def cancel_station(station_id):
    raise NotImplementedError("Cancelling a station is not implemented yet")


def suspend_station(station_id):
    raise NotImplementedError("Suspending a station is not implemented yet")


def resume_station(station_id):
    raise NotImplementedError("Resuming a station is not implemented yet")


def _hash_login_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_login_link(station_id):
    """Return the contract's `LoginLink`."""
    blog = find_station_blog(station_id)
    if blog is None:
        raise PartnerApiError(404, STATION_NOT_FOUND, "Station not found")
    status = blog["airtime"]["status"]
    if status == STATUS_SUSPENDED:
        raise PartnerApiError(409, STATION_SUSPENDED, "Station is suspended")
    if status == STATUS_CANCELLED:
        raise PartnerApiError(409, STATION_CANCELLED, "Station is cancelled")

    tenant = _collection("tenants").find_one({"_id": blog["tenant_id"]})
    if tenant is None:
        raise RuntimeError(f"Tenant of Airtime station {station_id} not found")
    user = account_owner(tenant, blog["airtime"]["account_id"])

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
