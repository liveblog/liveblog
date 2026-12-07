import superdesk
from apps.auth.db.commands import CreateUserCommand
from superdesk import get_resource_service

from liveblog.tenancy.cli import NO_TENANT_HINT, resolve_command_tenant


class CreateTenantUserCommand(CreateUserCommand):
    """Create a user with given username, password and email in a tenant.

    Same as superdesk's `users:create`, plus `--tenant-id`. Without it the user
    joins the only tenant of the instance; with several tenants the command
    refuses until one is picked. Support users are never assigned a tenant, and
    an existing username is left untouched, tenant included.

    Example:
    ::

        $ python manage.py users:create -u admin -p secret -e admin@example.com \\
            -fn Ada -ln Admin --admin --tenant-id 5f0c...
    """

    option_list = CreateUserCommand.option_list + (
        superdesk.Option(
            "--tenant-id",
            dest="tenant_id",
            help="Tenant to create the user in, required when the instance has several",
        ),
    )

    def run(self, username, *args, support=False, tenant_id=None, **kwargs):
        users_service = get_resource_service("users")
        if users_service.find_one(req=None, username=username):
            print("User {} already exists, left unchanged".format(username))
            return super().run(username, *args, support=support, **kwargs)

        if support:
            if tenant_id:
                raise SystemExit("Support users are not assigned to a tenant")
            return super().run(username, *args, support=support, **kwargs)

        tenant = resolve_command_tenant(tenant_id)
        user = super().run(username, *args, support=support, **kwargs)

        if tenant is None:
            print(
                "User {} was created without a tenant. {}".format(
                    username, NO_TENANT_HINT
                )
            )
            return user

        users_service.system_update(user["_id"], {"tenant_id": tenant["_id"]}, user)
        print(
            "User {} created in tenant {} ({})".format(
                username, tenant["name"], tenant["_id"]
            )
        )
        return user
