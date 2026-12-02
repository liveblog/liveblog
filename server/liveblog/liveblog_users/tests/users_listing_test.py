import json
from base64 import b64encode
from urllib.parse import urlencode

from bson import ObjectId

from superdesk.utc import utcnow
from superdesk.utils import get_hash

from liveblog.tests.base import TestCase


class LiveBlogUsersListingTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()

        self.tenant_a_id = ObjectId()
        self.tenant_b_id = ObjectId()
        self.app.data.insert(
            "tenants",
            [
                {"_id": self.tenant_a_id, "name": "Alpha"},
                {"_id": self.tenant_b_id, "name": "Beta"},
            ],
        )

        password = get_hash("secret123", 4)
        self.alice_id = ObjectId()
        self.app.data.insert(
            "users",
            [
                self.user_doc(self.alice_id, "alice", self.tenant_a_id, password),
                self.user_doc(
                    ObjectId(), "dora", self.tenant_a_id, password, is_enabled=False
                ),
                self.user_doc(
                    ObjectId(), "ivan", self.tenant_a_id, password, is_active=False
                ),
                self.user_doc(
                    ObjectId(), "bob", self.tenant_b_id, password, is_enabled=False
                ),
                self.user_doc(
                    ObjectId(), "beth", self.tenant_b_id, password, is_active=False
                ),
            ],
        )
        now = utcnow()
        self.app.data.insert(
            "auth",
            [
                {
                    "user": self.alice_id,
                    "token": "alice-token",
                    "_created": now,
                    "_updated": now,
                }
            ],
        )

    def user_doc(
        self, _id, username, tenant_id, password, is_active=True, is_enabled=True
    ):
        return {
            "_id": _id,
            "username": username,
            "email": "{}@example.com".format(username),
            "password": password,
            "user_type": "administrator",
            "tenant_id": tenant_id,
            "is_active": is_active,
            "is_enabled": is_enabled,
            "needs_activation": False,
        }

    async def usernames(self, where=None, **args):
        url = "/api/liveblog_users"
        if where is not None:
            args["where"] = json.dumps(where)
        if args:
            url += "?" + urlencode(args)
        token = b64encode(b"alice-token:").decode()
        async with self.app.app_context():
            response = await self.client.get(
                url, headers={"Authorization": "basic " + token}
            )
            body = await response.get_json()
        self.assertEqual(response.status_code, 200, body)
        return sorted(user["username"] for user in body["_items"])

    async def test_lists_disabled_and_inactive_users_of_own_tenant_only(self):
        self.assertEqual(await self.usernames(), ["alice", "dora", "ivan"])

    async def test_disabled_and_inactive_filters_stay_in_own_tenant(self):
        self.assertEqual(await self.usernames({"is_enabled": False}), ["dora"])
        self.assertEqual(
            await self.usernames({"is_enabled": True, "is_active": False}), ["ivan"]
        )

    async def test_regex_search_with_dash_i_options_is_case_insensitive(self):
        where = {
            "$or": [
                {"username": {"$regex": "DOR", "$options": "-i"}},
                {"email": {"$regex": "DOR", "$options": "-i"}},
            ]
        }

        self.assertEqual(await self.usernames(where), ["dora"])

    async def test_is_author_argument_filters_authors(self):
        self.app.data.update(
            "users", self.alice_id, {"is_author": True}, {"_id": self.alice_id}
        )

        self.assertEqual(await self.usernames(is_author="1"), ["alice"])
