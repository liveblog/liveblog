import asyncio
import os
from copy import deepcopy
from unittest.mock import MagicMock

from superdesk import tests, get_resource_service
from superdesk.tests import setup_auth_user
from liveblog.instance_settings.features_service import FeaturesService
from liveblog.tests import setup_auth_consumer, test_consumer
from .test_settings import DATE_FORMAT


async def setup_auth_user_with_tenant(context):
    """
    Set up authenticated user with tenant assignment for tests.

    Creates a default tenant and assigns the test_user to it, then
    calls the standard setup_auth_user to create authentication.
    """
    # Use a fresh copy so tenant assignment in one scenario doesn't leak
    # back into the shared superdesk.tests.test_user fixture.
    await setup_auth_user(context, tests.test_user.copy())

    async with context.app.app_context():
        tenants_service = get_resource_service("tenants")

        existing_tenant = tenants_service.find_one(req=None, name="Test Tenant")

        if not existing_tenant:
            tenant_id = tenants_service.post(
                [
                    {
                        "name": "Test Tenant",
                        "subscription_level": "network",
                    }
                ]
            )[0]
        else:
            tenant_id = existing_tenant["_id"]

        if hasattr(context, "user") and context.user:
            users_service = get_resource_service("users")
            user_id = context.user.get("_id")

            if user_id:
                user_doc = users_service.find_one(req=None, _id=user_id)
                if user_doc:
                    users_service.patch(user_id, {"tenant_id": tenant_id})
                    context.user["tenant_id"] = tenant_id


def _features_service_mock(app):
    db_service = MagicMock()
    db_service.get_existing_config = MagicMock()
    return FeaturesService(app, db_service)


async def setup_before_feature(context, config, app_factory):
    """
    Core's `before_feature_async` without `auto_add_apps`, which adds newsroom
    apps Liveblog does not install.
    """
    config = deepcopy(config)
    # Superdesk's test config has no way to set a custom DATE_FORMAT.
    config["DATE_FORMAT"] = DATE_FORMAT
    os.environ["BEHAVE_TESTING"] = "1"
    await tests.setup(context, config, app_factory=app_factory, auto_add_apps=False)
    context._config_backup = deepcopy(context.app.config)


async def setup_before_scenario(context, scenario):
    app = context.app
    app.config.update(deepcopy(context._config_backup))
    app.config["SUPERDESK_TESTING"] = "notesting" not in scenario.tags

    async with app.app_context():
        await tests.clean_dbs(app, init_indexes=False)
        # clean_dbs drops the databases, and with them the unique indexes some
        # scenarios rely on.
        app.init_indexes()

    # The app lives for the whole feature: drop what earlier scenarios left in
    # its caches and in the features service (cached settings, mocked methods).
    app.cache.clear()
    if hasattr(app, "features"):
        app.features = FeaturesService(app, app.features.db_service)
    else:
        app.features = _features_service_mock(app)

    context.headers = [("Content-Type", "application/json"), ("Origin", "localhost")]

    if "dbauth" in scenario.tags and app.config.get("LDAP_SERVER"):
        scenario.mark_skipped()

    if "amazons3" in scenario.tags and not app.config.get("AMAZON_CONTAINER_NAME"):
        scenario.mark_skipped()

    if scenario.status == "skipped":
        return

    if "auth" in scenario.tags:
        await setup_auth_user_with_tenant(context)

    if "consumer_auth" in scenario.tags:
        await setup_auth_consumer(context, test_consumer)

    if "notification" in scenario.tags:
        tests.setup_notification(context)


def run_until_complete(coro):
    """Run a coroutine on the event loop that behave's async steps use too."""
    return asyncio.get_event_loop().run_until_complete(coro)
