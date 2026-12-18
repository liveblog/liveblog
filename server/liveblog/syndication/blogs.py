import datetime
import logging

from eve.utils import str_to_date
from flask import Blueprint, abort, g, request
from flask_cors import CORS
from liveblog.blogs.schema import blogs_schema
from liveblog.posts.posts import PostsResource
from liveblog.tenancy.context import reset_current_tenant_id, set_current_tenant_id
from superdesk import get_resource_service
from superdesk.services import BaseService

from .auth import ConsumerApiKeyAuth, CustomAuthResource
from liveblog.utils.api import api_error, api_response

logger = logging.getLogger("superdesk")
blogs_blueprint = Blueprint("syndication_blogs", __name__)
CORS(blogs_blueprint)


class ConsumerTenantService(BaseService):
    """Read service limited to the tenant of the consumer making the request."""

    def get(self, req, lookup):
        lookup = lookup or {}
        # Both resources are listed from Elasticsearch (for blogs despite
        # search_backend None, the backend comes from the "blogs" source config),
        # where tenant_id is a string.
        lookup["tenant_id"] = str(g.consumer.get("tenant_id"))
        return super().get(req, lookup)

    def find_one(self, req, **lookup):
        # Checked on the result because find_one can fall back to Elasticsearch,
        # which matches on _id alone.
        item = super().find_one(req, **lookup)
        if item and str(item.get("tenant_id")) == str(g.consumer.get("tenant_id")):
            return item
        return None


class BlogService(ConsumerTenantService):
    notification_key = "syndication_blogs"


class BlogResource(CustomAuthResource):
    url = "syndication/blogs"
    authentication = ConsumerApiKeyAuth
    datasource = {
        "source": "blogs",
        "search_backend": None,
        "default_sort": [("_updated", -1)],
        "filter": {"syndication_enabled": True},
        "projection": {"syndication_enabled": 0},
    }
    schema = blogs_schema
    item_methods = ["GET"]
    resource_methods = ["GET"]


class BlogPostsService(ConsumerTenantService):
    notification_key = "syndication_blog_posts"

    def get(self, req, lookup):
        if lookup.get("blog_id"):
            lookup["blog"] = lookup["blog_id"]
            del lookup["blog_id"]
        return super().get(req, lookup)


class BlogPostsResource(CustomAuthResource):
    url = 'syndication/blogs/<regex("[a-f0-9]{24}"):blog_id>/posts'
    schema = PostsResource.schema
    datasource = {
        "source": "archive",
        "search_backend": "elastic",
        "elastic_filter": {"term": {"particular_type": "post"}},
        "default_sort": [("order", -1)],
    }
    authentication = ConsumerApiKeyAuth
    item_methods = ["GET"]
    resource_methods = ["GET"]
    privileges = {"GET": "posts"}


def _create_blogs_syndicate(blog_id, consumer_blog_id, auto_retrieve, start_date):
    # Get the blog to be syndicated - must be enabled for syndication
    blogs_service = get_resource_service("blogs")
    blog = blogs_service.find_one(req=None, checkUser=False, _id=blog_id)
    if blog is None:
        return api_error(
            'No blog available for syndication with given id "{}".'.format(blog_id), 409
        )
    if not blog.get("syndication_enabled", False):
        return api_error("blog is not enabled for syndication", 409)

    out_service = get_resource_service("syndication_out")
    consumer_id = str(g.consumer["_id"])
    out_syndication = out_service.get_syndication(
        consumer_id, blog_id, consumer_blog_id
    )
    if out_syndication:
        return api_error('Syndication already sent for blog "{}".'.format(blog_id), 409)

    if not start_date:
        # TODO: Find a way to force value to None, as it's ignoring schema settings.
        # we are forced to set a date in the past, as python-eve is saving by default to datetime.datetime.now().
        start_date = datetime.datetime(2010, 1, 1, 0, 0, 0)

    doc = {
        "blog_id": blog_id,
        "consumer_id": consumer_id,
        "consumer_blog_id": consumer_blog_id,
        "start_date": start_date,
        "auto_retrieve": auto_retrieve,
    }

    syndication_id = out_service.post([doc])[0]
    syndication = out_service.find_one(_id=syndication_id, req=None)
    return api_response(
        {
            "token": syndication["token"],
            "producer_blog_title": blog["title"],
            "consumer_blog_id": consumer_blog_id,  # we return it anyway for consistency.
            "_status": "OK",
        },
        201,
    )


def _update_blogs_syndicate(blog_id, consumer_blog_id, auto_retrieve, start_date):
    out_service = get_resource_service("syndication_out")
    consumer_id = str(g.consumer["_id"])
    syndication_out = out_service.get_syndication(
        consumer_id, blog_id, consumer_blog_id
    )
    if not syndication_out:
        return api_error('Syndication not sent for blog "{}".'.format(blog_id), 404)
    out_service.update(
        syndication_out["_id"],
        {"start_date": start_date, "auto_retrieve": auto_retrieve},
        syndication_out,
    )
    return api_response({"_status": "OK"}, 200)


def _delete_blogs_syndicate(blog_id, consumer_blog_id):
    out_service = get_resource_service("syndication_out")
    consumer_id = str(g.consumer["_id"])
    out_syndication = out_service.get_syndication(
        consumer_id, blog_id, consumer_blog_id
    )
    if not out_syndication:
        logger.warning('Syndication already deleted for blog "{}".'.format(blog_id))
        return api_response({}, 204)
    else:
        out_service.delete(
            {
                "$and": [
                    {"blog_id": blog_id},
                    {"consumer_id": consumer_id},
                    {"consumer_blog_id": consumer_blog_id},
                ]
            }
        )
        return api_response({}, 204)


@blogs_blueprint.route(
    "/api/syndication/blogs/<string:blog_id>/syndicate",
    methods=["POST", "PATCH", "DELETE"],
)
def blogs_syndicate(blog_id):
    data = request.get_json(silent=True) or {}
    start_date = data.get("start_date")
    auto_retrieve = data.get("auto_retrieve", True)
    if start_date:
        try:
            start_date = str_to_date(start_date)
        except ValueError:
            return api_error("start_date is not valid.", 400)

    consumer_blog_id = data.get("consumer_blog_id")
    if not consumer_blog_id:
        return api_error('Missing "consumer_blog_id" in form data.', 422)

    if request.method == "DELETE":
        return _delete_blogs_syndicate(blog_id, consumer_blog_id)
    elif request.method == "PATCH":
        return _update_blogs_syndicate(
            blog_id, consumer_blog_id, auto_retrieve, start_date
        )
    else:
        return _create_blogs_syndicate(
            blog_id, consumer_blog_id, auto_retrieve, start_date
        )


def _blogs_blueprint_auth():
    auth = ConsumerApiKeyAuth()
    authorized = auth.authorized(allowed_roles=[], resource="syndication_blogs")
    if not authorized:
        return abort(401, "Authorization failed.")
    # The routes run as the consumer's tenant: lookups only see its blogs and
    # syndications, and new syndications are stamped with it.
    g._tenant_token = set_current_tenant_id(g.consumer.get("tenant_id"))


def _blogs_blueprint_teardown(exc):
    token = g.pop("_tenant_token", None)
    if token:
        reset_current_tenant_id(token)


blogs_blueprint.before_request(_blogs_blueprint_auth)
blogs_blueprint.teardown_request(_blogs_blueprint_teardown)
