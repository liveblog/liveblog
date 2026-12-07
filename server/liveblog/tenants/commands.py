import superdesk
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError

from liveblog.tenancy.registration import RegistrationService
from liveblog.tenants.schema import tenants_schema
from settings import SUBSCRIPTION_LEVEL, SUBSCRIPTION_LEVELS

TENANT_NAME_MAX_LENGTH = tenants_schema["name"]["maxlength"]


class CreateTenantCommand(superdesk.Command):
    """Create a tenant and its administrator, the way self-registration does.

    Use it instead of `users:create` to bootstrap an instance: a user without a
    tenant can log in, but every tenant scoped request is refused. No Stripe
    customer and no Terms of Use acceptance are recorded.

    Exits 0 without changes when the user already exists with a tenant, so it
    can be re-run. Fails when the user exists without a tenant, or when the
    tenant name is taken and the user does not exist.

    Example:
    ::

        $ python manage.py tenants:create -u admin -p admin -e admin@example.com \\
            -fn Admin -ln Admin --name "Acme News"
    """

    option_list = [
        superdesk.Option("--username", "-u", dest="username", required=True),
        superdesk.Option("--password", "-p", dest="password", required=True),
        superdesk.Option("--email", "-e", dest="email", required=True),
        superdesk.Option("--firstname", "-fn", dest="firstname", required=True),
        superdesk.Option("--lastname", "-ln", dest="lastname", required=True),
        superdesk.Option(
            "--name", dest="name", required=True, help="Name of the tenant"
        ),
        superdesk.Option(
            "--subscription-level",
            dest="subscription_level",
            choices=SUBSCRIPTION_LEVELS,
            default=SUBSCRIPTION_LEVEL,
            help="Subscription level of the tenant (default: the "
            "SUBSCRIPTION_LEVEL setting, {})".format(SUBSCRIPTION_LEVEL),
        ),
    ]

    def run(
        self,
        username,
        password,
        email,
        firstname,
        lastname,
        name,
        subscription_level=SUBSCRIPTION_LEVEL,
    ):
        if subscription_level not in SUBSCRIPTION_LEVELS:
            raise SystemExit(
                "Unknown subscription level {}, expected one of: {}".format(
                    subscription_level, ", ".join(SUBSCRIPTION_LEVELS)
                )
            )
        name = name.strip()
        if not name or len(name) > TENANT_NAME_MAX_LENGTH:
            raise SystemExit(
                "Tenant name must be 1 to {} characters long".format(
                    TENANT_NAME_MAX_LENGTH
                )
            )

        existing_user = get_resource_service("users").find_one(
            req=None, username=username
        )
        if existing_user and not existing_user.get("tenant_id"):
            raise SystemExit(
                "User {} already exists without a tenant; assign it with "
                "liveblog:migrate_tenancy".format(username)
            )
        if existing_user:
            print(
                "User {} already exists ({}, tenant {}), nothing changed".format(
                    username,
                    existing_user["_id"],
                    existing_user["tenant_id"],
                )
            )
            return None

        existing_tenant = get_resource_service("tenants").find_one(req=None, name=name)
        if existing_tenant:
            raise SystemExit(
                "Tenant {} already exists ({}) and user {} does not; "
                "use another --name".format(name, existing_tenant["_id"], username)
            )

        user_data = {
            "username": username,
            "password": password,
            "email": email,
            "first_name": firstname,
            "last_name": lastname,
            "is_active": True,
            "needs_activation": False,
        }
        try:
            result = RegistrationService().register_new_user(
                user_data,
                tenant_name=name,
                subscription_level=subscription_level,
                create_stripe_customer=False,
            )
        except SuperdeskApiError as e:
            raise SystemExit("Could not create the tenant: {}".format(e.message))

        print(
            "Created tenant {} ({}, {}) with administrator {} ({})".format(
                result["tenant_name"],
                result["tenant_id"],
                subscription_level,
                username,
                result["user_id"],
            )
        )
        return result
