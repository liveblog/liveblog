import re
import logging
import requests
import tempfile
import base64
import imghdr

from flask_cors import CORS
from bson.objectid import ObjectId
from bson.json_util import dumps
from eve.utils import ParsedRequest
from requests.exceptions import RequestException
from werkzeug.datastructures import FileStorage
from flask import Blueprint, abort, request, make_response

from superdesk.utc import utcnow
from superdesk import get_resource_service
from superdesk.notification import push_notification
from superdesk.filemeta import set_filemeta
from superdesk.metadata.utils import extra_response_fields, item_url
from superdesk.resource import Resource

from liveblog.archive.schema import item_schema
from liveblog.auth.token_auth import LiveBlogTokenAuth
from liveblog.billing import prep as go_prep
from liveblog.common import get_user, update_dates_for
from liveblog.tenancy.service import TenantAwareArchiveService
from liveblog.tenancy.filters import tenant_elastic_filter, combine_elastic_filters


logger = logging.getLogger("superdesk")
drag_and_drop_blueprint = Blueprint("drag_and_drop", __name__)
CORS(drag_and_drop_blueprint)


class ItemsResource(Resource):
    def _elastic_filter_by_type():
        return {"term": {"particular_type": "item"}}

    datasource = {
        "source": "archive",
        "elastic_filter_callback": combine_elastic_filters(
            tenant_elastic_filter, _elastic_filter_by_type
        ),
        "default_sort": [("_updated", -1)],
    }
    versioning = False
    extra_response_fields = extra_response_fields
    item_url = item_url
    etag_ignore_fields = ["highlights", "broadcast"]
    resource_methods = ["GET", "POST"]
    item_methods = ["GET", "PATCH", "PUT", "DELETE"]

    schema = item_schema()
    privileges = {"GET": "posts", "POST": "posts", "PATCH": "posts", "DELETE": "posts"}


class ItemsService(TenantAwareArchiveService):
    embed_providers = {
        "twitter": [
            re.compile(
                "https?://(?:www|mobile\.)?twitter\.com/(?:#!/)?[^/]+/status(?:es)?/(?P<original_id>\d+)/?$"
            ),
            re.compile("https?://(www\.)?t\.co/(?P<original_id>[a-zA-Z0-9]+)"),
        ],
        "youtube": [
            re.compile(
                "https?://(?:[^\.]+\.)?youtube\.com/watch/?\?(?:.+&)?v=(?P<original_id>[^&]+)"
            ),
            re.compile("https?://(www\.)?youtu\.be/(?P<original_id>[a-zA-Z0-9_-]+)"),
        ],
        "instagram": [
            re.compile(
                "https?://(www\.)?instagr(?:\.am|am\.com)/p/(?P<original_id>[^/]+)"
            )
        ],
        "facebook": [re.compile("https?://(www\.)?facebook.com/(?P<original_id>.*)")],
    }

    def set_embed_metadata(self, doc):
        """
        Set additional embed metadata.
        :param doc:
        :return: None
        """
        original_url = doc["meta"].get("original_url")
        if not original_url:
            logger.info(
                'Unable to find original_url in item "{}" meta.'.format(doc["_id"])
            )
            return
        provider_name = doc["meta"]["provider_name"].lower()
        if provider_name in self.embed_providers:
            for original_id_re in self.embed_providers[provider_name]:
                match = original_id_re.match(original_url)
                if match:
                    original_id = match.group("original_id")
                    doc["meta"]["original_id"] = original_id
                    return doc

    def get(self, req, lookup):
        if req is None:
            req = ParsedRequest()
        docs = super().get(req, lookup)
        return docs

    def find_one(self, req, **lookup):
        # The datasource restricts `particular_type` on Elastic only. Lookups by id
        # read Mongo, where posts and uploaded media of the tenant would match too.
        lookup["particular_type"] = "item"
        return super().find_one(req, **lookup)

    def on_create(self, docs):
        super().on_create(docs)

        for doc in docs:
            update_dates_for(doc)
            doc["original_creator"] = str(get_user().get("_id"))

            is_item_embed_type = doc.get("item_type") == "embed"
            if is_item_embed_type:
                set_filemeta(doc, doc["meta"])
                self.set_embed_metadata(doc)

        return doc

    def on_created(self, docs):
        super().on_created(docs)
        push_notification("items", created=1)

    def on_update(self, updates, original):
        super().on_update(updates, original)
        user = get_user()
        updates["versioncreated"] = utcnow()
        updates["version_creator"] = str(user.get("_id"))
        go_prep.check_item_update(updates, original)

    def on_updated(self, updates, original):
        super().on_updated(updates, original)
        push_notification("items", updated=1)

    def on_deleted(self, doc):
        super().on_deleted(doc)
        push_notification("items", deleted=1)


