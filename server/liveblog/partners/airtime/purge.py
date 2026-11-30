"""
Deletion of cancelled Airtime stations once their `delete_after` has passed:
the blog with its content and media, and the account when it was its last
station.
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

    other_stations = _collection("blogs").count_documents(
        {
            "tenant_id": blog["tenant_id"],
            "airtime": {"$exists": True},
            "_id": {"$ne": blog_id},
        }
    )
    if other_stations:
        _delete("blogs", {"_id": blog_id})
    else:
        _purge_account(blog["tenant_id"])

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

    for collection, field in BLOG_DEPENDENTS:
        _collection(collection).delete_many({field: _either_type(blog_id)})
    _collection("activity").delete_many({"item": _either_type(blog_id)})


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


class _MediaRefs:
    """Picture documents and media files a set of documents points to."""

    def __init__(self):
        self.pictures = set()
        self.files = {}

    def add_renditions(self, renditions):
        for rendition in (renditions or {}).values():
            media = rendition.get("media") if isinstance(rendition, dict) else None
            if media:
                self.files[str(media)] = media

    def walk(self, value):
        if isinstance(value, list):
            for entry in value:
                self.walk(entry)
            return
        if not isinstance(value, dict):
            return
        for key, entry in value.items():
            if key.endswith("renditions") and isinstance(entry, dict):
                self.add_renditions(entry)
            elif key == "media" and isinstance(entry, dict) and entry.get("_id"):
                self.pictures.add(str(entry["_id"]))
            elif key in ("picture", "logo") and isinstance(entry, str) and entry:
                self.pictures.add(entry)
            self.walk(entry)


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
    picture and output pictures and logos. Core's `remove_media_files` is
    not used: it keeps a file only while a *published* reference exists,
    and Live Blog never publishes archive items.
    """
    blog_id = blog["_id"]
    refs = _MediaRefs()
    refs.walk(items)
    refs.walk(outputs)
    refs.walk({key: blog.get(key) for key in ("picture", "picture_renditions")})

    owned, shared_files = [], set()
    candidates = _collection("archive").find(
        {"_id": {"$in": list(refs.pictures)}, "blog": {"$exists": False}}
    )
    for picture in candidates:
        files = _MediaRefs()
        files.add_renditions(picture.get("renditions"))
        if _picture_used_elsewhere(picture["_id"], blog_id):
            shared_files.update(files.files)
            continue
        owned.append(picture["_id"])
        refs.files.update(files.files)

    item_ids = [str(_id) for _id in owned + [item["_id"] for item in items]]
    for key, media in refs.files.items():
        if key in shared_files:
            continue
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


def _purge_account(tenant_id):
    """Delete the account of its last station: users and their sessions
    first (so a concurrent provisioning call fails instead of building on
    it), then every tenant-scoped document, the tenant, and its blogs last
    (the claimed blog is what a retry after a failure starts from)."""
    users = [
        doc["_id"]
        for doc in _collection("users").find({"tenant_id": tenant_id}, {"_id": 1})
    ]
    if users:
        _collection("auth").delete_many({"user": {"$in": users}})
        _collection(LOGIN_TOKENS).delete_many({"user": {"$in": users}})
        _collection("activity").delete_many({"user": {"$in": users}})
        _delete("users", {"_id": {"$in": users}})

    for collection in TENANT_SCOPED_COLLECTIONS:
        if collection not in ("users", "blogs"):
            _delete(collection, {"tenant_id": tenant_id})
    # Custom themes only; bundled themes have no tenant.
    _collection("themes").delete_many({"tenant_id": tenant_id})

    new_stations = _collection("blogs").count_documents(
        {
            "tenant_id": tenant_id,
            "airtime": {"$exists": True},
            "airtime.purge_started_at": {"$exists": False},
        }
    )
    if new_stations:
        # Provisioned while this ran, after the user check passed. The
        # tenant stays for it, without a user: provisioning and login links
        # for that account fail until someone looks at it.
        logger.error(
            "Airtime account tenant %s got a new station during its purge; "
            "tenant kept without users",
            tenant_id,
        )
        _delete(
            "blogs",
            {"tenant_id": tenant_id, "airtime.purge_started_at": {"$exists": True}},
        )
        return

    _collection("tenants").delete_one({"_id": tenant_id})
    _delete("blogs", {"tenant_id": tenant_id})
