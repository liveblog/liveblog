import click
from superdesk import get_resource_service
from superdesk.commands import cli
from superdesk.utils import is_hashed

from liveblog.tests.base import TestCase
from liveblog.users.commands import CreateAdminCommand
from settings import SUBSCRIPTION_LEVEL, SUBSCRIPTION_LEVEL_TEAM


class CreateAdminCommandTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.db = self.app.data.mongo.pymongo().db

    async def create(self, **kwargs):
        options = {
            "username": "admin",
            "password": "secret",
            "email": "admin@example.com",
        }
        options.update(kwargs)
        return await CreateAdminCommand().run(**options)

    def test_command_is_registered_on_core_cli(self):
        self.assertIn("liveblog:create_admin", cli.commands)

    async def test_creates_an_active_administrator_that_owns_a_new_tenant(self):
        result = await self.create(first_name="Ada", last_name="Lovelace")

        user = self.db.users.find_one({"username": "admin"})
        self.assertEqual(user["_id"], result["user_id"])
        self.assertEqual(user["user_type"], "administrator")
        self.assertTrue(user["is_active"])
        self.assertFalse(user["needs_activation"])
        self.assertFalse(user.get("is_support", False))
        self.assertEqual(user["email"], "admin@example.com")
        self.assertEqual(user["display_name"], "Ada Lovelace")
        self.assertTrue(is_hashed(user["password"]))

        tenant = self.db.tenants.find_one({"_id": user["tenant_id"]})
        self.assertEqual(tenant["_id"], result["tenant_id"])
        self.assertEqual(tenant["owner_user_id"], user["_id"])
        self.assertEqual(tenant["subscription_level"], SUBSCRIPTION_LEVEL)

    async def test_admin_can_log_in(self):
        await self.create()

        response = await self.app.test_client().post(
            "/api/auth_db", json={"username": "admin", "password": "secret"}
        )
        self.assertEqual(response.status_code, 201)
        token = (await response.get_json())["token"]
        session = get_resource_service("auth").find_one(req=None, token=token)
        self.assertEqual(session["username"], "admin")

    async def test_sets_the_given_subscription_level(self):
        result = await self.create(subscription_level=SUBSCRIPTION_LEVEL_TEAM)

        tenant = self.db.tenants.find_one({"_id": result["tenant_id"]})
        self.assertEqual(tenant["subscription_level"], SUBSCRIPTION_LEVEL_TEAM)

    async def test_existing_username_is_a_noop(self):
        await self.create()

        self.assertIsNone(await self.create(email="other@example.com"))

        self.assertEqual(self.db.users.count_documents({"username": "admin"}), 1)
        self.assertEqual(self.db.tenants.count_documents({}), 1)

    async def test_existing_username_without_a_tenant_fails(self):
        self.db.users.insert_one({"username": "admin", "email": "admin@example.com"})

        with self.assertRaisesRegex(click.ClickException, "has no tenant"):
            await self.create()

        self.assertEqual(self.db.users.count_documents({"username": "admin"}), 1)
        self.assertEqual(self.db.tenants.count_documents({}), 0)