class BlogItemsResource(Resource):
    url = 'blogs/<regex("[a-f0-9]{24}"):blog_id>/items'
    schema = ItemsResource.schema
    extra_response_fields = extra_response_fields
    item_url = item_url
    etag_ignore_fields = ["highlights", "broadcast"]
    versioning = True
    item_methods = ["GET", "PATCH", "PUT"]

    def _elastic_filter_by_type():
        return {"term": {"particular_type": "item"}}

    datasource = {
        "source": "archive",
        "elastic_filter_callback": combine_elastic_filters(
            tenant_elastic_filter, _elastic_filter_by_type
        ),
        "default_sort": [("_updated", -1)],
    }
    resource_methods = ["GET"]
    privileges = {"GET": "posts"}


class BlogItemsService(TenantAwareArchiveService):
    def get(self, req, lookup):
        if lookup.get("blog_id"):
            blog_id = ObjectId(lookup["blog_id"])

            # Validate that the blog exists in the current tenant before querying items
            from superdesk.errors import SuperdeskApiError

            blogs_service = get_resource_service("blogs")
            blog = blogs_service.find_one(req=None, _id=blog_id)
            if not blog:
                raise SuperdeskApiError.notFoundError(message="Blog not found")

            lookup["blog"] = blog_id
            del lookup["blog_id"]
        return super().get(req, lookup)


def _drag_and_drop_auth():
    # CORS preflight requests never carry the Authorization header.
    if request.method == "OPTIONS":
        return

    if not LiveBlogTokenAuth().authorized([], "archive", "POST"):
        return abort(401, "Authorization failed.")


drag_and_drop_blueprint.before_request(_drag_and_drop_auth)


@drag_and_drop_blueprint.route("/api/archive/draganddrop/", methods=["POST"])
def drag_and_drop():
    data = request.get_json()
    url = data["image_url"]

    # check for base64 image data url
    if url.startswith("data:image/"):
        archive = handle_base64_image(url)
        return make_response(dumps(archive), 201)

    try:
        response = requests.get(url, timeout=5)
    except (ConnectionError, RequestException):
        return make_response('Unable to get url: "{}"'.format(url), 406)
    fd = tempfile.NamedTemporaryFile()
    for chunk in response.iter_content(chunk_size=1024):
        if chunk:
            fd.write(chunk)
    fd.seek(0)

    content_type = response.headers.get("content-type")
    if "image" not in content_type:
        return make_response("Invalid content_type {}".format(content_type), 406)

    item_data = dict()
    item_data["type"] = "picture"
    item_data["media"] = FileStorage(stream=fd, content_type=content_type)
    archive_service = get_resource_service("archive")
    archive_id = archive_service.post([item_data])[0]
    archive = archive_service.find_one(req=None, _id=archive_id)

    return make_response(dumps(archive), 201)


def handle_base64_image(img_url):
    base64_img = img_url.split(",")[1]
    decoded_img = base64.b64decode(base64_img)
    fd = tempfile.NamedTemporaryFile()
    fd.write(decoded_img)
    fd.seek(0)
    content_type = "image/" + imghdr.what(fd)
    item_data = dict()
    item_data["type"] = "picture"
    item_data["media"] = FileStorage(stream=fd, content_type=content_type)
    archive_service = get_resource_service("archive")
    archive_id = archive_service.post([item_data])[0]
    archive = archive_service.find_one(req=None, _id=archive_id)
    return archive
