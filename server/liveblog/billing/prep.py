"""What a LiveBlog Go tenant may show readers before its paid days start.

Before the start a tenant may have ``GO_PREP_MAX_POSTS`` posts go live and
make ``GO_PREP_FREE_EDITS`` edits to live posts, or to counted posts moved
to a later publish time. A write past either limit starts the paid days: a
user with the billing privilege is asked first (HTTP 409, then the same
request again with ``CONFIRM_HEADER``), a write nobody can confirm (a
scheduled post going live, a syndicated post) starts them directly.

The counters are on the tenant and only grow, so unpublishing or deleting a
post gives nothing back. Republishing a counted post counts as an edit. A new
preparation period (``service.fulfil_time_limited_plan``) resets them.
"""
import datetime
import logging

import arrow
import flask
from bson import ObjectId
from eve.render import send_response
from flask import current_app
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError
from superdesk.users.services import current_user_has_privilege
from superdesk.utc import utcnow

from settings import GO_PREP_FREE_EDITS, GO_PREP_MAX_POSTS
from . import service

logger = logging.getLogger(__name__)

CONFIRM_HEADER = "X-Start-Coverage"
CONFIRM_VALUE = "confirm"
EDITS_REMAINING_HEADER = "X-Go-Prep-Edits-Remaining"
ERROR_CODE = "COVERAGE_START_REQUIRED"

# One editor save is several requests (a PATCH per poll, then the post PATCH)
# and must count as one edit: a counted edit covers further edits of the same
# post for this long. The window starts at the counted edit and never moves,
# so edits spaced closer than this still count once per window.
EDIT_WINDOW = datetime.timedelta(seconds=60)

READER_PREFIX = "/api/client_"
SYNDICATION_PREFIX = "/api/syndication/webhook"

# Item fields whose change is not visible to readers.
ITEM_BOOKKEEPING_FIELDS = {
    "versioncreated",
    "version_creator",
    "original_creator",
    "firstcreated",
    "tenant_id",
}

BILLING_PRIVILEGE = "billing"


def limits():
    config = current_app.config
    return (
        config.get("GO_PREP_MAX_POSTS", GO_PREP_MAX_POSTS),
        config.get("GO_PREP_FREE_EDITS", GO_PREP_FREE_EDITS),
    )


def status_fields(tenant):
    """The prep counters for ``/api/billing/status``."""
    max_posts, free_edits = limits()
    return {
        "prep_posts_published": tenant.get("go_prep_published_posts", 0),
        "prep_edits_used": tenant.get("go_prep_edits", 0),
        "prep_max_posts": max_posts,
        "prep_free_edits": free_edits,
    }


def is_live(post, now=None):
    """Whether readers see the post: published, not deleted, not scheduled."""
    if post.get("post_status") != "open" or post.get("deleted"):
        return False
    published = post.get("published_date")
    return not published or arrow.get(published) <= arrow.get(now or utcnow())


def _is_shown(post, tenant, now):
    """Whether edits of the post count: it is live, or it is a counted post
    scheduled for later, which readers saw and will see again."""
    if is_live(post, now):
        return True
    return (
        post.get("post_status") == "open"
        and not post.get("deleted")
        and post["_id"] in (tenant.get("go_prep_post_ids") or [])
    )


def _prep_tenant():
    """The tenant of the request when its plan has not started, else None.

    Reads nothing from the database on instances without billing and, since
    the billing gate already loaded the tenant into the request cache, for
    every other tenant either.
    """
    if not current_app.config.get("STRIPE_BILLING_REQUIRED"):
        return None
    if flask.has_request_context() and flask.request.path.startswith(READER_PREFIX):
        return None

    from liveblog.tenancy import get_tenant

    tenant = get_tenant()
    if service.go_prep_state(tenant) is None:
        return None
    return tenant


def _direct_reason():
    """Why a write over the limits starts the plan without asking, or None
    when the user making it can be asked."""
    if flask.has_request_context() and flask.request.path.startswith(
        SYNDICATION_PREFIX
    ):
        return "syndicated_post"
    return None


def _confirmed():
    return (
        flask.has_request_context()
        and flask.request.headers.get(CONFIRM_HEADER, "").lower() == CONFIRM_VALUE
    )


def _tenants():
    return get_resource_service("tenants")


def _can_start():
    """Whether the user making the request may start the paid days. Writes
    without a user (workers) can."""
    return current_user_has_privilege(BILLING_PRIVILEGE)


