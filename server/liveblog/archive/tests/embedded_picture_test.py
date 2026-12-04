import json
from base64 import b64encode
from unittest.mock import MagicMock, patch

from bson import ObjectId

from superdesk.utc import utcnow
from superdesk.utils import get_hash

from liveblog.tests.base import TestCase

EMBED_PICTURE = "?embedded=" + json.dumps({"picture": 1})


class EmbeddedPictureTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()
        blog_cache = patch.object(self.app, "blog_cache", MagicMock(), create=True)
        blog_cache.start()
        self.addCleanup(blog_cache.stop)

        self.tenant_a_id = ObjectId()
        self.tenant_b_id = ObjectId()
        self.app.data.insert(
            "tenants",
            [
                {"_id": self.tenant_a_id, "name": "Alpha"},
                {"_id": self.tenant_b_id, "name": "Beta"},
            ],
        )
        self.bob_id = ObjectId()
        self.app.data.insert(
            "users",
            [
                {
                    "_id": self.bob_id,
                    "username": "bob",
                    "email": "bob@example.com",
                    "password": get_hash("secret123", 4),
                    "user_type": "administrator",
                    "tenant_id": self.tenant_b_id,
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
                    "user": self.bob_id,
                    "token": "bob-token",
                    "_created": now,
                    "_updated": now,
                }
            ],
        )

        self.app.data.insert(
            "archive",
            [
                self.archive_doc("urn:test:beta-picture", "picture", self.tenant_b_id),
                self.archive_doc("urn:test:alpha-picture", "picture", self.tenant_a_id),
                self.archive_doc("urn:test:beta-post", "composite", self.tenant_b_id),
            ],
        )

    def archive_doc(self, _id, item_type, tenant_id):
        doc = {"_id": _id, "guid": _id, "type": item_type, "tenant_id": tenant_id}
        if item_type == "composite":
            doc["particular_type"] = "post"
        return doc

    def insert_blog(self, picture):
        blog_id = ObjectId()
        self.app.data.insert(
            "blogs",
            [
                {
                    "_id": blog_id,
                    "title": "Beta blog",
                    "tenant_id": self.tenant_b_id,
                    "blog_status": "open",
                    "picture": picture,
                    "original_creator": str(self.bob_id),
                    "members": [],
                }
            ],
        )
        return blog_id

    async def embedded_picture(self, url, token=None):
        headers = {}
        if token:
            headers["Authorization"] = (
                "basic " + b64encode("{}:".format(token).encode()).decode()
            )
        async with self.app.app_context():
            response = await self.client.get(url + EMBED_PICTURE, headers=headers)
            body = await response.get_json()
        self.assertEqual(response.status_code, 200, body)
        return body.get("picture")

    async def test_picture_of_the_blog_tenant_is_embedded(self):
        blog_id = self.insert_blog("urn:test:beta-picture")

        for url, token in (
            ("/api/blogs/{}".format(blog_id), "bob-token"),
            ("/api/client_blogs/{}".format(blog_id), None),
        ):
            picture = await self.embedded_picture(url, token)
            self.assertIsInstance(picture, dict, url)
            self.assertEqual(picture["_id"], "urn:test:beta-picture", url)

    async def test_only_media_is_embedded(self):
        blog_id = self.insert_blog("urn:test:beta-post")
        for url, token in (
            ("/api/blogs/{}".format(blog_id), "bob-token"),
            ("/api/client_blogs/{}".format(blog_id), None),
        ):
            picture = await self.embedded_picture(url, token)
            self.assertNotIsInstance(picture, dict, url)

    async def test_media_of_another_tenant_is_not_embedded_for_a_logged_in_user(self):
        blog_id = self.insert_blog("urn:test:alpha-picture")
        picture = await self.embedded_picture(
            "/api/blogs/{}".format(blog_id), "bob-token"
        )
        self.assertNotIsInstance(picture, dict)
