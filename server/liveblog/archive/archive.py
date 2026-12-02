"""The `archive` resource: media files uploaded into the `archive` collection.

The client uploads a file here, then edits its metadata. Posts and items live in
the same collection but are served by their own resources.
"""
import logging
from copy import deepcopy

import flask
from bson import ObjectId
from flask import current_app as app
from superdesk.errors import SuperdeskApiError
from superdesk.filemeta import set_filemeta
from superdesk.media.media_operations import decode_metadata, process_file_from_stream
from superdesk.media.renditions import (
    delete_file_on_error,
    generate_renditions,
    get_renditions_spec,
)
from superdesk.metadata.item import CONTENT_TYPE, GUID_TAG
from superdesk.metadata.utils import extra_response_fields, generate_guid, item_url
from superdesk.resource import Resource
from superdesk.upload import url_for_media
from superdesk.utils import ListCursor

from liveblog.archive.schema import item_schema
from liveblog.archive.service import ArchiveContentService
from liveblog.tenancy import get_tenant_id
from liveblog.tenancy.service import _keep_tenant_id, is_system_context

logger = logging.getLogger("superdesk")

MEDIA_TYPES = {
    "image": CONTENT_TYPE.PICTURE,
    "audio": CONTENT_TYPE.AUDIO,
    "video": CONTENT_TYPE.VIDEO,
}


# Post-only fields, declared for the Elastic mapping alone: posts are sorted on
# them, and Elastic rejects a sort on a field that has no mapping yet.
POST_SORT_FIELDS = {
    "order": {"type": "float", "mapping": {"type": "float"}},
    "published_date": {"type": "datetime"},
}


def media_schema():
    """Item schema without the item defaults.

    The resource named like the collection sets the Elastic mapping of the whole
    `archive` collection, so it declares the item fields too. A media document
    must not get `particular_type: item`: once stamped with a tenant it would match
    the `items` resource and become editable through it.
    """
    schema = item_schema()
    for field in ("particular_type", "group_type", "meta"):
        schema[field].pop("default")
    schema.update(deepcopy(POST_SORT_FIELDS))
    return schema


class ArchiveResource(Resource):
    schema = media_schema()
    extra_response_fields = extra_response_fields
    item_url = item_url
    datasource = {"search_backend": "elastic"}
    etag_ignore_fields = ["highlights", "broadcast"]
    resource_methods = ["POST"]
    item_methods = ["GET", "PATCH"]
    privileges = {"POST": "archive", "PATCH": "archive"}


def _as_object_id(tenant_id):
    return ObjectId(tenant_id) if isinstance(tenant_id, str) else tenant_id


def _embedded_ids(req, lookup):
    """The ids of an `?embedded=` read, which Eve does through `get` with no
    request and a lookup `{"$or": [{"_id": <id>}, ...]}`; None for any other read."""
    if req is not None or not lookup or set(lookup) != {"$or"}:
        return None
    clauses = lookup["$or"]
    if not clauses or not all(
        isinstance(clause, dict) and set(clause) == {"_id"} for clause in clauses
    ):
        return None
    return [clause["_id"] for clause in clauses]


class ArchiveService(ArchiveContentService):
    """Stores uploaded media files and the documents describing them.

    `find_one` serves the HTTP item routes, data relations (`blogs.picture`,
    `outputs.logo`) and `?embedded=` (through `get`, see `_embedded_ids`): it only
    finds media documents of the caller's tenant or without a tenant (shared, so
    read-only). Otherwise the bulk methods stay unrestricted: tasks use them on the
    whole collection.
    """

    def on_create(self, docs):
        for doc in docs:
            if doc.get("media") is None:
                raise SuperdeskApiError.badRequestError(message="No media found")

        if not is_system_context():
            tenant_id = _as_object_id(get_tenant_id(required=True))
            for doc in docs:
                doc["tenant_id"] = tenant_id

        super().on_create(docs)

        for doc in docs:
            doc["guid"] = generate_guid(type=GUID_TAG)
            self._store_media(doc)

    def _store_media(self, doc):
        content = doc["media"]
        file_name, content_type, metadata = process_file_from_stream(
            content, content_type=content.mimetype
        )
        file_type = content_type.split("/")[0]
        if file_type not in MEDIA_TYPES:
            raise SuperdeskApiError.badRequestError(message="Unsupported media type")

        content.seek(0)
        doc["media"] = app.media.put(
            content, filename=file_name, content_type=content_type, metadata=metadata
        )
        inserted = [doc["media"]]

        try:
            doc["type"] = MEDIA_TYPES[file_type]
            doc["renditions"] = generate_renditions(
                content,
                doc["media"],
                inserted,
                file_type,
                content_type,
                get_renditions_spec(no_custom_crops=True),
                url_for_media,
            )
            doc["mimetype"] = content_type
            set_filemeta(doc, decode_metadata(metadata))
        except Exception as error:
            logger.exception(error)
            for file_id in inserted:
                delete_file_on_error(doc, file_id)
            raise SuperdeskApiError.internalError(message="Failed to process media")

    def on_update(self, updates, original):
        if not is_system_context() and not original.get("tenant_id"):
            # Eve answers 400 for a SuperdeskApiError raised while patching.
            flask.abort(403, description="Media shared by all tenants cannot be edited")
        super().on_update(updates, original)

    def update(self, id, updates, original):
        _keep_tenant_id(updates, original)
        return super().update(id, updates, original)

    def get(self, req, lookup):
        ids = _embedded_ids(req, lookup)
        if ids is None:
            return super().get(req, lookup)
        docs = (self.find_one(req=None, _id=_id) for _id in ids)
        return ListCursor([doc for doc in docs if doc])

    def find_one(self, req, **lookup):
        lookup["type"] = {"$in": list(MEDIA_TYPES.values())}
        tenant_id = self._lookup_tenant_id()
        if tenant_id:
            lookup["$or"] = [
                {"tenant_id": tenant_id},
                {"tenant_id": {"$exists": False}},
            ]
        # Mongo only: EveBackend.find_one falls back to Elastic, which looks a
        # document up by `_id` alone and would drop the type and tenant conditions.
        backend = app.data._backend(self.datasource)
        return backend.find_one(self.datasource, req=req, **lookup)

    def _lookup_tenant_id(self):
        """The tenant a lookup is restricted to, None for no restriction.

        Anonymous requests without a tenant context only get here through
        `?embedded=` on the public `client_*` resources (Eve refuses them on the
        `archive` routes before the service runs), so they are not restricted.
        """
        if is_system_context():
            return None
        if not flask.g.get("user"):
            return _as_object_id(get_tenant_id(required=False))
        return _as_object_id(get_tenant_id(required=True))
