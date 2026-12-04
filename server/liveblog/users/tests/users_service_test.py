from base64 import b64encode

from bson import ObjectId

from superdesk import get_resource_service
from superdesk.utc import utcnow
from superdesk.utils import is_hashed

from liveblog.tests.base import TestCase

ADMIN_TOKEN = "admin-token"
MEMBER_TOKEN = "member-token"


class UsersServiceTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()

        self.tenant_id = ObjectId()
        self.admin_id = ObjectId()
        self.member_id = ObjectId()
        self.app.data.insert("tenants", [{"_id": self.tenant_id, "name": "Alpha"}])
        self.app.data.insert(
            "users",
            [
                self.user_doc(self.admin_id, "admin", "administrator"),
                self.user_doc(self.member_id, "member", "user"),
            ],
        )
        self.app.data.insert(
            "auth",
            [
                self.session_doc(self.admin_id, "admin", ADMIN_TOKEN),
                self.session_doc(self.member_id, "member", MEMBER_TOKEN),
            ],
        )

    def session_doc(self, user_id, username, token):
        # Sessions created by login keep the username they logged in with.
        now = utcnow()
        return {
            "user": user_id,
            "username": username,
            "token": token,
            "_created": now,
            "_updated": now,
        }

    def user_doc(self, _id, username, user_type):
        return {
            "_id": _id,
            "username": username,
            "email": "{}@example.com".format(username),
            "user_type": user_type,
            "tenant_id": self.tenant_id,
            "is_active": True,
            "is_enabled": True,
            "needs_activation": False,
        }

    def headers(self, token, etag=None):
        encoded = b64encode("{}:".format(token).encode()).decode()
        headers = {"Authorization": "basic {}".format(encoded)}
        if etag:
            headers["If-Match"] = etag
        return headers

    def stored(self, **lookup):
        return get_resource_service("users").find_one(req=None, **lookup)

    async def test_create_hashes_the_password_and_stamps_the_tenant(self):
        with self.assertNoLogs("superdesk.users.services", level="ERROR"):
            response = await self.client.post(
                "/api/liveblog_users",
                headers=self.headers(ADMIN_TOKEN),
                json={
                    "username": "carol",
                    "email": "carol@example.com",
                    "password": "secret123",
                    "first_name": "Carol",
                    "last_name": "Example",
                },
            )
        self.assertEqual(response.status_code, 201)

        carol = get_resource_service("auth_users").find_one(req=None, username="carol")
        self.assertTrue(is_hashed(carol["password"]))
        self.assertEqual(self.stored(username="carol")["tenant_id"], self.tenant_id)

    async def test_write_needs_the_users_privilege(self):
        payload = {"username": "dave", "email": "dave@example.com"}
        response = await self.client.post(
            "/api/liveblog_users", headers=self.headers(MEMBER_TOKEN), json=payload
        )
        self.assertEqual(response.status_code, 403)
        self.assertIsNone(self.stored(username="dave"))

        response = await self.client.post(
            "/api/liveblog_users", headers=self.headers(ADMIN_TOKEN), json=payload
        )
        self.assertEqual(response.status_code, 201)

    async def test_delete_disables_the_user_and_ends_their_sessions(self):
        await get_resource_service("reset_user_password").store_reset_password_token(
            {"email": "member@example.com"}, "member@example.com", 1, self.member_id
        )
        member = self.stored(_id=self.member_id)
        self.app.data.insert(
            "auth", [{"user": self.member_id, "token": "session-without-username"}]
        )

        response = await self.client.delete(
            "/api/liveblog_users/{}".format(self.member_id),
            headers=self.headers(ADMIN_TOKEN, member["_etag"]),
        )
        self.assertEqual(response.status_code, 204)
        self.assertIsNone(
            self.app.data.find_one("auth", req=None, token="session-without-username")
        )
        self.assertIsNotNone(
            self.app.data.find_one("auth", req=None, token=ADMIN_TOKEN)
        )

        member = self.stored(_id=self.member_id)
        self.assertFalse(member["is_enabled"])
        self.assertFalse(member["is_active"])
        self.assertIsNone(self.app.data.find_one("auth", req=None, token=MEMBER_TOKEN))
        self.assertEqual(
            list(
                get_resource_service("reset_user_password").get_from_mongo(
                    req=None, lookup={"email": "member@example.com"}
                )
            ),
            [],
        )
        activity = self.app.data.find_one(
            "activity", req=None, message="disabled user {{user}}"
        )
        self.assertIsNotNone(activity)

    async def test_users_cannot_delete_themselves(self):
        admin = self.stored(_id=self.admin_id)
        response = await self.client.delete(
            "/api/liveblog_users/{}".format(self.admin_id),
            headers=self.headers(ADMIN_TOKEN, admin["_etag"]),
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.stored(_id=self.admin_id)["is_enabled"])
