import json

from superdesk.notification import push_notification
from werkzeug.datastructures import MultiDict
from liveblog.tenancy.service import TenantAwareService
from liveblog.users.services import LiveBlogBaseUsersService


def _strip_dash_from_regex_options(query):
    """superdesk-client-core searches users with `$options: "-i"`, which MongoDB 8
    rejects ("invalid flag in regex options")."""
    if isinstance(query, dict):
        for key, value in query.items():
            if key == "$options" and isinstance(value, str):
                query[key] = value.replace("-", "")
            else:
                _strip_dash_from_regex_options(value)
    elif isinstance(query, list):
        for value in query:
            _strip_dash_from_regex_options(value)


class LiveBlogUsersService(TenantAwareService, LiveBlogBaseUsersService):
    """
    Tenant-aware users service for LiveBlog.

    This service is used for all tenant-level user operations (blog management,
    posts, UI user listings). It automatically filters all queries by tenant_id.

    System-level operations (authentication, registration, preferences) use the
    system 'users' service which has no tenant filtering.

    Architecture:
    - /api/users → system service (internal_resource, used by superdesk-core)
    - /api/liveblog_users → this service (public API, tenant-filtered)
    """

    async def get_async(self, req, lookup):
        if req is not None:
            if req.where:
                try:
                    where = json.loads(req.where)
                except ValueError:
                    pass
                else:
                    _strip_dash_from_regex_options(where)
                    req.where = json.dumps(where)
            # Core lists only active, enabled users unless asked; the Users page
            # and the member pickers filter on `is_active` / `is_enabled` themselves.
            args = MultiDict(req.args or {})
            args["show_inactive"] = "1"
            args["show_disabled"] = "1"
            req.args = args
        return await super().get_async(req, lookup)

    def on_create(self, docs):
        for doc in docs:
            # Support users are provisioned via CLI only, never through REST
            doc.pop("is_support", None)
        super().on_create(docs)

    def on_update(self, updates, original):
        # Strip fields a tenant client must never change: is_support is
        # CLI-provisioned and tenant_id is immutable after creation. The REST
        # PATCH is already schema-blocked from setting tenant_id, so this pop
        # also guards internal service.patch callers.
        updates.pop("is_support", None)
        updates.pop("tenant_id", None)
        super().on_update(updates, original)

    def on_created(self, docs):
        super().on_created(docs)
        push_notification("users:created")
