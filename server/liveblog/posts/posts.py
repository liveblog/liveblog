import logging
import flask
import arrow
import pymongo
import datetime

from enum import Enum
from flask import current_app as app
from bson.objectid import ObjectId
from eve.utils import config
from eve.utils import ParsedRequest, date_to_str
from superdesk.notification import push_notification
from superdesk.metadata.utils import extra_response_fields, item_url
from superdesk.resource import Resource, build_custom_hateoas
from superdesk.services import BaseService
from liveblog.archive.schema import archive_schema
from liveblog.billing import prep as go_prep
from liveblog.archive.groups import (
    check_for_duplicates,
    check_root_group,
    create_root_group,
)
from liveblog.tenancy import get_tenant_id
from liveblog.tenancy.service import TenantAwareArchiveService
from superdesk.utc import utcnow
from superdesk.users.services import current_user_has_privilege
from superdesk.errors import SuperdeskApiError
from superdesk import get_resource_service
from liveblog.common import check_comment_length, get_user
from liveblog.polls.polls import poll_calculations
from liveblog.tenancy.filters import tenant_elastic_filter, combine_elastic_filters

from settings import EDIT_POST_FLAG_TTL
from ..blogs.utils import check_limit_and_delete_oldest, get_blog_stats
from .tasks import (
    update_post_blog_data,
    update_post_blog_embed,
    notify_scheduled_post,
    update_scheduled_post_blog_data,
)
from .mixins import AuthorsMixin, BlogPostsMixin
from .utils import (
    check_content_diff,
    find_ref_items,
    get_associations,
    get_comment_blog_id,
    get_ref_id,
    get_ref_service_name,
    validate_post_refs,
)


logger = logging.getLogger("superdesk")
DEFAULT_POSTS_ORDER = [("order", -1), ("firstcreated", -1)]


class PostStatus(str, Enum):
    OPEN = "open"
    DRAFT = "draft"
    SUBMITTED = "submitted"
    COMMENT = "comment"


def get_publisher():
    publisher = getattr(flask.g, "user", None)
    if not publisher:
        return None

    publisher_keys = (
        "_created",
        "_etag",
        "_id",
        "_updated",
        "username",
        "display_name",
        "sign_off",
        "byline",
        "email",
        "tenant_id",
    )

    return {k: publisher.get(k, None) for k in publisher_keys}


def private_draft_filter():
    """Filter out users private drafts.
    As private we treat items where user is creator
    """
    private_filter = {
        "should": [
            {"term": {"post_status": "open"}},
            {"term": {"post_status": "submitted"}},
            {"term": {"post_status": "comment"}},
            {"term": {"post_status": "ad"}},
        ]
    }
    user = getattr(flask.g, "user", None)
    if user:
        private_filter["should"].append(
            {"term": {"original_creator": str(user["_id"])}}
        )
    return {"bool": private_filter}


