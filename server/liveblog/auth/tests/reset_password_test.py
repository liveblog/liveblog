from unittest.mock import patch

from bson import ObjectId

from superdesk import get_resource_service
from superdesk.utils import get_hash

from liveblog.tests.base import TestCase


class ResetPasswordTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()

        self.user_id = ObjectId()
        self.app.data.insert(
            "users",
            [
                {
                    "_id": self.user_id,
                    "username": "resetter",
                    "email": "resetter@example.com",
                    "password": get_hash("oldpass123", 4),
                    "user_type": "administrator",
                    "tenant_id": ObjectId(),
                    "is_active": True,
                    "is_enabled": True,
                    "needs_activation": False,
                }
            ],
        )

    async def login(self, password):
        response = await self.client.post(
            "/api/auth_db", json={"username": "resetter", "password": password}
        )
        return response.status_code

    def stored_tokens(self):
        return list(
            get_resource_service("reset_user_password").get_from_mongo(
                req=None, lookup={"email": "resetter@example.com"}
            )
        )

    async def reset_with_token(self, password):
        token = self.stored_tokens()[0]["token"]
        return await self.client.post(
            "/api/reset_user_password", json={"token": token, "password": password}
        )

    async def test_reset_changes_the_password(self):
        response = await self.client.post(
            "/api/reset_user_password", json={"email": "resetter@example.com"}
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(self.stored_tokens()), 1)

        response = await self.reset_with_token("newpass123")
        self.assertEqual(response.status_code, 201)

        self.assertEqual(self.stored_tokens(), [])
        self.assertEqual(await self.login("newpass123"), 201)
        self.assertEqual(await self.login("oldpass123"), 401)

    async def test_activation_through_reset_triggers_the_activation_hook(self):
        get_resource_service("users").system_update(
            self.user_id,
            {"needs_activation": True},
            get_resource_service("users").find_one(req=None, _id=self.user_id),
        )
        await get_resource_service("reset_user_password").store_reset_password_token(
            {"email": "resetter@example.com"}, "resetter@example.com", 7, self.user_id
        )

        with patch("liveblog.auth.reset_password.trigger_hooks") as trigger_hooks:
            response = await self.reset_with_token("newpass123")

        self.assertEqual(response.status_code, 201)
        trigger_hooks.assert_called_once()
        self.assertEqual(
            trigger_hooks.call_args[0][0]["data"]["email"], "resetter@example.com"
        )
        user = get_resource_service("users").find_one(req=None, _id=self.user_id)
        self.assertFalse(user["needs_activation"])
        self.assertEqual(await self.login("newpass123"), 201)

    async def test_reset_of_an_active_account_does_not_trigger_the_activation_hook(
        self,
    ):
        await get_resource_service("reset_user_password").store_reset_password_token(
            {"email": "resetter@example.com"}, "resetter@example.com", 1, self.user_id
        )

        with patch("liveblog.auth.reset_password.trigger_hooks") as trigger_hooks:
            response = await self.reset_with_token("newpass123")

        self.assertEqual(response.status_code, 201)
        trigger_hooks.assert_not_called()
