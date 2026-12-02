"""`?embedded={"original_creator":1}` on blogs returns the creator's user document."""

import json
from base64 import b64encode
from unittest.mock import MagicMock, patch

from bson import ObjectId

from superdesk.utc import utcnow
from superdesk.utils import get_hash

from liveblog.tests.base import TestCase

EMBED_CREATOR = "?embedded=" + json.dumps({"original_creator": 1})


class EmbeddedCreatorTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()
        blog_cache = patch.object(self.app, "blog_cache", MagicMock(), create=True)
        blog_cache.start()
        self.addCleanup(blog_cache.stop)

        self.tenant_id = ObjectId()
        self.bob_id = ObjectId()
        self.blog_id = ObjectId()
        now = utcnow()
        self.app.data.insert("tenants", [{"_id": self.tenant_id, "name": "Beta"}])
        self.app.data.insert(
            "users",
            [
                {
                    "_id": self.bob_id,
                    "username": "bob",
                    "email": "bob@example.com",
                    "password": get_hash("secret123", 4),
                    "user_type": "administrator",
                    "tenant_id": self.tenant_id,
                    "is_active": True,
                    "is_enabled": True,
                    "needs_activation": False,
                }
            ],
        )
        self.app.data.insert(
            "auth",
            [
                {
                    "user": self.bob_id,
                    "token": "bob-token",
                    "_created": now,
                    "_updated": now,
                }
            ],
        )
        self.app.data.insert(
            "blogs",
            [
                {
                    "_id": self.blog_id,
                    "title": "Beta blog",
                    "tenant_id": self.tenant_id,
                    "blog_status": "open",
                    "original_creator": str(self.bob_id),
                    "members": [],
                }
            ],
        )

    async def get(self, url):
        token = b64encode(b"bob-token:").decode("ascii")
        async with self.app.app_context():
            response = await self.client.get(
                url, headers={"Authorization": "basic " + token}
            )
            body = await response.get_json()
        self.assertEqual(response.status_code, 200, body)
        return body

    async def test_creator_is_embedded_in_the_blog_list(self):
        body = await self.get("/api/blogs" + EMBED_CREATOR)

        self.assertEqual(len(body["_items"]), 1)
        creator = body["_items"][0]["original_creator"]
        self.assertEqual(creator["_id"], str(self.bob_id))
        self.assertEqual(creator["username"], "bob")
        self.assertNotIn("password", creator)

    async def test_creator_is_embedded_in_a_single_blog(self):
        body = await self.get("/api/blogs/{}".format(self.blog_id) + EMBED_CREATOR)

        self.assertEqual(body["original_creator"]["username"], "bob")

    async def test_creator_stays_an_id_without_the_embed(self):
        body = await self.get("/api/blogs")
        self.assertEqual(body["_items"][0]["original_creator"], str(self.bob_id))

        body = await self.get("/api/blogs/{}".format(self.blog_id))
        self.assertEqual(body["original_creator"], str(self.bob_id))
