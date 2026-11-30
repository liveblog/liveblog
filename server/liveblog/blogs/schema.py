from superdesk.metadata.item import metadata_schema
from superdesk.resource import Resource, not_analyzed


blogs_schema = {
    "tenant_id": Resource.rel("tenants"),
    "title": metadata_schema["headline"],
    "description": metadata_schema["description_text"],
    "picture_url": {"type": "string", "nullable": True},
    "picture_renditions": {
        "type": "dict",
        "mapping": {"type": "object", "enabled": False},
    },
    "picture": Resource.rel("archive", embeddable=True, nullable=True, type="string"),
    "original_creator": metadata_schema["original_creator"],
    "version_creator": metadata_schema["version_creator"],
    "versioncreated": metadata_schema["versioncreated"],
    "posts_order_sequence": {"type": "float", "default": 0.00},
    "blog_status": {
        "type": "string",
        "allowed": ["open", "closed", "deleted"],
        "default": "open",
    },
    "members": {
        "type": "list",
        "schema": {"type": "dict", "schema": {"user": Resource.rel("users", True)}},
        "maxmembers": True,
    },
    "blog_preferences": {
        "type": "dict",
        "mapping": {"type": "object", "enabled": False},
    },
    "theme_settings": {"type": "dict", "mapping": {"type": "object", "enabled": False}},
    "public_url": {"type": "string"},
    "public_urls": {"type": "dict", "mapping": {"type": "object", "enabled": False}},
    "syndication_enabled": {"type": "boolean", "default": False},
    "market_enabled": {"type": "boolean", "default": False},
    "category": {
        "type": "string",
        "allowed": [
            "",
            "Breaking News",
            "Entertainment",
            "Business and Finance",
            "Sport",
            "Technology",
            "Politics",
            "Others",
        ],
        "default": "",
    },
    "start_date": {"type": "datetime", "default": None},
    "end_date": {
        "type": "datetime",
        "default": None,
        "nullable": True,
        "required": False,
    },
    "main_page_url": {"type": "string", "nullable": True},
    "blog_author": {"type": "string", "default": ""},
    "delete_not_before": {
        "type": "datetime",
        "default": None,
        "nullable": True,
        "required": False,
    },
    "last_created_post": {
        "type": "dict",
        "schema": {
            "_id": {"type": "string"},
            "_updated": {"type": "datetime"},
        },
        "default": {},
    },
    "last_updated_post": {
        "type": "dict",
        "schema": {
            "_id": {"type": "string"},
            "_updated": {"type": "datetime"},
        },
        "default": {},
    },
    "total_posts": {"type": "integer", "default": 0},
    "posts_limit": {"type": "integer", "nullable": True, "default": 500},
    "users_can_comment": {
        "type": "string",
        "allowed": ["unset", "enabled", "disabled"],
        "default": "unset",
    },
    "consumers_settings": {
        "type": "dict",
        "mapping": {"type": "object", "enabled": False},
    },
    "json_ld_timezone_offset": {"type": "integer", "default": 0},
    # Station state of a blog provisioned by Airtime, written only by the
    # partner API. No default: the unique sparse index on
    # airtime.station_id would collide on stored nulls.
    "airtime": {
        "type": "dict",
        "readonly": True,
        "schema": {
            "station_id": {"type": "string", "mapping": not_analyzed},
            "account_id": {"type": "string", "mapping": not_analyzed},
            "status": {
                "type": "string",
                "allowed": ["active", "suspended", "cancelled"],
                "mapping": not_analyzed,
            },
            "delete_after": {"type": "datetime", "nullable": True},
            # Lifecycle bookkeeping, see `liveblog/partners/airtime`.
            "pending": {"type": "boolean"},
            "blog_status_before": {"type": "string", "mapping": not_analyzed},
            "purge_started_at": {"type": "datetime"},
            "detached_station_id": {"type": "string", "mapping": not_analyzed},
        },
    },
}
