"""
Deletion of cancelled Airtime stations once their `delete_after` has passed:
the blog with its content and media. Purging an account's last station marks
the account; a later run deletes it (`_delete_marked_accounts`).
"""

import datetime
import logging

from flask import current_app as app
from pymongo import ReturnDocument
from superdesk import get_resource_service
from superdesk.utc import utcnow

from liveblog.blogs.tasks import delete_blog_embeds_on_s3
from liveblog.migration.migrate_tenancy import TENANT_SCOPED_COLLECTIONS
from liveblog.tenancy.context import system_context

from .service import LOGIN_TOKENS, STATUS_CANCELLED

logger = logging.getLogger(__name__)

# A claim older than this belongs to a purge that died; the next run takes over.
PURGE_CLAIM_TIMEOUT = datetime.timedelta(hours=1)

# Collections with an Elastic index, deleted through the backend so the
# index follows.
INDEXED = ("blogs", "archive", "users")

# Blog documents that point to their blog, by collection and field.
BLOG_DEPENDENTS = (
    ("outputs", "blog"),
    ("polls", "blog"),
    ("post_comments", "blog_id"),
    ("analytics", "blog_id"),
    ("request_membership", "blog"),
    ("syndication_out", "blog_id"),
    ("syndication_in", "blog_id"),
    (LOGIN_TOKENS, "blog"),
)


def _collection(name):
    # By collection name on the main database: not every collection here is
    # a registered resource (`get_mongo_collection` needs one).
    return app.data.mongo.pymongo().db[name]


def _delete(resource, lookup):
    if resource in INDEXED:
        get_resource_service(resource).backend.delete(resource, lookup)
    else:
        _collection(resource).delete_many(lookup)


def _either_type(blog_id):
    # Some documents keep the blog id as a string (reader comments, for one).
    return {"$in": [blog_id, str(blog_id)]}


def _ids_either_type(ids):
    return {"$in": list(ids) + [str(_id) for _id in ids]}


def _due_filter(now):
    return {
        "airtime.status": STATUS_CANCELLED,
        "airtime.delete_after": {"$lte": now},
        "$or": [
            {"airtime.purge_started_at": {"$exists": False}},
            {"airtime.purge_started_at": {"$lte": now - PURGE_CLAIM_TIMEOUT}},
        ],
    }


def _claim(blog_id):
    """Mark the blog as being purged, only if it is still due.

    Restoring checks the opposite `delete_after` condition and the absence of
    the mark in one write as well, so a restore and a purge cannot both win.
    """
    now = utcnow()
    return _collection("blogs").find_one_and_update(
        dict(_due_filter(now), _id=blog_id),
        {"$set": {"airtime.purge_started_at": now}},
        return_document=ReturnDocument.AFTER,
    )


def purge_due_stations():
    """Purge every cancelled station past its `delete_after`; return how many."""
    purged = 0
    with system_context():
        _delete_marked_accounts()
        due = _collection("blogs").find(_due_filter(utcnow()), {"_id": 1})
        for blog_id in [doc["_id"] for doc in due]:
            try:
                if _purge_claimed(_claim(blog_id)):
                    purged += 1
            except Exception:
                logger.exception("Purging Airtime station blog %s failed", blog_id)
    return purged


def _purge_claimed(blog):
    if blog is None:
        return False
    blog_id = blog["_id"]
    station = blog["airtime"]
    # A station re-provisioned after `delete_after` left this blog with
    # `detached_station_id` instead.
    station_id = station.get("station_id") or station.get("detached_station_id")
    logger.info(
        "Purging Airtime station %s (account %s, blog %s)",
        station_id,
        station["account_id"],
        blog_id,
    )

    # Before the outputs go: the embed files are found through them.
    delete_blog_embeds_on_s3(blog)
    _stop_incoming_syndication(blog_id)
    _purge_blog_content(blog)

    # Claimed blogs are left out, so two runs purging the account's last two
    # stations both mark it.
    other_blogs = _collection("blogs").count_documents(
        {
            "tenant_id": blog["tenant_id"],
            "_id": {"$ne": blog_id},
            "airtime.purge_started_at": {"$exists": False},
        },
        limit=1,
    )
    if not other_blogs:
        # Before the blog goes: an unmarked tenant without blogs is never deleted.
        _collection("tenants").update_one(
            {"_id": blog["tenant_id"]},
            {"$set": {"airtime_delete_marked_at": utcnow()}},
        )
    _delete("blogs", {"_id": blog_id})

    app.blog_cache.invalidate(str(blog_id))
    logger.info("Purged Airtime station %s", station_id)
    return True