class PostsResource(Resource):
    datasource = {
        "source": "archive",
        "search_backend": "elastic",
        "elastic_filter_callback": combine_elastic_filters(
            tenant_elastic_filter, private_draft_filter
        ),
        "elastic_filter": {"term": {"particular_type": "post"}},
        "default_sort": DEFAULT_POSTS_ORDER,
    }
    versioning = False
    extra_response_fields = extra_response_fields
    item_url = item_url
    etag_ignore_fields = ["highlights", "broadcast"]
    resource_methods = ["GET", "POST"]
    item_methods = ["GET", "PATCH", "DELETE"]

    schema = archive_schema(
        {
            "tenant_id": Resource.rel("tenants", type="objectid"),
            "blog": Resource.rel("blogs", True),
            "particular_type": {
                "type": "string",
                "allowed": ["post", "item"],
                "default": "post",
            },
            "post_status": {
                "type": "string",
                "allowed": [x.value for x in PostStatus],
                "default": PostStatus.OPEN,
            },
            "lb_highlight": {"type": "boolean", "default": False},
            "sticky": {"type": "boolean", "default": False},
            "deleted": {"type": "boolean", "default": False},
            "order": {"type": "float", "default": 0.00},
            "published_date": {"type": "datetime"},
            "unpublished_date": {"type": "datetime"},
            "publisher": {
                "type": "dict",
                "mapping": {"type": "object", "enabled": False},
            },
            "content_updated_date": {"type": "datetime"},
            "syndicated_creator": {
                "type": "dict",
                "nullable": True,
                "mapping": {"type": "object", "enabled": False},
            },
            "syndication_in": Resource.rel(
                "syndication_in", embeddable=True, required=False, nullable=True
            ),
            "producer_post_id": {"type": "string", "nullable": True},
            "repeat_syndication": Resource.rel(
                "repeat_syndication", embeddable=True, required=False, nullable=True
            ),
        }
    )

    privileges = {"GET": "posts", "POST": "posts", "PATCH": "posts", "DELETE": "posts"}
    mongo_indexes = {
        "_created_1": ([("_created", 1)]),
        "_created_-1": ([("_created", -1)]),
        "order_-1": ([("order", -1)]),
        "blog_posts_optimized": (
            [
                ("tenant_id", 1),
                ("blog", 1),
                ("post_status", 1),
                ("deleted", 1),
                ("published_date", 1),
                ("sticky", 1),
                ("tags", 1),
            ]
        ),
    }

    def pre_request_patch(self, request, lookup):
        """
        Hooks to python-eve `on_pre_PATCH` event through superdesk wiring.
        See `superdesk/resource.py` for more details
        """

        post_id = lookup.get("_id")
        if not post_id:
            return

        self._sync_registries_if_needed(request, post_id)

    def _sync_registries_if_needed(self, request, post_id):
        """
        There are certain situations where registries get out of sync between
        mongodb and elastic search. To be more specific, if there is a network outage
        in one of the databases, and there is user action/update on posts, there is a
        good chance that the entries will get out of sync. For these cases, we need to
        be able to re-sync these registries without breaking the user experience.

        This method tries to take care of that in an automated way. If the incoming etag
        (request`HTTP_IF_MATCH` header) doesn't match the mongo etag, but it does match
        the one from elastic entry, then it calculates a new proper document etag and
        override the header so the update and sync will succeed with the update/patch action.
        """

        etag = config.ETAG
        endpoint_name = "posts"
        eve_backend = get_resource_service(endpoint_name).backend

        data_backend = eve_backend._backend(endpoint_name)
        search_backend = eve_backend._lookup_backend(endpoint_name, fallback=True)

        mongo_entry = data_backend.find_one(endpoint_name, _id=post_id, req=None)
        if not mongo_entry:
            return

        etag_in_mongo = mongo_entry[etag]
        etag_if_match = request.environ.get("HTTP_IF_MATCH")

        registries_out_of_sync = etag_in_mongo != etag_if_match
        if not registries_out_of_sync:
            return

        elastic_entry = search_backend.find_one(endpoint_name, _id=post_id, req=None)
        etag_in_elastic = elastic_entry.get(etag)

        request_etag_match_elastic = etag_if_match == etag_in_elastic
        if request_etag_match_elastic:
            request.environ["HTTP_IF_MATCH"] = etag_in_mongo


class PostPackageService:
    """Group handling for posts: root group, structure checks and ref enrichment.

    Refs only resolve through the allowed tenant-aware services, see
    `get_ref_service_name`; a ref's `location` is client input.
    """

    def on_create(self, docs):
        for doc in docs:
            create_root_group(doc)
            check_root_group(doc["groups"])
            for group in doc["groups"]:
                refs = group.get("refs", [])
                check_for_duplicates(doc["_id"], refs)
                for ref in refs:
                    self.add_ref_item_data(ref)

    def on_update(self, updates, original):
        if updates.get("groups"):
            check_root_group(updates["groups"])
        refs = list(get_associations(updates))
        check_for_duplicates(original["_id"], refs)
        for ref in refs:
            self.add_ref_item_data(ref)

    def add_ref_item_data(self, ref):
        """Copy the `guid` and `type` of the item a ref points at into the ref."""
        if ref.get("idRef"):
            return
        item, item_id, _ = self.get_associated_item(ref)
        ref["guid"] = item.get("guid", item_id)
        ref["type"] = item.get("type")

    def get_associated_item(self, assoc, throw_if_not_found=True):
        service_name = get_ref_service_name(assoc)
        if service_name is None:
            if throw_if_not_found:
                raise SuperdeskApiError.badRequestError(
                    message="Invalid item location: {}".format(assoc.get("location"))
                )
            return None, assoc.get("residRef"), None

        item_id = assoc.get("residRef")
        if not item_id:
            raise SuperdeskApiError.badRequestError(
                message="Package contains empty ResidRef!"
            )

        item = get_resource_service(service_name).find_one(req=None, _id=item_id)
        if not item and throw_if_not_found:
            raise SuperdeskApiError.notFoundError(
                message="Invalid item reference: {}".format(item_id)
            )
        return item, item_id, service_name


