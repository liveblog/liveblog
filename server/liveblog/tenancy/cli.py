"""Tenant selection for management commands, which run without a logged in user."""
from bson import ObjectId
from bson.errors import InvalidId
from superdesk import get_resource_service

NO_TENANT_HINT = (
    "The instance has no tenant yet. Create one with `tenants:create`, or run "
    "`liveblog:migrate_tenancy` to create one and assign the untenanted data to it"
)


def resolve_command_tenant(tenant_id=None):
    """Return the tenant a command should write to.

    The tenant given by `tenant_id`, else the only tenant of the instance, else
    None when the instance has no tenant. Raises SystemExit for an unknown
    `tenant_id` and when several tenants exist and none was picked, so the
    command stops before writing anything.
    """
    tenants_service = get_resource_service("tenants")

    if tenant_id:
        try:
            tenant = tenants_service.find_one(req=None, _id=ObjectId(tenant_id))
        except InvalidId:
            tenant = None
        if not tenant:
            raise SystemExit("Tenant {} does not exist".format(tenant_id))
        return tenant

    tenants = list(tenants_service.get(req=None, lookup={}))
    if len(tenants) > 1:
        raise SystemExit(
            "The instance has {} tenants, pass --tenant-id to pick one: {}".format(
                len(tenants),
                ", ".join("{} ({})".format(t["name"], t["_id"]) for t in tenants),
            )
        )
    return tenants[0] if tenants else None
