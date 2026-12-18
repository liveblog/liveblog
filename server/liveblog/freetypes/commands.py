import ntpath
import superdesk
from superdesk import get_resource_service

from liveblog.tenancy.cli import NO_TENANT_HINT, resolve_command_tenant
from liveblog.tenancy.context import reset_current_tenant_id, set_current_tenant_id


class RegisterFreetypeCommand(superdesk.Command):
    """Register a freetype template file in a tenant, replacing its freetype of the same name.

    Without `--tenant-id` the freetype goes to the only tenant of the instance;
    with several tenants the command refuses until one is picked.
    """

    option_list = (
        superdesk.Option("--filepath", "-f", dest="filepath", required=True),
        superdesk.Option(
            "--tenant-id",
            dest="tenant_id",
            help="Tenant to register the freetype in, required when the instance has several",
        ),
    )

    def run(self, filepath, tenant_id=None):
        tenant = resolve_command_tenant(tenant_id)

        with open(filepath, "r") as freetype_handler:
            freetype_template = freetype_handler.read()
        freetype_name = ntpath.splitext(ntpath.basename(filepath))[0]
        freetype_service = get_resource_service("freetypes")

        if tenant is None:
            freetype_service.register_freetype_files(freetype_template, freetype_name)
            print(
                "Freetype {} was registered without a tenant. {}".format(
                    freetype_name, NO_TENANT_HINT
                )
            )
            return

        # A tenant in the execution context makes the tenant aware service look up,
        # stamp and keep `tenant_id` as it does for a request of that tenant.
        token = set_current_tenant_id(tenant["_id"])
        try:
            freetype_service.register_freetype_files(freetype_template, freetype_name)
        finally:
            reset_current_tenant_id(token)
        print(
            "Freetype {} registered in tenant {} ({})".format(
                freetype_name, tenant["name"], tenant["_id"]
            )
        )