class PostsService(TenantAwareArchiveService):
    packageService = PostPackageService()

    def find_one(self, req, **lookup):
        # The datasource restricts `particular_type` on Elastic only. Lookups by id
        # read Mongo, where items and uploaded media of the tenant would match too.
        lookup["particular_type"] = "post"
        doc = super().find_one(req, **lookup)
        if not doc:
            return doc

        refs = list(get_associations(doc))
        items = find_ref_items(refs, doc.get("tenant_id"))
        try:
            # include items in the response
            for assoc in refs:
                item = items.get(get_ref_id(assoc))
                if item is None:
                    continue
                if item.get("type") == "poll":
                    item["poll_body"] = poll_calculations(item["poll_body"])
                assoc["item"] = item
        except Exception:
            pass
        return doc

    def get_next_order_sequence(self, blog_id):
        if blog_id is None:
            return 0.00
        # get next order sequence and increment it
        blog = get_resource_service("blogs").find_and_modify(
            query={"_id": blog_id},
            update={"$inc": {"posts_order_sequence": 1}},
            upsert=False,
        )
        if blog:
            order = blog and blog.get("posts_order_sequence") or None
            # support previous LB version when the sequence was not save into the blog
            if order is None:
                # find the highest order in the blog
                req = ParsedRequest()
                req.sort = "-order"
                req.max_results = 1
                post = next(
                    self.get_from_mongo(req=req, lookup={"blog": blog_id}), None
                )
                if post and post.get("order") is not None:
                    order = post.get("order") + 1
                    # save the order into the blog
                    get_resource_service("blogs").update(
                        blog_id, {"posts_order_sequence": order + 1}, blog
                    )
                else:
                    order = 0.00
        else:
            order = 0.00
        return float(order)

    def _update_scheduled_sequences(self, blog_id):
        """
        This fetches scheduled posts, sort them by published_date and
        sets proper order values
        """

        filters = [
            {"blog": str(blog_id)},
            {"deleted": False},
            {"published_date": {"$gt": date_to_str(utcnow())}},
        ]

        query = {"$and": filters}
        scheduled_posts = self.find(query).sort("published_date", pymongo.ASCENDING)

        for post in scheduled_posts:
            next_order = self.get_next_order_sequence(post["blog"])
            self.system_update(post["_id"], {"order": next_order}, post)

    def _scheduled_notification_if_needed(self, post, action="created"):
        """
        Check if the post it's been scheduled and send client notification
        """

        published_date = post.get("published_date")
        post["scheduled"] = published_date and arrow.get(published_date) > utcnow()

        # now let's schedule the notification so posts get fetched at proper datetime
        # but also let's append 10 more seconds to make sure it happens after
        if post["scheduled"]:
            eta_time = arrow.get(published_date).replace(seconds=+10)
            update_scheduled_post_blog_data.apply_async(
                args=[post, action], eta=eta_time
            )
            notify_scheduled_post.apply_async(args=[post, published_date], eta=eta_time)

    def _is_scheduled_post(self, post):
        published_date = post.get("published_date")
        return published_date and arrow.get(published_date) > utcnow()

    def check_post_permission(self, post):
        PUBLISH = "publish_post"
        CONTRIBUTE = "submit_post"

        def not_allowed():
            # SuperdeskApiError logs an error when it is constructed, so only
            # build it when the check actually fails.
            return SuperdeskApiError.forbiddenError(
                message="User does not have sufficient permissions."
            )

        to_be_checked = (
            dict(status=PostStatus.OPEN, privilege_required=PUBLISH),
            dict(status=PostStatus.SUBMITTED, privilege_required=CONTRIBUTE),
        )

        for rule in to_be_checked:
            if "post_status" in post and post["post_status"] == rule["status"]:
                if not current_user_has_privilege(rule["privilege_required"]):
                    raise not_allowed()

        # check if user is trying to "schedule" a post (meaning published_date in future)
        if "published_date" in post.keys():
            post_datetime = arrow.get(post["published_date"])
            if post_datetime > utcnow() and not current_user_has_privilege(PUBLISH):
                raise not_allowed()

    def on_create(self, docs):
        for doc in docs:
            self.check_post_permission(doc)
            validate_post_refs(doc, get_tenant_id() or doc.get("tenant_id"))
            doc["type"] = "composite"
            doc["order"] = self.get_next_order_sequence(doc.get("blog"))

            # if you publish a post directly which is not a draft it will have a published_date assigned
            if doc["post_status"] == PostStatus.OPEN:
                # published date will be set in a syndicated post or in scheduled post
                if "published_date" not in doc.keys():
                    doc["published_date"] = utcnow()
                doc["content_updated_date"] = doc["published_date"]
                doc["publisher"] = get_publisher()

        super().on_create(docs)
        # The duplicate check needs the `_id` that super() assigns.
        self.packageService.on_create(docs)
        go_prep.check_new_posts(docs)

    def on_created(self, docs):
        super().on_created(docs)
        posts = []
        out_service = get_resource_service("syndication_out")

        for doc in docs:
            blog_id = doc.get("blog")
            post = {}
            post["_id"] = doc.get("_id")
            post["blog"] = blog_id

            # Check if post has syndication_in entry.
            post["syndication_in"] = doc.get("syndication_in")
            post["published_date"] = doc.get("published_date")
            post["content_updated_date"] = doc.get("content_updated_date")

            self._scheduled_notification_if_needed(post, action="created")

            synd_in_id = doc.get("syndication_in")
            if synd_in_id:
                # Set post auto_publish to syndication_in auto_publish value.
                synd_in = get_resource_service("syndication_in").find_one(
                    _id=synd_in_id, req=None
                )
                if synd_in:
                    post["auto_publish"] = synd_in.get("auto_publish")

            posts.append(post)

            # invalidate cache for updated blog
            app.blog_cache.invalidate(blog_id)

            # Update blog post data if it is normal post and not scheduled post
            if not self._is_scheduled_post(doc):
                update_post_blog_data.delay(doc, action="created")

            # Update blog post embed
            update_post_blog_embed.delay(doc)

            # send post to consumer webhook
            if doc["post_status"] == PostStatus.OPEN:
                logger.info(
                    "Send document to consumers (if syndicated): {}".format(doc["_id"])
                )
                out_service.send_syndication_post(doc, action="created")

            # let's check for posts limits in blog and remove old one if needed
            if blog_id:
                check_limit_and_delete_oldest(blog_id)
                self._update_scheduled_sequences(blog_id)

        # send notifications
        push_notification(
            "posts", created=True, post_status=doc["post_status"], posts=posts
        )

    def on_update(self, updates, original):
        if updates.get("groups"):
            validate_post_refs(updates, original.get("tenant_id"))

        # check if the timeline is reordered
        if updates.get("order"):
            blog = get_resource_service("blogs").find_one(
                req=None, _id=original["blog"]
            )
            if blog["posts_order_sequence"] == updates["order"]:
                blog["posts_order_sequence"] = self.get_next_order_sequence(
                    original.get("blog")
                )

        """
        TODO: Review this block of code to understand why we are reassigning
        the blog ID from updates into the original. This seems unnecessary
        and should be investigated further.
        Also, if the comment is marked as deleted in updates, we can safely skip
        this block since we don't need to access the comment item anymore thus
        not causing a key error.
        """
        if original["post_status"] == "comment" and not updates.get("deleted", False):
            item = original["groups"][1]["refs"][0]["item"]
            original["blog"] = updates["blog"] = get_comment_blog_id(item)

            # if the length of the comment is not between 1 and 300 then we get an error
            check_comment_length(item["text"])

        # check if updates `content` is different than the original.
        content_diff = check_content_diff(updates, original)
        if content_diff:
            updates["content_updated_date"] = utcnow()

        # check permission
        post = original.copy()
        post.update(updates)
        self.check_post_permission(post)

        # when publishing, put the published item from drafts and contributions at the top of the timeline
        if updates.get("post_status") == "open" and original.get("post_status") in (
            "draft",
            "submitted",
            "comment",
        ):
            updates["order"] = self.get_next_order_sequence(original.get("blog"))
            # if you publish a post it will save a published date and register who did it
            if "published_date" not in updates.keys():
                updates["published_date"] = utcnow()
            updates["publisher"] = get_publisher()

            # if you publish a post and hasn't `content_updated_date` add it.
            if not updates.get("content_updated_date", False):
                updates["content_updated_date"] = updates["published_date"]

            # assure that the item info is kept if is needed.
            if (
                original.get("post_status") == "submitted"
                and original.get("original_creator", False)
                and updates.get("groups", False)
            ):
                item_resource = get_resource_service("items")
                for container in updates["groups"][1]["refs"]:
                    item_id = container.get("residRef")
                    found = item_resource.find_one(req=None, _id=item_id)
                    item_resource.update(
                        item_id,
                        {"original_creator": original.get("original_creator")},
                        found,
                    )

        # when unpublishing
        if (
            original.get("post_status") == "open"
            and updates.get("post_status") != "open"
        ):
            updates["unpublished_date"] = utcnow()

        self.packageService.on_update(updates, original)
        super().on_update(updates, original)
        go_prep.check_post_update(updates, original, content_diff)

    def on_updated(self, updates, original):
        super().on_updated(updates, original)
        out_service = get_resource_service("syndication_out")
        # invalidate cache for updated blog
        blog_id = original.get("blog")
        app.blog_cache.invalidate(blog_id)
        doc = original.copy()
        doc.update(updates)
        posts = []

        # send notifications
        if updates.get("deleted", False):
            # Update blog post data and embed for SEO-enabled blogs.
            update_post_blog_data.delay(doc, action="deleted")
            update_post_blog_embed.delay(doc)
            # Syndication.
            out_service.send_syndication_post(original, action="deleted")
            # Push notification.
            _posts = [{"post_id": original.get("_id"), "blog": blog_id}]
            push_notification("posts", deleted=True, posts=_posts)

            stats = get_blog_stats(blog_id)
            if stats:
                push_notification("blog:limits", blog_id=blog_id, stats=stats)
        else:
            # Update blog post data and embed for SEO-enabled blogs.
            update_post_blog_data.delay(doc, action="updated")
            update_post_blog_embed.delay(doc)

            # Syndication
            logger.info(
                "Send document to consumers (if syndicated): {}".format(doc["_id"])
            )
            posts.append(doc)

            self._scheduled_notification_if_needed(doc, action="updated")

            if updates.get("post_status") == "open":
                if original["post_status"] in ("submitted", "draft", "comment"):
                    # Post has been saved as contribution/draft, then published.
                    # Syndication will be sent with 'created' action.
                    out_service.send_syndication_post(doc, action="created")
                else:
                    out_service.send_syndication_post(doc, action="updated")
            # as far as the consumer is concerned, if a post is unpublished, it is effectively deleted
            elif original["post_status"] == "open":
                out_service.send_syndication_post(doc, action="deleted")

            push_notification("posts", updated=True, posts=posts)

    def on_deleted(self, doc):
        super().on_deleted(doc)
        # Invalidate cache for updated blog
        app.blog_cache.invalidate(doc.get("blog"))

        # Update blog post data and embed for SEO-enabled blogs.
        update_post_blog_data.delay(doc, action="deleted")
        update_post_blog_embed.delay(doc)

        # Syndication
        out_service = get_resource_service("syndication_out")
        out_service.send_syndication_post(doc, action="deleted")

        # Send notifications
        push_notification("posts", deleted=True)


