"""
Airtime station operations behind the partner API routes.

A station is a blog carrying an `airtime` sub-document with the station
state (`station_id`, `account_id`, `status`, `delete_after`).
"""

import datetime

from liveblog.blogs.utils import build_embed_code, build_embed_url

STATUS_ACTIVE = "active"
STATUS_SUSPENDED = "suspended"
STATUS_CANCELLED = "cancelled"


def format_datetime(value):
    """ISO 8601 in UTC with a `Z` suffix; naive datetimes are taken as UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def serialize_station(blog, notices=None):
    """The contract's `Station` for a blog that carries station state."""
    station = blog["airtime"]
    return {
        "station_id": station["station_id"],
        "account_id": station["account_id"],
        "status": station["status"],
        "blog_id": str(blog["_id"]),
        "embed_url": build_embed_url(blog),
        "embed_code": build_embed_code(blog),
        "notices": list(notices or []),
        "delete_after": format_datetime(station.get("delete_after")),
        "created_at": format_datetime(blog.get("_created")),
        "updated_at": format_datetime(blog.get("_updated")),
    }


def provision_station(station_id, payload):
    """Return `(station, created)`."""
    raise NotImplementedError("Provisioning a station is not implemented yet")


def get_station(station_id):
    raise NotImplementedError("Reading a station is not implemented yet")


def cancel_station(station_id):
    raise NotImplementedError("Cancelling a station is not implemented yet")


def suspend_station(station_id):
    raise NotImplementedError("Suspending a station is not implemented yet")


def resume_station(station_id):
    raise NotImplementedError("Resuming a station is not implemented yet")


def create_login_link(station_id):
    """Return the contract's `LoginLink`."""
    raise NotImplementedError("Login links are not implemented yet")
