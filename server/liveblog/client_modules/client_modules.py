import hashlib
import json
import logging

from copy import deepcopy
from bson import ObjectId
from urllib.parse import urlparse
from distutils.util import strtobool
from eve.utils import config, date_to_str
from flask_cors import CORS
from flask import Blueprint, request
from flask import current_app as app
from werkzeug.datastructures import MultiDict
from superdesk import get_resource_service
from superdesk.utc import utcnow

from superdesk.resource import Resource
from superdesk.services import BaseService
from superdesk.errors import SuperdeskApiError
from superdesk.users.users import UsersResource
from superdesk.metadata.utils import item_url
from liveblog.tenancy.context import tenant_context_from_blog
from liveblog.client_modules.context import public_tenant_context

from liveblog.blogs.blogs import BlogsResource
from liveblog.advertisements.collections import CollectionsService, CollectionsResource
from liveblog.advertisements.outputs import OutputsService, OutputsResource
from liveblog.advertisements.advertisements import (
    AdvertisementsService,
    AdvertisementsResource,
)
from liveblog.posts.posts import (
    PostsService,
    PostsResource,
    PostStatus,
    BlogPostsResource,
)
from liveblog.tenancy.service import TenantAwareArchiveService
from liveblog.items.items import ItemsResource, ItemsService
from liveblog.polls.polls import PollsResource, PollsService, poll_calculations
from liveblog.common import check_comment_length
from liveblog.blogs.blog import Blog
from liveblog.blogs.utils import blog_comments_override
from liveblog.posts.mixins import AuthorsMixin, BlogPostsMixin
from liveblog.posts import utils as post_utils
from liveblog.utils.api import api_error, api_response


blog_posts_blueprint = Blueprint("blog_posts", __name__)
voting_blueprint = Blueprint("polls", __name__)
CORS(blog_posts_blueprint)
CORS(voting_blueprint)
logger = logging.getLogger(__name__)

# Cache domains from https://cdn.ampproject.org/caches.json. Pages served by an
# AMP cache submit forms with `Origin: https://<publisher-host>.<cache domain>`.
AMP_CACHE_DOMAINS = ("cdn.ampproject.org", "bing-amp.com")


