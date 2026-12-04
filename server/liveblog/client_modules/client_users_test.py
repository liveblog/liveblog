from bson import ObjectId

from liveblog.tests.base import TestCase


class ClientUsersTestCase(TestCase):
    async def test_public_user_has_its_public_fields_only(self):
        user_id = ObjectId()
        self.app.data.insert(
            "users",
            [
                {
                    "_id": user_id,
                    "username": "foo",
                    "password": "hashed",
                    "email": "foo@example.com",
                    "first_name": "Foo",
                    "last_name": "Bar",
                    "display_name": "Foo Bar",
                    "picture_url": "http://example.com/foo.jpg",
                    "avatar_renditions": {"thumbnail": {"href": "foo.jpg"}},
                    "sign_off": "fb",
                    "user_type": "administrator",
                    "role": ObjectId(),
                    "is_active": True,
                    "is_enabled": True,
                    "needs_activation": False,
                    "user_preferences": {"a": 1},
                    "session_preferences": {"b": 2},
                    "tenant_id": ObjectId(),
                }
            ],
        )

        async with self.app.app_context():
            response = await self.app.test_client().get(
                "/api/client_users/{}".format(user_id)
            )
            body = await response.get_json()

        self.assertEqual(response.status_code, 200, body)
        self.assertEqual(body["display_name"], "Foo Bar")
        self.assertEqual(body["picture_url"], "http://example.com/foo.jpg")
        self.assertEqual(body["avatar_renditions"], {"thumbnail": {"href": "foo.jpg"}})
        for field in (
            "username",
            "password",
            "email",
            "first_name",
            "last_name",
            "sign_off",
            "user_type",
            "role",
            "is_active",
            "is_enabled",
            "needs_activation",
            "user_preferences",
            "session_preferences",
            "tenant_id",
            "_created",
            "_updated",
            "_etag",
        ):
            self.assertNotIn(field, body)
