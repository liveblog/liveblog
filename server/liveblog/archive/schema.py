"""Schema of the documents stored in the `archive` collection.

Posts, items and uploaded media share the collection. Eve only returns the fields
a schema declares, and the `archive` resource's schema is the Elastic mapping of
the whole collection, so a field dropped here disappears from stored documents
and from the index mapping. Each call returns a fresh copy, so no module mutates
a schema dict that another module owns.
"""
from copy import deepcopy

from superdesk.metadata.item import metadata_schema, not_analyzed
from superdesk.resource import Resource

ARCHIVE_SCHEMA_FIELDS = {
    "old_version": {
        "type": "number",
    },
    "last_version": {
        "type": "number",
    },
    "task": {"type": "dict"},
    "publish_schedule": {"type": "datetime", "nullable": True},
    "schedule_settings": {
        "type": "dict",
        "nullable": True,
        "schema": {
            "time_zone": {"type": "string", "nullable": True},
            "utc_publish_schedule": {"type": "datetime", "nullable": True},
            "utc_embargo": {"type": "datetime", "nullable": True},
        },
    },
    "operation": {
        "type": "string",
        "allowed": [
            "create",
            "fetch",
            "update",
            "restore",
            "duplicate",
            "duplicated_from",
            "deschedule",
            "rewrite",
            "link",
            "unlink",
            "mark",
            "unmark",
            "resend",
            "export_highlight",
            "create_highlight",
        ],
        "index": "not_analyzed",
    },
    "target_regions": {
        "type": "list",
        "nullable": True,
        "schema": {
            "type": "dict",
            "schema": {
                "qcode": {"type": "string"},
                "name": {"type": "string"},
                "allow": {"type": "boolean"},
            },
        },
    },
    "target_types": {
        "type": "list",
        "nullable": True,
        "schema": {
            "type": "dict",
            "schema": {
                "qcode": {"type": "string"},
                "name": {"type": "string"},
                "allow": {"type": "boolean"},
            },
        },
    },
    "target_subscribers": {"type": "list", "nullable": True},
    "event_id": {"type": "string", "mapping": not_analyzed},
    "rewritten_by": {"type": "string", "mapping": not_analyzed, "nullable": True},
    "rewrite_of": {"type": "string", "mapping": not_analyzed, "nullable": True},
    "sequence": {"type": "integer"},
    "associated_take_sequence": {"type": "integer"},
    "embargo": {"type": "datetime", "nullable": True},
    "broadcast": {
        "type": "dict",
        "nullable": True,
        "schema": {
            "status": {"type": "string"},
            "master_id": {"type": "string", "mapping": not_analyzed},
            "rewrite_id": {"type": "string", "mapping": not_analyzed},
        },
    },
    "expiry_status": {"type": "string", "mapping": not_analyzed, "nullable": True},
    "original_id": {"type": "string", "mapping": not_analyzed},
}

# `tags` is not_analyzed so that posts can be filtered by an array of tags.
TAGS_FIELD = {"tags": {"type": "list", "default": [], "mapping": not_analyzed}}

ITEM_FIELDS = {
    "tenant_id": Resource.rel("tenants", type="objectid"),
    "text": {"type": "string"},
    "blog": Resource.rel("blogs", True),
    "particular_type": {
        "type": "string",
        "allowed": ["post", "item"],
        "default": "item",
    },
    "group_type": {
        "type": "string",
        "allowed": ["freetype", "default"],
        "default": "default",
    },
    "item_type": {"type": "string"},
    "meta": {
        "type": "dict",
        "mapping": {"type": "object", "enabled": False},
        "default": {},
    },
    "deleted": {"type": "string"},
    "syndicated_creator": {"type": "dict"},
    "commenter": {"type": "string", "minlength": 1, "maxlength": 30},
    "freetype_template": {"type": "string"},
}


def archive_schema(extra):
    """Return the fields every document of the collection has, with `extra` on top."""
    schema = deepcopy(ARCHIVE_SCHEMA_FIELDS)
    schema.update(deepcopy(metadata_schema))
    schema.update(deepcopy(TAGS_FIELD))
    schema.update(deepcopy(extra))
    return schema


def item_schema():
    return archive_schema(ITEM_FIELDS)
