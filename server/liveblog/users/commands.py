import click
from superdesk import get_resource_service
from superdesk.commands import cli
from superdesk.core import get_current_app

from liveblog.tenancy.registration import RegistrationService
from settings import SUBSCRIPTION_LEVEL, SUBSCRIPTION_LEVELS


@cli.command("liveblog:create_admin")
@click.option("--username", "-u", required=True)
@click.option("--password", "-p", required=True)
@click.option("--email", "-e", required=True)
@click.option("--first-name", "-fn", "first_name")
@click.option("--last-name", "-ln", "last_name")
@click.option(
    "--subscription-level",
    "subscription_level",
    type=click.Choice(SUBSCRIPTION_LEVELS),
    default=SUBSCRIPTION_LEVEL,
    help="Subscription level of the new tenant (default: the SUBSCRIPTION_LEVEL "
    "setting, {})".format(SUBSCRIPTION_LEVEL),
)
async def create_admin_command(**kwargs):
    """Create an active administrator that owns a new tenant, as `/api/register` does.

    Core's `users:create` writes a user with no tenant, which cannot see anything
    tenant scoped. A noop if the username exists with a tenant, an error without one.
    """
    return await CreateAdminCommand().run(**kwargs)


class CreateAdminCommand:
    async def run(
        self,
        username,
        password,
        email,
        first_name=None,
        last_name=None,
        subscription_level=SUBSCRIPTION_LEVEL,
    ):
        existing = get_resource_service("users").find_one(req=None, username=username)
        if existing:
            tenant_id = existing.get("tenant_id")
            if not tenant_id or not get_resource_service("tenants").find_one(
                req=None, _id=tenant_id
            ):
                raise click.ClickException(
                    "User {} exists but has no tenant. Remove the user and run "
                    "this command again.".format(username)
                )
            print("User {} already exists, nothing to do".format(username))
            return None

        user = {
            "username": username,
            "password": password,
            "email": email,
            "is_active": True,
            "needs_activation": False,
        }
        if first_name:
            user["first_name"] = first_name
        if last_name:
            user["last_name"] = last_name

        app = get_current_app().as_any()
        async with app.test_request_context("/users", method="POST"):
            result = await RegistrationService().register_new_user_async(user)
            get_resource_service("tenants").patch(
                result["tenant_id"], {"subscription_level": subscription_level}
            )

        print(
            "Created administrator {} in tenant {} ({})".format(
                username, result["tenant_name"], result["tenant_id"]
            )
        )
        return result
