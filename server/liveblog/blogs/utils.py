import contextlib
import contextvars
import os
import logging
import flask
import pymongo
from bson.errors import InvalidId
from bson.objectid import ObjectId
from flask import current_app as app
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError
from superdesk.notification import push_notification

from liveblog.tenancy.context import SYSTEM_MODE, get_current_tenant_id

from .app_settings import BLOGSLIST_ASSETS_DIR
from .exceptions import MediaStorageUnsupportedForBlogPublishing

logger = logging.getLogger("superdesk")


def is_s3_storage_enabled():
    return type(app.media).__name__ == "AmazonMediaStorage"


def check_media_storage():
    if not is_s3_storage_enabled():
        raise MediaStorageUnsupportedForBlogPublishing()


def get_blog_path(blog_id, theme=None, output_id=None):
    theme_str = output_str = ""

    if output_id:
        theme_str = f"{theme}/" if theme else ""
        output_str = f"{output_id}/"

    return f"blogs/{blog_id}/{theme_str}{output_str}index.html"


def get_bloglist_path():
    return os.path.join(BLOGSLIST_ASSETS_DIR, "index.html")


def is_relative_to_current_folder(url):
    return not (
        url.startswith("/") or url.startswith("http://") or url.startswith("https://")
    )


def get_blog(blog_or_id):
    blogs = get_resource_service("client_blogs")
    if isinstance(blog_or_id, (str, ObjectId)):
        blog_id = blog_or_id
        blog = blogs.find_one(req=None, _id=blog_or_id)
    elif isinstance(blog_or_id, dict):
        blog = blog_or_id
        blog_id = blog["_id"]
    else:
        raise ValueError(blog_or_id)

    return blog_id, blog


def is_seo_enabled(blog_or_id):
    """
    Return True if blog has seo output enabled in theme.
    """
    blog_id, blog = get_blog(blog_or_id)
    if not blog:
        return

    themes = get_resource_service("themes")
    blog_preferences = blog.get("blog_preferences")
    if not blog_preferences:
        return

    theme_name = blog_preferences.get("theme")
    if not theme_name:
        return

    theme = themes.find_one(req=None, name=theme_name)
    if not theme:
        return
    if theme.get("seoTheme"):
        return True

    outputs_service = get_resource_service("outputs")
    for output in outputs_service.get(req=None, lookup=dict(blog=blog_id)):
        theme_name = output.get("theme")
        if not theme_name:
            continue

        theme = themes.find_one(req=None, name=theme_name)
        if not theme:
            continue

        if theme.get("seoTheme"):
            return True


def check_limit_and_delete_oldest(blog_id):
    """
    Simple method that checks if a blog has reached the limit of posts and
    deletes ({deleted: true}) the oldest post that belongs to the given blog
    """

    UNLIMITED = 0

    blog = get_resource_service("client_blogs").find_one(req=None, _id=blog_id)
    if not blog:
        return

    post_service = get_resource_service("posts")
    query_params = {
        "blog": ObjectId(blog_id),
        "particular_type": "post",
        "deleted": False,
    }
    posts_limit = blog.get("posts_limit", UNLIMITED)

    if posts_limit != UNLIMITED and blog["total_posts"] > posts_limit:
        oldest_post = (
            post_service.find(query_params).sort("_created", pymongo.ASCENDING).limit(1)
        )

        for doc in oldest_post:
            post_service.update(doc["_id"], {"deleted": True}, doc)
            logger.info(
                "Deleted oldest post `%s` because posts_limit (%s) in blog `%s` has been reached"
                % (doc["_id"], posts_limit, blog["_id"])
            )

        stats = get_blog_stats(blog_id)
        if stats:
            push_notification("blog:limits", blog_id=blog_id, stats=stats)


def get_blog_stats(blog_or_id):
    """
    This find some specific information about the given blog
    like posts_limit, total_posts and returns it in a dictionary
    """
    posts = get_resource_service("posts")

    blog_id, blog = get_blog(blog_or_id)
    if not blog:
        return

    total_posts = posts.find(
        {"$and": [{"blog": blog_id}, {"post_status": "open"}, {"deleted": False}]}
    ).count()

    return {"total_posts": total_posts, "posts_limit": blog.get("posts_limit")}


def can_delete_blog(blog):
    """Returns False if the given blog has syndication enabled and registered consumers"""

    out = get_resource_service("syndication_out").find({"blog_id": blog["_id"]})
    if blog.get("syndication_enabled", False) and out.count():
        return False

    return True


def is_airtime_blog(blog):
    return bool(blog.get("airtime"))


STATION_ACTIVE = "active"

_station_writes_allowed = contextvars.ContextVar(
    "station_writes_allowed", default=False
)


@contextlib.contextmanager
def allow_station_writes():
    """Let the partner that owns a station change it whatever its status."""
    token = _station_writes_allowed.set(True)
    try:
        yield
    finally:
        _station_writes_allowed.reset(token)


def station_writes_allowed():
    return _station_writes_allowed.get()


