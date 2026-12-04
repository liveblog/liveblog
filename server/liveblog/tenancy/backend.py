"""Tenant filtering of reads in the storage backend, where a service's sync reads
and its `*_async` reads (which Eve's async data layer calls) both end."""
from bson.objectid import ObjectId
from superdesk.eve_backend import EveBackend

from liveblog.tenancy import get_tenant_id
from liveblog.tenancy.service import is_system_context


def tenant_lookup(lookup):
    """A copy of `lookup` restricted to the current tenant, unless in a system context."""
    lookup = dict(lookup or {})
    if is_system_context():
        return lookup

    tenant_id = get_tenant_id(required=True)
    # Stored as ObjectId; the execution context may carry a string.
    if isinstance(tenant_id, str):
        tenant_id = ObjectId(tenant_id)
    lookup["tenant_id"] = tenant_id
    return lookup


class TenantEveBackend(EveBackend):
    def find_one(self, endpoint_name, req, **lookup):
        return super().find_one(endpoint_name, req, **tenant_lookup(lookup))

    async def find_one_async(self, endpoint_name, req, **lookup):
        return await super().find_one_async(endpoint_name, req, **tenant_lookup(lookup))

    def get(self, endpoint_name, req, lookup, **kwargs):
        return super().get(endpoint_name, req, tenant_lookup(lookup), **kwargs)

    async def get_async(self, endpoint_name, req, lookup, **kwargs):
        return await super().get_async(
            endpoint_name, req, tenant_lookup(lookup), **kwargs
        )

    def get_from_mongo(self, endpoint_name, req, lookup, perform_count=False):
        return super().get_from_mongo(
            endpoint_name, req, tenant_lookup(lookup), perform_count
        )

    async def get_from_mongo_async(
        self, endpoint_name, req, lookup, perform_count=False
    ):
        return await super().get_from_mongo_async(
            endpoint_name, req, tenant_lookup(lookup), perform_count
        )