def merge_flag_users(users, user_id):
    """Keep join order so every client lists the editors the same way."""
    return list(users) + [user_id] if user_id not in users else list(users)


class PostFlagResource(Resource):
    datasource = {"source": "post_flags"}
    schema = {
        "postId": Resource.rel("posts", type="string", embeddable=True, required=False),
        # Flag type because in future we might want to add
        # other types of flag like lock, unlock among others
        # flag_type edit => it's just used to show alert in frontend
        "flag_type": {"type": "string", "allowed": ["edit"], "default": "edit"},
        "users": {"type": "list", "nullable": True},
        # TTL for the flag, this ensures the flag doesn't stay there forever
        "expireAt": {"type": "datetime"},
    }

    resource_methods = ["POST"]
    item_methods = ["PUT", "GET", "DELETE"]
    privileges = {"GET": "posts", "POST": "posts", "DELETE": "posts"}

    mongo_indexes = {
        "edit_flag_ttl": ([("expireAt", 1)], {"expireAfterSeconds": 0}),
        "unique_flag_x_post": ([("postId", 1), ("flag_type", 1)], {"unique": True}),
    }


class PostFlagService(BaseService):
    """Manages edit flags that indicate which users are editing a post.

    Tenant isolation: flags reference a postId, and posts are tenant-scoped
    via PostsService (TenantAwareArchiveService). On create, the referenced
    post is validated via the tenant-filtered PostsService.find_one().
    """

    custom_hateoas = {"self": {"title": "Post Flag", "href": "/{location}/{_id}"}}

    def _validate_post_access(self, post_id):
        post = get_resource_service("posts").find_one(req=None, _id=post_id)
        if not post:
            raise SuperdeskApiError.notFoundError(message="Post not found")
        return post

    def create(self, docs, **kwargs):
        """
        Basically we override this to avoid repeated entries in flag.
        We need to check flag and postId, if exists we extract users and
        append them to new doc that will be created
        """

        userId = get_user()["_id"]

        for doc in docs:
            self._validate_post_access(doc["postId"])
            doc["users"] = [userId]
            doc["expireAt"] = utcnow() + datetime.timedelta(seconds=EDIT_POST_FLAG_TTL)

            doc_exists = self.find_one(
                req=None, postId=doc["postId"], flag_type=doc["flag_type"]
            )

            if doc_exists:
                doc["users"] = merge_flag_users(doc_exists["users"], userId)
                # super delete to avoid notification :)
                super().delete(lookup={"_id": doc_exists["_id"]})

        return super().create(docs, **kwargs)

    def complete_flag_info(self, flag):
        """
        Appends additional required information to flag registry like users data
        and hateoas data
        """
        if not flag:
            return

        users = []
        if "users" in flag:
            for userId in flag["users"]:
                users.append(
                    get_resource_service("liveblog_users").find_one(
                        req=None, _id=userId
                    )
                )
            flag["users"] = users

        # so this we have _links available for other methods in frontend
        build_custom_hateoas(
            PostFlagService.custom_hateoas, flag, location="post_flags"
        )

    def on_created(self, docs):
        for doc in docs:
            self.complete_flag_info(doc)

        # send notifications
        push_notification("posts:updateFlag", flags=docs)

    def delete(self, lookup):
        # this delete method it's kind of special, because it might delete just
        # the user which is leaving the editor but keep the flag because there are
        # more than one user editing the same post
        update = False
        flag = self.find_one(req=None, **lookup)

        if flag and flag.get("postId"):
            self._validate_post_access(flag["postId"])

        if len(flag["users"]) > 1:
            current_user = get_user()["_id"]
            updates = flag.copy()
            updates["users"].remove(ObjectId(current_user))
            flag = self.update(flag["_id"], updates, flag)
            update = True
        else:
            super().delete(lookup)

        self.complete_flag_info(flag)
        self.delete_notify(flag, update=update)

        return flag

    def delete_notify(self, flag, update=False):
        push_notification("posts:deletedFlag", flag=flag, update=update)