def _stop_incoming_syndication(blog_id):
    # Switching a station off keeps its syndication; deleting it tells the
    # producers. The producer call reads `request.args`, hence the context.
    try:
        with app.test_request_context():
            get_resource_service("blogs").stop_blog_syndication(blog_id)
    except Exception:
        logger.exception("Unsyndicating blog %s from its producers failed", blog_id)


def _purge_blog_content(blog):
    blog_id = blog["_id"]
    items = list(_collection("archive").find({"blog": _either_type(blog_id)}))
    item_ids = [item["_id"] for item in items]
    outputs = list(_collection("outputs").find({"blog": _either_type(blog_id)}))

    pictures = _purge_media(blog, items, outputs)
    _delete_archive_docs(item_ids + pictures)
    deleted = item_ids + pictures + [output["_id"] for output in outputs]

    for collection, field in BLOG_DEPENDENTS:
        _collection(collection).delete_many({field: _either_type(blog_id)})
    _collection("activity").delete_many({"item": _either_type(blog_id)})
    # Core audit rows copy the whole document (post text included) in `extra`.
    _collection("audit").delete_many(
        {
            "$or": [
                {"audit_id": _ids_either_type([blog_id] + deleted)},
                {"extra.blog": _either_type(blog_id)},
                {"extra.blog_id": _either_type(blog_id)},
            ]
        }
    )


def _delete_archive_docs(ids):
    if not ids:
        return
    _collection("archive_versions").delete_many({"_id_document": {"$in": ids}})
    _collection("archive_history").delete_many({"item_id": {"$in": ids}})
    # Core activity entries name the item and quote its slugline.
    _collection("activity").delete_many({"item": {"$in": [str(_id) for _id in ids]}})
    _collection("media_references").delete_many(
        {"item_id": {"$in": [str(_id) for _id in ids]}}
    )
    _delete("archive", {"_id": {"$in": ids}})


def _rendition_files(renditions):
    files = {}
    for rendition in (renditions or {}).values():
        media = rendition.get("media") if isinstance(rendition, dict) else None
        if media:
            files[str(media)] = media
    return files


def _picture_ids(value, found=None):
    """Picture documents that the blog's content points to by id.

    Only ids: renditions inside content may be someone else's files, such as
    the avatar of a producer's user that syndicated posts carry.
    """
    found = set() if found is None else found
    if isinstance(value, list):
        for entry in value:
            _picture_ids(entry, found)
    elif isinstance(value, dict):
        for key, entry in value.items():
            if key == "media" and isinstance(entry, dict) and entry.get("_id"):
                found.add(str(entry["_id"]))
            elif key in ("picture", "logo") and isinstance(entry, str) and entry:
                found.add(entry)
            _picture_ids(entry, found)
    return found


def _picture_used_elsewhere(picture_id, blog_id):
    others = {"$nin": [blog_id, str(blog_id)]}
    return bool(
        _collection("archive").count_documents(
            {"meta.media._id": picture_id, "blog": others}, limit=1
        )
        or _collection("blogs").count_documents(
            {"picture": picture_id, "_id": {"$ne": blog_id}}, limit=1
        )
        or _collection("outputs").count_documents(
            {"$or": [{"picture": picture_id}, {"logo": picture_id}], "blog": others},
            limit=1,
        )
    )


def _purge_media(blog, items, outputs):
    """Delete the media files only this blog uses; return the ids of the
    picture documents to delete with its items.

    Uploads are standalone `archive` pictures without a blog, which posts
    point to (`meta.media._id`, freetype `picture` fields), as do the blog
    picture and output pictures and logos. Files are taken from those
    picture documents only. Core's `remove_media_files` is
    not used: it keeps a file only while a *published* reference exists,
    and Live Blog never publishes archive items.
    """
    blog_id = blog["_id"]
    picture_ids = _picture_ids([items, outputs, blog.get("picture")])

    owned, files = [], {}
    candidates = _collection("archive").find(
        {
            "_id": {"$in": list(picture_ids)},
            "type": "picture",
            "blog": {"$exists": False},
        }
    )
    for picture in candidates:
        if not _picture_used_elsewhere(picture["_id"], blog_id):
            owned.append(picture["_id"])
            files.update(_rendition_files(picture.get("renditions")))

    item_ids = [str(_id) for _id in owned + [item["_id"] for item in items]]
    for key, media in files.items():
        referenced_elsewhere = _collection("media_references").count_documents(
            {"media_id": key, "item_id": {"$nin": item_ids}}, limit=1
        )
        if referenced_elsewhere:
            continue
        try:
            app.media.delete(media)
        except Exception:
            logger.exception("Deleting media %s of blog %s failed", key, blog_id)
    return owned