def station_status(blog_or_id):
    """Station status of a blog, None when it is not a partner station.

    Public reads go through `client_blogs`, which projects the station state
    out, so a blog without the key is looked up on the collection.
    """
    if isinstance(blog_or_id, dict):
        if "airtime" in blog_or_id:
            return (blog_or_id.get("airtime") or {}).get("status")
        blog_or_id = blog_or_id.get("_id")
    try:
        blog_id = ObjectId(blog_or_id)
    except (InvalidId, TypeError):
        return None
    doc = app.data.get_mongo_collection("blogs").find_one(
        {"_id": blog_id}, {"airtime.status": 1}
    )
    return ((doc or {}).get("airtime") or {}).get("status")


def is_station_unavailable(blog_or_id):
    status = station_status(blog_or_id)
    return status is not None and status != STATION_ACTIVE


def _station_guard_applies():
    # Editor and reader requests only: partner calls, system tasks and
    # anything outside a request (Celery workers, commands) pass.
    return (
        not _station_writes_allowed.get()
        and flask.has_request_context()
        and get_current_tenant_id() != SYSTEM_MODE
    )


def check_station_writable(blog_or_id):
    """Refuse changes to a station blog that its partner has switched off."""
    if _station_guard_applies() and is_station_unavailable(blog_or_id):
        raise SuperdeskApiError.forbiddenError(
            message="This blog is switched off by its provider."
        )


def check_station_blog_change(blog, changes=None):
    """Refuse editor changes to a station blog: any while it is switched off,
    and deleting it at any time, since the partner owns its lifecycle.

    `changes` is None for a delete.
    """
    if not is_airtime_blog(blog) or not _station_guard_applies():
        return
    check_station_writable(blog)
    if changes is None or changes.get("blog_status") == "deleted":
        raise SuperdeskApiError.forbiddenError(
            message="This blog is managed by its provider and cannot be deleted."
        )


class StationWritesGuardMixin:
    """Refuse writes to documents of a switched-off station blog.

    `station_blog_field` names the field holding the blog id.
    """

    station_blog_field = "blog"

    def _check_station(self, doc):
        blog_id = doc.get(self.station_blog_field)
        if blog_id:
            check_station_writable(blog_id)

    def on_create(self, docs):
        for doc in docs:
            self._check_station(doc)
        super().on_create(docs)

    def on_update(self, updates, original):
        self._check_station(original)
        super().on_update(updates, original)

    def replace(self, id, document, original):
        # A REST PUT reaches `replace` directly, without `on_replace`.
        self._check_station(original)
        return super().replace(id, document, original)

    def on_delete(self, doc):
        self._check_station(doc)
        super().on_delete(doc)


class HideStationStateMixin:
    """Drop the Airtime station state from blogs a service answers to outside callers.

    Needed on top of the datasource projection for lists served from
    Elastic, which does not apply it.
    """

    def on_fetched(self, docs):
        super().on_fetched(docs)
        for blog in docs["_items"]:
            blog.pop("airtime", None)

    def on_fetched_item(self, doc):
        super().on_fetched_item(doc)
        doc.pop("airtime", None)


def blog_comments_override(blog):
    """Blog-level decision on reader comments, or None to defer to the theme's `canComment`.

    Closed or deleted blogs never accept comments, and a `users_can_comment` other
    than "unset" overrides the theme setting.
    """
    if blog.get("blog_status") in ("closed", "deleted"):
        return False

    blog_setting = blog.get("users_can_comment", "unset")
    return None if blog_setting == "unset" else blog_setting == "enabled"


def build_blog_public_url(app, blog_id, theme=None, output_id=None):
    """
    Creates the public url for a given blog. If `output_id` is provided
    it will compile the url using the given theme
    """
    server_url = app.config["SERVER_NAME"]
    protocol = app.config["EMBED_PROTOCOL"]

    theme_str = output_str = ""

    if output_id:
        output_str = f"/{output_id}"
        theme_str = f"/theme/{theme}" if theme else ""

    return f"{protocol}{server_url}/embed/{blog_id}{output_str}{theme_str}"


def _upgrade_to_https(url):
    return url.replace("http://", "https://", 1)


def build_embed_url(blog):
    public_url = blog.get("public_url")
    if not public_url:
        return None
    return _upgrade_to_https(public_url)


def build_embed_code(blog):
    # Mirrors `vm.embeds` in client/app/scripts/liveblog-edit/controllers/blog-settings.js
    # (and `getPublicUrl` in liveblog-edit/blog.service.js); keep both in sync so partners
    # get the same snippet users copy from blog settings. CLIENT_URL is upgraded to https
    # like the public URL: settings turn a protocol-relative value into `http:`, and the
    # snippet goes on https pages. A trailing slash is kept, as the client does.
    embed_url = build_embed_url(blog)
    if not embed_url:
        return None

    client_url = _upgrade_to_https(app.config["CLIENT_URL"])
    script = f'<script src="{client_url}/embed.js" defer></script>'
    if (blog.get("blog_preferences") or {}).get("embed_height_responsive_default"):
        iframe = (
            f'<iframe id="liveblog-iframe" width="100%" scrolling="no" src="{embed_url}" '
            'data-responsive="yes" frameborder="0" allowfullscreen></iframe>'
        )
    else:
        iframe = (
            f'<iframe id="liveblog-iframe" width="100%" height="715" src="{embed_url}" '
            'frameborder="0" allowfullscreen></iframe>'
        )
    return f"{script}\n{iframe}"
