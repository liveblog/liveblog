import superdesk
from superdesk.users import UsersResource
from .services import LiveBlogSystemUsersService
from . import commands  # noqa: F401 (registers the CLI command)


def include_tenant_id(datasource):
    """Core's users schema has no `tenant_id`, so Eve's read projection drops it.
    Call after registration: an inclusion entry present before makes Eve skip the
    schema fields."""
    datasource["projection"]["tenant_id"] = 1


def include_tenant_id(datasource):
    """Core's users schema has no `tenant_id`, so Eve's read projection drops it.
    Call after registration: an inclusion entry present before makes Eve skip the
    schema fields."""
    datasource["projection"]["tenant_id"] = 1


class LiveBlogSystemUsersResource(UsersResource):
    """
    System-level users resource, not exposed over REST. All REST access to
    users goes through the tenant-scoped liveblog_users endpoint; this
    resource exists only for internal get_resource_service("users") access.
    """

    internal_resource = True

    def __init__(self, endpoint_name, app, service, endpoint_schema=None):
        super().__init__(endpoint_name, app, service, endpoint_schema)
        include_tenant_id(self.datasource)


def init_app(app):
    endpoint_name = "users"
    service = LiveBlogSystemUsersService(endpoint_name, backend=superdesk.get_backend())
    LiveBlogSystemUsersResource(endpoint_name, app=app, service=service)

    superdesk.privilege(
        name="users", label="User Management", description="User can manage users."
    )