def _account_delete_grace():
    return datetime.timedelta(
        seconds=int(app.config.get("AIRTIME_ACCOUNT_DELETE_GRACE", 3600))
    )


def _claim_account(tenant_id, now):
    return _collection("tenants").find_one_and_update(
        {
            "_id": tenant_id,
            "airtime_delete_marked_at": {"$lte": now - _account_delete_grace()},
            "$or": [
                {"airtime_deleting_at": {"$exists": False}},
                {"airtime_deleting_at": {"$lte": now - PURGE_CLAIM_TIMEOUT}},
            ],
        },
        {"$set": {"airtime_deleting_at": now}},
    )


def _delete_marked_accounts():
    """Delete the accounts marked by the purge of their last station.

    The grace period covers a PUT for a new station that passed
    `service.keep_account` before the mark was set and has not created its
    blog yet. A claim is
    final for PUTs, which answer 500 from then on; a claim that timed out
    belongs to a run that died and is taken over.
    """
    now = utcnow()
    marked = _collection("tenants").find(
        {"airtime_delete_marked_at": {"$lte": now - _account_delete_grace()}},
        {"_id": 1},
    )
    for tenant_id in [doc["_id"] for doc in marked]:
        try:
            claimed = _claim_account(tenant_id, now)
            if claimed is not None:
                _delete_account(tenant_id, claimed["airtime_delete_marked_at"])
        except Exception:
            logger.exception("Deleting Airtime account tenant %s failed", tenant_id)


def _delete_account(tenant_id, marked_at):
    if _collection("blogs").count_documents({"tenant_id": tenant_id}, limit=1):
        logger.warning(
            "Airtime account tenant %s got a station after it was marked; kept",
            tenant_id,
        )
        # A mark set again after the claim belongs to a later last-station purge.
        _collection("tenants").update_one(
            {"_id": tenant_id}, {"$unset": {"airtime_deleting_at": ""}}
        )
        _collection("tenants").update_one(
            {"_id": tenant_id, "airtime_delete_marked_at": marked_at},
            {"$unset": {"airtime_delete_marked_at": ""}},
        )
        return

    logger.info("Deleting Airtime account tenant %s", tenant_id)
    user_ids = [
        user["_id"]
        for user in _collection("users").find({"tenant_id": tenant_id}, {"_id": 1})
    ]
    # Keyed by user, without a tenant id: before the users go, so a run
    # taking over after a crash still finds them.
    _collection("auth").delete_many({"user": {"$in": user_ids}})
    _collection(LOGIN_TOKENS).delete_many({"user": {"$in": user_ids}})
    _collection("activity").delete_many({"user": {"$in": user_ids}})
    # Core audit rows copy whole documents (the tenant, users, posts) in `extra`.
    _collection("audit").delete_many(
        {
            "$or": [
                {"user": {"$in": user_ids}},
                {"audit_id": _ids_either_type(user_ids + [tenant_id])},
                {"extra.tenant_id": tenant_id},
                {"extra.user": {"$in": user_ids}},
            ]
        }
    )
    for collection in TENANT_SCOPED_COLLECTIONS:
        _delete(collection, {"tenant_id": tenant_id})
    # Custom themes only; bundled themes have no tenant.
    _collection("themes").delete_many({"tenant_id": tenant_id})
    # The backend skips documents it fails to remove from Elastic, silently.
    for collection in ("users", "blogs"):
        if _collection(collection).count_documents({"tenant_id": tenant_id}, limit=1):
            raise RuntimeError(f"{collection} of tenant {tenant_id} left behind")
    # Last: it carries the claim.
    _collection("tenants").delete_one({"_id": tenant_id})
    logger.info("Deleted Airtime account tenant %s", tenant_id)
