from unittest.mock import patch

import superdesk
from apps.auth.db import DbAuthService
from superdesk import get_resource_service
from superdesk.tests import TestCase

from liveblog import tenants, users
from liveblog.common import run_once
from liveblog.tenants.commands import CreateTenantCommand
from settings import SUBSCRIPTION_LEVEL


class CreateTenantCommandTestCase(TestCase):
    @run_once
    def setup_test_case(self):
        self.app.config.update({"LIVEBLOG_DEBUG": True, "DEBUG": False})
        for lb_app in [tenants, users]:
            lb_app.init_app(self.app)

    def setUp(self):
        super().setUp()
        self.setup_test_case()
        self.command = CreateTenantCommand()
        self.args = {
            "username": "admin",
            "password": "admin",
            "email": "admin@example.com",
            "firstname": "Admin",
            "lastname": "Admin",
            "name": "Fireq",
        }

    def run_command(self, **overrides):
        return self.command.run(**dict(self.args, **overrides))

    def counts(self):
        db = self.app.data.mongo.pymongo().db
        return (db.tenants.count_documents({}), db.users.count_documents({}))

    def test_creates_tenant_with_administrator_owner(self):
        result = self.run_command(subscription_level="team")

        tenant = get_resource_service("tenants").find_one(
            req=None, _id=result["tenant_id"]
        )
        user = get_resource_service("users").find_one(req=None, _id=result["user_id"])
        self.assertEqual(tenant["name"], "Fireq")
        self.assertEqual(tenant["subscription_level"], "team")
        self.assertEqual(tenant["owner_user_id"], user["_id"])
        self.assertIsNone(tenant.get("terms_acceptance"))
        self.assertEqual(user["tenant_id"], tenant["_id"])
        self.assertEqual(user["user_type"], "administrator")
        self.assertTrue(user["is_active"])
        self.assertFalse(user["needs_activation"])

    def test_subscription_level_defaults_to_the_setting(self):
        result = self.run_command()

        tenant = get_resource_service("tenants").find_one(
            req=None, _id=result["tenant_id"]
        )
        self.assertEqual(tenant["subscription_level"], SUBSCRIPTION_LEVEL)

    def test_created_administrator_can_log_in(self):
        result = self.run_command()

        # The credential check behind POST /api/auth_db, called directly because
        # other test modules re-register auth_db on the shared test app.
        user = DbAuthService("auth", backend=superdesk.get_backend()).authenticate(
            {"username": "admin", "password": "admin"}
        )

        self.assertEqual(user["_id"], result["user_id"])

    def test_second_run_changes_nothing(self):
        self.run_command()
        before = self.counts()

        self.assertIsNone(self.run_command())
        self.assertEqual(self.counts(), before)

    def test_existing_username_changes_nothing(self):
        self.run_command()
        before = self.counts()

        self.assertIsNone(
            self.run_command(email="other@example.com", name="Other tenant")
        )
        self.assertEqual(self.counts(), before)

    def test_existing_username_without_tenant_fails(self):
        db = self.app.data.mongo.pymongo().db
        db.users.insert_one({"username": "admin", "email": "admin@example.com"})
        before = self.counts()

        with self.assertRaises(SystemExit) as context:
            self.run_command()
        self.assertIn("without a tenant", str(context.exception.code))
        self.assertEqual(self.counts(), before)

    def test_existing_tenant_name_with_another_user_fails(self):
        self.run_command()
        before = self.counts()

        with self.assertRaises(SystemExit) as context:
            self.run_command(username="other", email="other@example.com")

        self.assertIn("Tenant Fireq already exists", str(context.exception.code))
        self.assertEqual(self.counts(), before)

    def test_invalid_subscription_level_fails(self):
        with self.assertRaises(SystemExit) as context:
            self.run_command(subscription_level="platinum")

        self.assertIn("platinum", str(context.exception.code))
        self.assertEqual(self.counts(), (0, 0))

    def test_blank_tenant_name_fails(self):
        with self.assertRaises(SystemExit):
            self.run_command(name="  ")

        self.assertEqual(self.counts(), (0, 0))

    def test_email_taken_by_another_user_fails(self):
        self.run_command()

        with self.assertRaises(SystemExit) as context:
            self.run_command(username="other", name="Other tenant")

        self.assertIn("Email already exists", str(context.exception.code))
        self.assertEqual(self.counts(), (1, 1))

    def test_no_stripe_customer_even_when_stripe_is_configured(self):
        with patch.dict(self.app.config, {"STRIPE_SECRET_KEY": "sk_test_fake"}), patch(
            "stripe.Customer.create"
        ) as create_customer:
            result = self.run_command()

        create_customer.assert_not_called()
        tenant = get_resource_service("tenants").find_one(
            req=None, _id=result["tenant_id"]
        )
        self.assertIsNone(tenant.get("stripe_customer_id"))