def _over_limit(tenant, reason, direct_reason):
    """Start the plan for a write past the limits, or refuse it with 409.

    ``can_start`` in the 409 tells the client whether this user may confirm
    or has to ask someone with the billing privilege.
    """
    can_start = bool(direct_reason) or _can_start()
    if direct_reason or (can_start and _confirmed()):
        service.start_coverage(tenant["_id"], direct_reason or reason)
        if flask.has_app_context():
            flask.g.pop("tenant_cached", None)
        return

    _, would_expire_at = service.coverage_window(tenant, utcnow())
    error = SuperdeskApiError(
        status_code=409,
        message="This change starts your plan. Confirm to start it.",
        payload={
            "billing_error": ERROR_CODE,
            "reason": reason,
            "can_start": can_start,
            "plan_paid_days": tenant["plan_paid_days"],
            "would_expire_at": would_expire_at.isoformat(),
        },
    )
    if not flask.has_request_context():
        raise error
    # Eve answers a SuperdeskApiError raised in the hooks of a PATCH with a
    # 400 "validator exception"; a ready response keeps the status and body.
    flask.abort(send_response(None, (error.to_dict(), None, None, error.status_code)))


def _set_edits_remaining(remaining):
    if not flask.has_request_context():
        return

    @flask.after_this_request
    def add_header(response):
        response.headers[EDITS_REMAINING_HEADER] = str(max(remaining, 0))
        return response


def _in_edit_window(tenant, post_id, now):
    last = tenant.get("go_prep_last_edit") or {}
    return last.get("post") == post_id and last.get("at", now) > now - EDIT_WINDOW


def _add_posts(tenant, post_ids):
    """Count posts going live, all of them or none when that would pass the
    limit. A publish opens the edit window of its post, so the second of two
    requests publishing the same post (a double click) does not cost an edit.
    """
    max_posts, _ = limits()
    update = {
        "$inc": {"go_prep_published_posts": len(post_ids)},
        "$addToSet": {"go_prep_post_ids": {"$each": post_ids}},
    }
    if len(post_ids) == 1:
        update["$set"] = {"go_prep_last_edit": {"post": post_ids[0], "at": utcnow()}}
    return _tenants().find_and_modify(
        query={
            "_id": tenant["_id"],
            "plan_started_at": None,
            "go_prep_post_ids": {"$nin": post_ids},
            "go_prep_published_posts": {"$not": {"$gt": max_posts - len(post_ids)}},
        },
        update=update,
    )


def _count_publish(tenant, post_id, direct_reason):
    if post_id in (tenant.get("go_prep_post_ids") or []):
        _count_edit(tenant, post_id, direct_reason)
        return

    if _add_posts(tenant, [post_id]):
        return

    current = _tenants().find_one(req=None, _id=tenant["_id"])
    if service.go_prep_state(current) is None:
        return
    if post_id in (current.get("go_prep_post_ids") or []):
        _count_edit(current, post_id, direct_reason)
        return
    _over_limit(current, "second_post", direct_reason)


def _count_edit(tenant, post_id, direct_reason):
    _, free_edits = limits()
    now = utcnow()
    counted = _tenants().find_and_modify(
        query={
            "_id": tenant["_id"],
            "plan_started_at": None,
            "go_prep_edits": {"$not": {"$gte": free_edits}},
            "$nor": [
                {
                    "go_prep_last_edit.post": post_id,
                    "go_prep_last_edit.at": {"$gt": now - EDIT_WINDOW},
                }
            ],
        },
        update={
            "$inc": {"go_prep_edits": 1},
            "$set": {"go_prep_last_edit": {"post": post_id, "at": now}},
        },
        new=True,
    )
    if counted:
        _set_edits_remaining(free_edits - counted["go_prep_edits"])
        return

    current = _tenants().find_one(req=None, _id=tenant["_id"])
    if service.go_prep_state(current) is None:
        return
    if _in_edit_window(current, post_id, now):
        _set_edits_remaining(free_edits - current.get("go_prep_edits", 0))
        return
    _over_limit(current, "edit_limit", direct_reason)


def check_new_posts(docs):
    """Count the posts that go live as they are created."""
    tenant = _prep_tenant()
    if not tenant:
        return
    now = utcnow()
    live_ids = [doc["_id"] for doc in docs if is_live(doc, now)]
    if len(live_ids) == 1:
        _count_publish(tenant, live_ids[0], _direct_reason())
    elif live_ids and not _add_posts(tenant, live_ids):
        current = _tenants().find_one(req=None, _id=tenant["_id"])
        if service.go_prep_state(current) is not None:
            _over_limit(current, "second_post", _direct_reason())


