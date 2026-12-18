import superdesk
from bson import ObjectId
from superdesk import get_resource_service
from superdesk.tests import TestCase

from liveblog import tenants, users
from liveblog.common import run_once
from liveblog.users.commands import CreateTenantUserCommand


class CreateTenantUserCommandTestCase(TestCase):
    @run_once
    def setup_test_case(self):
        self.app.config.update({"LIVEBLOG_DEBUG": True, "DEBUG": False})
        for lb_app in [tenants, users]:
            lb_app.init_app(self.app)

    def setUp(self):
        super().setUp()
        self.setup_test_case()
        self.db = self.app.data.mongo.pymongo().db
        self.command = CreateTenantUserCommand()

    def add_tenant(self, name):
        return get_resource_service("tenants").post(
            [{"name": name, "subscription_level": "team", "settings": {}}]
        )[0]

    def create_user(self, username, **kwargs):
        return self.command.run(
            username=username,
            password="secret123",
            email="{}@example.com".format(username),
            firstname="First",
            lastname="Last",
            admin=True,
            **kwargs
        )

    def stored(self, username):
        return self.db.users.find_one({"username": username})

    def test_replaces_the_superdesk_users_create_command(self):
        self.assertIsInstance(
            superdesk.COMMANDS["users:create"], CreateTenantUserCommand
        )

    def test_single_tenant_user_lands_in_that_tenant(self):
        tenant_id = self.add_tenant("Only")
        self.create_user("admin")
        self.assertEqual(self.stored("admin")["tenant_id"], tenant_id)

    def test_several_tenants_without_tenant_id_refuses_before_writing(self):
        self.add_tenant("First")
        self.add_tenant("Second")
        with self.assertRaises(SystemExit) as raised:
            self.create_user("admin")
        self.assertIn("pass --tenant-id", str(raised.exception))
        self.assertIn("First", str(raised.exception))
        self.assertIn("Second", str(raised.exception))
        self.assertIsNone(self.stored("admin"))

    def test_several_tenants_with_tenant_id_lands_in_that_tenant(self):
        self.add_tenant("First")
        second_id = self.add_tenant("Second")
        self.create_user("admin", tenant_id=str(second_id))
        self.assertEqual(self.stored("admin")["tenant_id"], second_id)

    def test_unknown_tenant_id_refuses_before_writing(self):
        self.add_tenant("Only")
        for tenant_id in (str(ObjectId()), "not-an-id"):
            with self.assertRaises(SystemExit):
                self.create_user("admin", tenant_id=tenant_id)
        self.assertIsNone(self.stored("admin"))

    def test_no_tenant_creates_the_user_without_one(self):
        self.create_user("admin")
        user = self.stored("admin")
        self.assertIsNotNone(user)
        self.assertIsNone(user.get("tenant_id"))

    def test_existing_username_keeps_its_tenant(self):
        first_id = self.add_tenant("First")
        second_id = self.add_tenant("Second")
        self.create_user("admin", tenant_id=str(first_id))
        self.create_user("admin", tenant_id=str(second_id))
        self.assertEqual(self.stored("admin")["tenant_id"], first_id)

        self.db.users.insert_one({"username": "legacy", "user_type": "user"})
        self.create_user("legacy")
        self.assertNotIn("tenant_id", self.stored("legacy"))

    def test_support_user_gets_no_tenant(self):
        self.add_tenant("Only")
        self.create_user("support", support=True)
        user = self.stored("support")
        self.assertTrue(user["is_support"])
        self.assertIsNone(user.get("tenant_id"))

    def test_support_user_with_tenant_id_refuses(self):
        tenant_id = self.add_tenant("Only")
        with self.assertRaises(SystemExit):
            self.create_user("support", support=True, tenant_id=str(tenant_id))
        self.assertIsNone(self.stored("support"))