class BlogPostsResource(Resource):
    url = 'blogs/<regex("[a-f0-9]{24}"):blog_id>/posts'
    schema = PostsResource.schema
    datasource = PostsResource.datasource
    resource_methods = ["GET"]
    privileges = {"GET": "posts"}


class BlogPostsService(TenantAwareArchiveService, BlogPostsMixin, AuthorsMixin):
    def get(self, req, lookup):
        imd = req.args.items()
        for key in imd:
            if key[1][97:104] == "comment":  # TODO: fix
                if lookup.get("blog_id"):
                    lookup["client_blog"] = ObjectId(lookup["blog_id"])
                    del lookup["blog_id"]

        if lookup.get("blog_id"):
            blog_id = ObjectId(lookup["blog_id"])

            # Validate that the blog exists in the current tenant before querying posts
            blog = get_resource_service("blogs").find_one(req=None, _id=blog_id)
            if not blog:
                raise SuperdeskApiError.notFoundError(message="Blog not found")

            lookup["blog"] = blog_id
            del lookup["blog_id"]

        docs = super().get(req, lookup)
        self._enrich_blog_posts(docs)
        return docs

    def on_fetched(self, blog):
        super().on_fetched(blog)

        posts_flags_map = self._flags_for_posts(blog["_items"])

        for post in blog["_items"]:
            self._add_flags_info(post, posts_flags_map)

    def _flags_for_posts(self, posts):
        """
        Dictionary of {postId: flag} for later usage instead of hitting database
        """
        flags_map = {}

        post_ids = [post["_id"] for post in posts]
        for flag in get_resource_service("post_flags").find(
            {"postId": {"$in": post_ids}}
        ):
            flags_map[flag.get("postId")] = flag

        return flags_map

    def _add_flags_info(self, post, flags_map):
        # time to get info from editing flags
        flag = flags_map.get(post["_id"])

        # let's replace users id with real information
        if flag:
            users = []
            for userId in flag["users"]:
                users.append(
                    get_resource_service("liveblog_users").find_one(
                        req=None, _id=userId
                    )
                )
            flag["users"] = users

            # so this we have _links available for other methods in frontend
            build_custom_hateoas(
                PostFlagService.custom_hateoas, flag, location="post_flags"
            )
            post["edit_flag"] = flag

        return post