def client_posts_cache_key(req):
    # Built with sha1 rather than hash(): hash() is randomised per interpreter,
    # so every node sharing the Redis cache would compute a different key.
    digest = hashlib.sha1(
        json.dumps(req.__dict__, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return "lb_ClientBlogPostsService_get_%s" % digest


def _hide_tenant_id(value):
    """Remove `tenant_id` from a response, including the documents nested in it."""
    if isinstance(value, dict):
        value.pop("tenant_id", None)
        for nested in value.values():
            _hide_tenant_id(nested)
    elif isinstance(value, list):
        for nested in value:
            _hide_tenant_id(nested)


class HideTenantIdMixin:
    """
    Keep `tenant_id` out of what the public endpoints send back.

    Only the Eve response hooks drop it: documents fetched through the services
    keep it, because the tenant context of public requests is derived from it.
    """

    def on_fetched(self, docs):
        super().on_fetched(docs)
        _hide_tenant_id(docs)

    def on_fetched_item(self, doc):
        super().on_fetched_item(doc)
        _hide_tenant_id(doc)

    def on_created(self, docs):
        super().on_created(docs)
        _hide_tenant_id(docs)


class ClientUsersResource(Resource):
    datasource = {
        "source": "users",
        "projection": {
            "password": 0,
            "avatar": 0,
            "renditions": 0,
            "email": 0,
            "role": 0,
            "session_preferences": 0,
            "user_preferences": 0,
            "user_type": 0,
            "is_active": 0,
            "is_enabled": 0,
            "last_name": 0,
            "first_name": 0,
            "sign_off": 0,
            "needs_activation": 0,
            "_created": 0,
            "_updated": 0,
            "_etag": 0,
            "dateline_source": 0,
            "username": 0,
        },
    }

    public_methods = ["GET"]
    public_item_methods = ["GET"]
    item_methods = ["GET"]
    resource_methods = []
    schema = {}
    schema.update(UsersResource.schema)
    schema.update(
        {
            "current_url": {"type": "string", "nullable": True},
        }
    )


class ClientUsersService(HideTenantIdMixin, BaseService):
    def get(self, req, lookup):
        config.IF_MATCH = False
        return super().get(req, lookup)


class ClientBlogsResource(BlogsResource):
    datasource = {"source": "blogs", "default_sort": [("_updated", -1)]}
    public_methods = []
    public_item_methods = ["GET"]
    item_methods = ["GET"]
    resource_methods = []
    schema = {}
    schema.update(BlogsResource.schema)


class ClientBlogsService(HideTenantIdMixin, BaseService):
    pass


class ClientPostsResource(PostsResource):
    datasource = {
        "source": "archive",
        "elastic_filter": {"term": {"particular_type": "post"}},
        "default_sort": [("order", -1)],
    }
    public_methods = []
    public_item_methods = ["GET"]
    item_methods = ["GET"]
    resource_methods = []
    schema = {}
    schema.update(PostsResource.schema)


class ClientPostsService(HideTenantIdMixin, PostsService, AuthorsMixin):
    VISIBLE_STATUSES = (PostStatus.OPEN, PostStatus.COMMENT)

    def find_one(self, req, **lookup):
        with public_tenant_context(self, lookup.get("_id")) as post:
            if post is not None:
                return self._enrich_post(post)
        return None

    def _enrich_post(self, post):
        if post.get("post_status") not in self.VISIBLE_STATUSES:
            return None
        post_utils.calculate_post_type(post)
        post_utils.attach_syndication(post)
        self.complete_posts_info([post])
        return post


class ClientCollectionsResource(CollectionsResource):
    datasource = {"source": "collections", "default_sort": [("name", 1)]}
    internal_resource = True
    public_item_methods = ["GET"]
    item_methods = ["GET"]
    resource_methods = []
    schema = {}
    schema.update(CollectionsResource.schema)


class ClientCollectionsService(HideTenantIdMixin, CollectionsService):
    pass


class ClientOutputsResource(OutputsResource):
    datasource = {"source": "outputs", "default_sort": [("name", 1)]}
    internal_resource = True
    public_item_methods = ["GET"]
    item_methods = ["GET"]
    resource_methods = []
    schema = {}
    schema.update(OutputsResource.schema)


class ClientOutputsService(HideTenantIdMixin, OutputsService):
    pass


class ClientAdvertisementsResource(AdvertisementsResource):
    datasource = {"source": "advertisements", "default_sort": [("name", 1)]}
    internal_resource = True
    public_item_methods = ["GET"]
    item_methods = ["GET"]
    resource_methods = []
    schema = {}
    schema.update(AdvertisementsResource.schema)


class ClientAdvertisementsService(HideTenantIdMixin, AdvertisementsService):
    pass


class ClientItemsResource(ItemsResource):
    datasource = {
        "source": "archive",
        "elastic_filter": {"term": {"particular_type": "item"}},
        "default_sort": [("order", -1)],
    }
    public_methods = ["POST"]
    public_item_methods = ["GET", "POST"]
    item_methods = ["GET"]
    resource_methods = ["POST"]
    schema = {"client_blog": Resource.rel("client_blogs")}
    schema.update(ItemsResource.schema)


class ClientItemsService(HideTenantIdMixin, ItemsService):
    PUBLIC_FIELDS = ("text", "commenter", "client_blog")

    def find_one(self, req, **lookup):
        with public_tenant_context(self, lookup.get("_id")) as doc:
            return doc

    def on_create(self, docs):
        blog = _get_comment_blog(docs)
        for doc in docs:
            check_comment_length(doc.get("text") or "")
            _reset_non_public_fields(self, doc, self.PUBLIC_FIELDS)
            doc["item_type"] = "comment"
            doc["blog"] = doc["client_blog"]

        with tenant_context_from_blog(blog):
            _check_blog_accepts_comments(blog)
            super().on_create(docs)


def _get_comment_blog(docs):
    """Return the blog targeted by public comment docs, which must all target the same one."""
    blog_ids = {str(doc.get("client_blog") or "") for doc in docs}
    if len(blog_ids) != 1 or "" in blog_ids:
        raise SuperdeskApiError.badRequestError(
            message="Comments must target exactly one blog"
        )

    blog = get_resource_service("client_blogs").find_one(
        req=None, _id=docs[0]["client_blog"]
    )
    if not blog:
        raise SuperdeskApiError.notFoundError(message="Blog not found")
    return blog


def _check_blog_accepts_comments(blog):
    """Apply the same rule the embed uses to show or hide the comment form.

    A comment request does not say which embed it came from, and output channels
    render the blog with their own theme, so when the blog defers to the theme
    the main theme and every output theme are consulted.
    """
    allowed = blog_comments_override(blog)
    if allowed is None:
        allowed = any(
            theme_settings.get("canComment", False)
            for theme_settings in _blog_theme_settings(blog)
        )

    if not allowed:
        raise SuperdeskApiError.forbiddenError(
            message="Comments are disabled for this blog"
        )


def _blog_theme_settings(blog):
    theme_names = [blog.get("blog_preferences", {}).get("theme")]
    outputs = get_resource_service("outputs").find(
        {"blog": blog["_id"], "deleted": {"$ne": True}}
    )
    theme_names.extend(output.get("theme") for output in outputs)
    theme_settings_service = get_resource_service("theme_settings")
    for theme_name in dict.fromkeys(name for name in theme_names if name):
        yield theme_settings_service.get_settings_for_blog(blog, theme_name)


def _reset_non_public_fields(service, doc, public_fields):
    """Reset every field a public caller may not set to its schema default, or drop it.

    Eve has already validated the payload against the full archive schema, so any
    field there (e.g. `sticky`, `published_date`, `publisher`, `syndicated_creator`)
    could otherwise be set by an anonymous reader.
    """
    schema = app.config["DOMAIN"][service.datasource]["schema"]
    keep = set(public_fields) | {config.DATE_CREATED, config.LAST_UPDATED}
    for field in list(doc):
        if field in keep:
            continue
        if "default" in schema.get(field, {}):
            doc[field] = deepcopy(schema[field]["default"])
        else:
            del doc[field]


def _comment_groups(doc, blog):
    """Rebuild a public comment's groups around its single comment item.

    Refs are resolved later by `location` against any registered resource, so a
    client-supplied ref could pull another tenant's documents into the public feed.
    Only a ref to a comment item of the same blog (and tenant) is accepted.
    """
    refs = [
        ref
        for group in doc.get("groups") or []
        if group.get("id") == "main"
        for ref in group.get("refs", [])
    ]
    item_id = refs[0].get("residRef") if len(refs) == 1 else None
    item = (
        app.data.find_one_raw("archive", item_id) if isinstance(item_id, str) else None
    )
    if (
        not item
        or item.get("item_type") != "comment"
        or str(item.get("client_blog")) != str(blog["_id"])
        or str(item.get("tenant_id")) != str(blog.get("tenant_id"))
    ):
        raise SuperdeskApiError.badRequestError(
            message="A comment must reference one comment item of the same blog"
        )

    return [
        {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
        {"id": "main", "refs": [{"residRef": item_id}], "role": "grpRole:Main"},
    ]


# TODO: remove this resource and service as it is not needed/used
class ClientPollsResource(PollsResource):
    datasource = {
        "source": "polls",
        "search_backend": None,
        "default_sort": [("order", -1)],
    }
    public_methods = ["GET"]
    public_item_methods = ["GET"]
    item_methods = ["GET"]
    resource_methods = []
    schema = {"client_blog": Resource.rel("client_blogs")}
    schema.update(PollsResource.schema)


class ClientPollsService(HideTenantIdMixin, PollsService):
    def find_one(self, req, **lookup):
        with public_tenant_context(self, lookup.get("_id")) as doc:
            return doc


class ClientCommentsResource(PostsResource):
    datasource = {
        "source": "archive",
        "elastic_filter": {"term": {"particular_type": "post"}},
        "default_sort": [("order", -1)],
    }
    public_methods = ["POST"]
    public_item_methods = []
    item_methods = ["GET"]
    resource_methods = ["POST"]
    schema = {
        "client_blog": Resource.rel("client_blogs"),
        "blog": {"type": "string"},
    }
    schema.update(PostsResource.schema)


class ClientCommentsService(HideTenantIdMixin, PostsService):
    PUBLIC_FIELDS = ("client_blog", "groups")

    def on_create(self, docs):
        blog = _get_comment_blog(docs)
        for doc in docs:
            _reset_non_public_fields(self, doc, self.PUBLIC_FIELDS)
            doc["post_status"] = PostStatus.COMMENT
            # blog_id is kept also under the name blog as a string
            # so that it can be further used to auto-refresh the back-office
            doc["blog"] = str(doc["client_blog"])

        with tenant_context_from_blog(blog):
            _check_blog_accepts_comments(blog)
            for doc in docs:
                doc["groups"] = _comment_groups(doc, blog)
            super().on_create(docs)

    def on_created(self, docs):
        """Overrides parent to avoid logic that we don't need in the public endpoint"""
        _hide_tenant_id(docs)


class ClientBlogPostsResource(BlogPostsResource):
    url = 'client_blogs/<regex("[a-f0-9]{24}"):blog_id>/posts'
    schema = PostsResource.schema
    datasource = {
        "source": "archive",
        "elastic_filter": {"term": {"particular_type": "post"}},
        "default_sort": [("order", -1)],
    }
    public_methods = ["GET"]
    public_item_methods = ["GET"]
    item_methods = ["GET"]
    resource_methods = ["GET"]
    privileges = {"GET": "blogs"}
    item_url = item_url


class ClientBlogPostsService(
    HideTenantIdMixin, TenantAwareArchiveService, BlogPostsMixin, AuthorsMixin
):
    def get(self, req, lookup):
        allowed_params = {
            "start_date",
            "end_date",
            "include_fields",
            "exclude_fields",
            "max_results",
            "page",
            "version",
            "where",
            "q",
            "default_operator",
            "filter",
            "service",
            "subject",
            "genre",
            "urgency",
            "priority",
            "type",
            "item_source",
            "source",
        }

        _check_for_unknown_params(request, allowed_params)

        cache_key = client_posts_cache_key(req)
        blog_id = lookup.get("blog_id")

        blog_posts = app.blog_cache.get(blog_id, cache_key)

        if blog_posts is None:
            blog = get_resource_service("client_blogs").find_one(
                req=None, _id=ObjectId(blog_id)
            )
            if not blog:
                raise SuperdeskApiError.notFoundError(message="Blog not found")

            with tenant_context_from_blog(blog):
                lookup["blog"] = ObjectId(blog_id)
                del lookup["blog_id"]

                new_args = req.args.copy()
                query_source = json.loads(new_args.get("source", "{}"))

                post_filter = query_source.setdefault("post_filter", {})
                filter_must = post_filter.setdefault("bool", {}).setdefault("must", [])

                for must_el in filter_must:
                    if "range" in must_el:
                        must_el["range"]["published_date"] = {
                            "lte": date_to_str(utcnow())
                        }
                        break
                else:
                    filter_must.append(
                        {"range": {"published_date": {"lte": date_to_str(utcnow())}}}
                    )

                new_args["source"] = json.dumps(query_source)
                req.args = new_args

                blog_posts = super().get(req, lookup)
                self._enrich_blog_posts(blog_posts)

                for post in blog_posts.docs:
                    post_utils.calculate_post_type(post)
                    post_utils.attach_syndication(post)

                app.blog_cache.set(blog_id, cache_key, blog_posts)

        return blog_posts

    def on_fetched(self, blog):
        """Parent's class attach editing flag information so, we don't need it
        for frontend. Let's override the method without calling it"""
        _hide_tenant_id(blog)


class ClientOutputPostsResource(ClientBlogPostsResource):
    url = 'client_blogs/<regex("[a-f0-9]{24}"):blog_id>/<regex("[a-f0-9]{24}"):output_id>/posts'


class ClientOutputPostsService(ClientBlogPostsService):
    def get(self, req, lookup):
        blog = get_resource_service("client_blogs").find_one(
            req=None, _id=ObjectId(lookup.get("blog_id"))
        )
        if not blog:
            raise SuperdeskApiError.notFoundError(message="Blog not found")

        with tenant_context_from_blog(blog):
            return self._get_output_posts(req, lookup)

    def _get_output_posts(self, req, lookup):
        output = get_resource_service("outputs").find_one(
            req=None, _id=lookup.get("output_id")
        )
        if not output:
            raise SuperdeskApiError.notFoundError(message="output not found")

        output_tags = output.get("tags", [])

        if len(output_tags) > 0:
            new_args = req.args.copy()
            query_source = json.loads(new_args.get("source", "{}"))

            post_filter = query_source.setdefault("post_filter", {})
            must_filters = post_filter.setdefault("bool", {}).setdefault("must", [])

            # In case the request is provided with tags to filter the content, we loop
            # through the elastic `terms` query and check the tags
            isRequestFilteredByTags = len(must_filters) > 0

            if isRequestFilteredByTags:
                for must in must_filters:
                    if "terms" in must:
                        query_tags = must["terms"].get("tags", [])

                        if len(query_tags) == 0:
                            must["terms"] = {"tags": output_tags}
                        else:
                            must["terms"] = {
                                "tags": _filter_allowed_tags(query_tags, output_tags)
                            }
                        break
            else:
                # If not, then let's just add the tags from which are limiting the output channel
                must_filters.append({"terms": {"tags": output_tags}})

            new_args["source"] = json.dumps(query_source)
            req.args = new_args

        del lookup["output_id"]

        return super().get(req, lookup)


def _filter_allowed_tags(query_tags, output_tags):
    """
    Checks the tags coming from query against the ones set in
    the output channel's setting to display only the allowed content
    """

    return [x for x in query_tags if x in output_tags]


def _check_for_unknown_params(request, whitelist, allow_filtering=True):
    """Check if the request contains only allowed parameters.

    :param req: object representing the HTTP request
    :type req: `eve.utils.ParsedRequest`
    :param whitelist: iterable containing the names of allowed parameters.
    :param bool allow_filtering: whether or not the filtering parameter is
        allowed (True by default). Used for disallowing it when retrieving
        a single object.

    :raises SuperdeskApiError.badRequestError:
        * if the request contains a parameter that is not whitelisted
        * if the request contains more than one value for any of the
            parameters
    """
    if not request or not getattr(request, "args"):
        return
    request_params = request.args or MultiDict()

    if not allow_filtering:
        err_msg = (
            "Filtering{} is not supported when retrieving a "
            'single object (the "{param}" parameter)'
        )

        if "start_date" in request_params.keys():
            message = err_msg.format(" by date range", param="start_date")
            raise SuperdeskApiError.badRequestError(message=message)

        if "end_date" in request_params.keys():
            message = err_msg.format(" by date range", param="end_date")
            raise SuperdeskApiError.badRequestError(message=message)

    for param_name in request_params.keys():
        if param_name not in whitelist:
            raise SuperdeskApiError.badRequestError(
                message="Unexpected parameter ({})".format(param_name)
            )

        if len(request_params.getlist(param_name)) > 1:
            message = "Multiple values received for parameter ({})"
            raise SuperdeskApiError.badRequestError(message=message.format(param_name))


@blog_posts_blueprint.route("/api/client_item_comments/", methods=["POST"])
def create_amp_comment():
    data = request.values
    check_comment_length(data["text"])

    blog = get_resource_service("client_blogs").find_one(
        req=None, _id=ObjectId(data["client_blog"])
    )
    if not blog:
        return api_error("Blog not found", 404)

    origin = request.headers.get("Origin")
    source_origin = data.get("__amp_source_origin")
    if not _is_allowed_amp_origin(blog, origin, source_origin):
        return api_error("Origin not allowed", 403)

    with tenant_context_from_blog(blog):
        item_data = dict()
        item_data["text"] = data["text"]
        item_data["commenter"] = data["commenter"]
        item_data["blog"] = item_data["client_blog"] = data["client_blog"]
        item_data["item_type"] = "comment"
        items = get_resource_service("client_items")
        item_id = items.post([item_data])[0]

        comment_data = dict()
        comment_data["post_status"] = "comment"
        comment_data["blog"] = comment_data["client_blog"] = item_data["blog"]
        comment_data["groups"] = [
            {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
            {"id": "main", "refs": [{"residRef": item_id}], "role": "grpRole:Main"},
        ]

        post_comments = get_resource_service("client_posts")
        post_comment = post_comments.post([comment_data])[0]

        comment = post_comments.find_one(req=None, _id=post_comment)

    _hide_tenant_id(comment)
    resp = api_response(comment, 201)
    if origin:
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Access-Control-Allow-Credentials"] = "true"
        resp.headers.add("Vary", "Origin")
    if source_origin:
        resp.headers["AMP-Access-Control-Allow-Source-Origin"] = source_origin
        resp.headers[
            "Access-Control-Expose-Headers"
        ] = "AMP-Access-Control-Allow-Source-Origin"
    return resp


def _origin_host(url):
    """Return the lowercased `host[:port]` of an origin or URL, `None` if absent.

    Schemes are ignored on purpose: blog public URLs can be protocol relative
    or use `EMBED_PROTOCOL`, which does not always match the page's scheme.
    """
    if not url:
        return None
    if url.startswith("//"):
        url = "https:" + url
    return urlparse(url).netloc.lower() or None


def _amp_publisher_hosts(blog):
    """Hosts an AMP page of `blog` can be served from, besides the AMP caches."""
    public_urls = blog.get("public_urls") or {}
    server_url = "{}{}".format(
        app.config.get("EMBED_PROTOCOL") or "", app.config.get("SERVER_NAME") or ""
    )
    urls = [
        blog.get("public_url"),
        server_url,
        app.config.get("CLIENT_URL"),
        *app.config.get("AMP_ALLOWED_SOURCE_ORIGINS", []),
        *(public_urls.get("theme") or {}).values(),
        *(public_urls.get("output") or {}).values(),
    ]
    return {host for host in map(_origin_host, urls) if host}


def _is_amp_cache_origin(origin):
    parsed = urlparse(origin)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and any(
        host.endswith("." + domain) for domain in AMP_CACHE_DOMAINS
    )


def _is_allowed_amp_origin(blog, origin, source_origin):
    """Check the request origins as required by the AMP CORS spec.

    `Origin` must be the publisher or an AMP cache. `__amp_source_origin`, only
    sent by older AMP runtimes, must be the publisher. Requests without
    `Origin` (same origin, non browser clients) are not CORS requests and pass.
    """
    publisher_hosts = _amp_publisher_hosts(blog)
    if source_origin and _origin_host(source_origin) not in publisher_hosts:
        return False
    if origin:
        return _origin_host(origin) in publisher_hosts or _is_amp_cache_origin(origin)
    return True


@blog_posts_blueprint.route("/api/v2/client_blogs/<blog_id>/posts", methods=["GET"])
def get_blog_posts(blog_id):
    blog = Blog(blog_id)
    kwargs = {}

    # Get boolean arguments and cast string values to bool.
    try:
        kwargs["sticky"] = strtobool(request.args.get("sticky", "0"))
        kwargs["highlight"] = strtobool(request.args.get("highlight", "0"))
    except ValueError as e:
        return api_error(str(e), 403)

    # Get default ordering.
    ordering = request.args.get("ordering", Blog.default_ordering)
    if ordering not in Blog.ordering:
        return api_error('"{}" is not valid'.format(ordering), 403)
    kwargs["ordering"] = ordering

    # Get page & limit.
    try:
        kwargs["page"] = int(request.args.get("page", Blog.default_page))
        kwargs["limit"] = int(request.args.get("limit", Blog.default_page_limit))
    except ValueError as e:
        return api_error(str(e), 403)

    # Check page value.
    if kwargs["page"] < 1:
        return api_error('"page" value is not valid.', 403)

    # Check max page limit.
    if kwargs["limit"] > Blog.max_page_limit:
        return api_error('"limit" value is not valid.', 403)

    try:
        all_posts = strtobool(request.args.get("all_posts", "0"))
    except ValueError as e:
        return api_error(str(e), 403)

    if app.config.get("SUPERDESK_TESTING", False) and all_posts:
        kwargs["all_posts"] = True

    with tenant_context_from_blog(blog._blog):
        response_data = blog.posts(wrap=True, **kwargs)
        result_data = convert_posts(response_data, blog)
    return api_response(result_data, 200)


@voting_blueprint.route("/api/client_poll_vote/<poll_id>", methods=["POST"])
def client_poll_vote(poll_id):
    """
    Handles the voting action for a poll.

    This function allows users to vote for a specific option in a poll. It performs the following steps:
    1. Validate the request data
    2. Retrieve the poll and validate selected option
    3. Increment the vote count
    4. Update associated blog posts to reflect change on embed

    Returns:
        JSON response with code:
            - 201: If the vote is successfully recorded.
            - 400: If the request is invalid
            - 404: If option_selected/poll is not found
            - 422: If an error occurs during vote update.

    **TODO:**
    * Add rate limiter decorator on endpoint
    """
    data = request.json
    option_selected = data.get("option_selected", None)
    if option_selected is None:
        return api_error("Please select a voting option.", 400)

    poll = get_resource_service("client_polls").find_one(req=None, _id=poll_id)
    if poll is None:
        return api_error("Error: Poll not found", 404)

    poll_body = poll.get("poll_body", {})
    answers = poll_body.get("answers", [])
    option_exists = any(answer.get("option") == option_selected for answer in answers)
    if not option_exists:
        return api_error(
            f"Error: Option '{option_selected}' not found in poll answers", 404
        )

    with tenant_context_from_blog(poll):
        polls = get_resource_service("polls")
        result = polls.find_and_modify(
            query={"_id": poll_id, "poll_body.answers.option": option_selected},
            update={"$inc": {"poll_body.answers.$.votes": 1}},
            new=True,
        )

        if result is None:
            return api_error("Error: Unable to update poll votes", 422)

        blog_id = poll.get("blog")
        post_utils.update_associated_post(blog_id, poll_id)

    return api_response({"_status": "OK", "message": "Vote placed successfully"}, 201)


# convert posts - add items in post
def convert_posts(response_data, blog):
    fields = [
        "_id",
        "_etag",
        "_created",
        "_updated",
        "blog",
        "lb_highlight",
        "sticky",
        "deleted",
        "post_status",
        "published_date",
        "unpublished_date",
    ]

    for i, post in enumerate(response_data["_items"]):
        doc = {k: post.get(k) for k in fields}

        # add items in post
        doc["items"] = []
        for g in post.get("groups", []):
            if g["id"] != "main":
                continue

            for item in g["refs"]:
                doc["items"].append(_get_converted_item(item["item"]))

        # add authorship
        publisher = {}
        publisher["display_name"] = post["publisher"]["display_name"]
        publisher["picture_url"] = post["publisher"].get("picture_url", "")
        doc["publisher"] = publisher

        response_data["_items"][i] = doc

    # Add additional blog metadata to response _meta.
    response_data["_meta"]["last_updated_post"] = blog._blog.get("last_updated_post")
    response_data["_meta"]["last_created_post"] = blog._blog.get("last_created_post")
    return response_data


def _get_converted_item(item):
    converted = {}
    converted["_id"] = item["_id"]
    item_type = item["item_type"]
    converted["item_type"] = item_type
    converted["text"] = item["text"]

    if item_type == "embed":
        converted["meta"] = item["meta"]
    elif item_type == "quote":
        converted["meta"] = item["meta"]
    elif item_type == "image":
        meta = {}
        meta["caption"] = item["meta"]["caption"]
        meta["credit"] = item["meta"]["credit"]
        converted["meta"] = meta
        converted["renditions"] = item["meta"]["media"]["renditions"]
    elif item_type == "poll":
        converted["poll_body"] = poll_calculations(item["poll_body"])

    return converted
