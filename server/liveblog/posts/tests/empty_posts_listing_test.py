from base64 import b64encode

from bson import ObjectId

from superdesk.utc import utcnow
from superdesk.utils import get_hash

from liveblog.tests.base import TestCase


class EmptyPostsListingTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()

        tenant_id = ObjectId()
        self.app.data.insert("tenants", [{"_id": tenant_id, "name": "Alpha"}])
        alice_id = ObjectId()
        self.app.data.insert(
            "users",
            [
                {
                    "_id": alice_id,
                    "username": "alice",
                    "email": "alice@example.com",
                    "password": get_hash("secret123", 4),
                    "user_type": "administrator",
                    "tenant_id": tenant_id,
                    "is_active": True,
                    "is_enabled": True,
                    "needs_activation": False,
                }
            ],
        )
        now = utcnow()
        self.app.data.insert(
            "auth",
            [
                {
                    "user": alice_id,
                    "token": "alice-token",
                    "_created": now,
                    "_updated": now,
                }
            ],
        )
        self.blog_id = ObjectId()
        self.app.data.insert(
            "blogs",
            [
                {
                    "_id": self.blog_id,
                    "title": "Alpha blog",
                    "tenant_id": tenant_id,
                    "blog_status": "open",
                    "original_creator": str(alice_id),
                    "members": [],
                }
            ],
        )

    async def test_posts_of_a_new_blog_list_empty_in_the_default_order(self):
        token = b64encode(b"alice-token:").decode()
        async with self.app.app_context():
            response = await self.client.get(
                "/api/blogs/{}/posts".format(self.blog_id),
                headers={"Authorization": "basic " + token},
            )
            body = await response.get_json()

        self.assertEqual(response.status_code, 200, body)
        self.assertEqual(body["_items"], [])