def check_post_update(updates, original, content_changed):
    """Count a post going live, or a content change of a live post.

    A counted post scheduled for later counts like a live one, so moving it
    to the future does not make its edits free. Metadata changes (sticky,
    highlight, order), unpublishing and deleting do not count.
    """
    tenant = _prep_tenant()
    if not tenant:
        return
    now = utcnow()
    post = dict(original, **updates)
    if not _is_shown(post, tenant, now):
        return
    if not _is_shown(original, tenant, now):
        _count_publish(tenant, original["_id"], _direct_reason())
    elif content_changed:
        _count_edit(tenant, original["_id"], _direct_reason())


def _comparable_poll_body(poll_body):
    """A poll body without its votes, which readers change."""
    poll_body = dict(poll_body or {})
    if poll_body.get("active_until"):
        # Request dates arrive naive, stored ones are timezone aware.
        poll_body["active_until"] = arrow.get(poll_body["active_until"])
    poll_body["answers"] = [
        {key: value for key, value in answer.items() if key != "votes"}
        for answer in poll_body.get("answers") or []
    ]
    return poll_body


def _item_changed(updates, original):
    for field, value in updates.items():
        if field.startswith("_") or field in ITEM_BOOKKEEPING_FIELDS:
            continue
        if field == "poll_body":
            if _comparable_poll_body(value) != _comparable_poll_body(
                original.get(field)
            ):
                return True
        elif field == "blog":
            if str(value) != str(original.get(field)):
                return True
        elif value != original.get(field):
            return True
    return False


def check_item_update(updates, original):
    """Count a content change of an item or poll that a live post shows.

    Readers load the items of a post when they read it, so this change is
    visible without the post being saved. Moving the item to another blog
    hides it from the post, which counts as well.
    """
    tenant = _prep_tenant()
    if not tenant or not _item_changed(updates, original):
        return

    item_id = original["_id"]
    ref_ids = [str(item_id)]
    if ObjectId.is_valid(item_id):
        ref_ids.append(ObjectId(item_id))
    # The raw collection, because Eve lookups turn every id-like string into
    # an ObjectId and post refs hold poll ids as strings.
    archive = current_app.data.mongo.pymongo("posts").db["archive"]
    posts = archive.find(
        {
            "tenant_id": tenant["_id"],
            "particular_type": "post",
            "post_status": "open",
            "deleted": {"$ne": True},
            "groups.refs.residRef": {"$in": ref_ids},
        },
        projection=["post_status", "deleted", "published_date"],
    )
    now = utcnow()
    for post in posts:
        if _is_shown(post, tenant, now):
            _count_edit(tenant, post["_id"], _direct_reason())
            return


def check_post_went_live(post):
    """Count a scheduled post when its publish time comes.

    Every update of a scheduled post queues another call for the same time,
    so a post already counted is left alone.
    """
    if not current_app.config.get("STRIPE_BILLING_REQUIRED"):
        return
    if not post.get("tenant_id") or not is_live(post):
        return
    tenant = _tenants().find_one(req=None, _id=post["tenant_id"])
    if service.go_prep_state(tenant) is None:
        return
    if post["_id"] in (tenant.get("go_prep_post_ids") or []):
        return
    _count_publish(tenant, post["_id"], "scheduled_post")


def count_posts_gone_live(tenant):
    """Count the posts of a not started tenant that went live by reaching
    their scheduled time but were not counted then.

    Returns whether the plan is still waiting to start.
    """
    if service.go_prep_state(tenant) is None:
        return False
    posts = get_resource_service("posts").get_from_mongo(
        req=None,
        lookup={
            "tenant_id": tenant["_id"],
            "particular_type": "post",
            "post_status": "open",
            "deleted": {"$ne": True},
            "published_date": {"$gte": tenant["plan_paid_at"], "$lte": utcnow()},
            "_id": {"$nin": tenant.get("go_prep_post_ids") or []},
        },
    )
    for post in posts:
        _count_publish(tenant, post["_id"], "scheduled_post")
        tenant = _tenants().find_one(req=None, _id=tenant["_id"])
        if service.go_prep_state(tenant) is None:
            return False
    return True
