import json
from base64 import b64encode
from unittest.mock import MagicMock, patch

from bson import ObjectId

from superdesk.utc import utcnow
from superdesk.utils import get_hash

from liveblog.tests.base import TestCase

EMBED_CREATOR = "?embedded=" + json.dumps({"original_creator": 1})


class BlogRequestTestCase(TestCase):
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


class EmbeddedCreatorTestCase(BlogRequestTestCase):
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


class BlogMembersActivityTestCase(BlogRequestTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.ann_id = ObjectId()
        self.cat_id = ObjectId()
        self.app.data.insert(
            "users",
            [
                {
                    "_id": user_id,
                    "username": username,
                    "email": username + "@example.com",
                    "tenant_id": self.tenant_id,
                    "is_active": True,
                }
                for user_id, username in ((self.ann_id, "ann"), (self.cat_id, "cat"))
            ],
        )

    async def send(self, method, url, data, etag=None):
        token = b64encode(b"bob-token:").decode("ascii")
        headers = {
            "Authorization": "basic " + token,
            "Content-Type": "application/json",
        }
        if etag:
            headers["If-Match"] = etag
        with patch.object(self.app.features, "is_limit_reached", return_value=False):
            async with self.app.app_context():
                response = await getattr(self.client, method)(
                    url, data=json.dumps(data), headers=headers
                )
                body = await response.get_json()
        return response.status_code, body

    def notified(self):
        """The recipients of each stored "added as a member" activity."""
        activities = (
            self.app.data.mongo.pymongo("activity")
            .db["activity"]
            .find({"name": "liveblog:add"})
        )
        return [[r["user_id"] for r in a["recipients"]] for a in activities]

    async def create_blog(self, members):
        status, body = await self.send(
            "post",
            "/api/blogs",
            {
                "title": "With members",
                "blog_preferences": {"theme": "default", "language": "en"},
                "members": [{"user": str(member)} for member in members],
            },
        )
        self.assertEqual(status, 201, body)
        return body

    async def test_blog_created_with_a_member_notifies_the_member(self):
        await self.create_blog([self.ann_id])

        self.assertEqual(self.notified(), [[self.ann_id]])

    async def test_blog_created_without_members_notifies_nobody(self):
        await self.create_blog([])

        self.assertEqual(self.notified(), [])

    async def test_adding_a_member_notifies_the_new_member_only(self):
        blog = await self.create_blog([self.ann_id])

        status, body = await self.send(
            "patch",
            "/api/blogs/{}".format(blog["_id"]),
            {"members": [{"user": str(self.ann_id)}, {"user": str(self.cat_id)}]},
            etag=blog["_etag"],
        )
        self.assertEqual(status, 200, body)

        self.assertEqual(self.notified(), [[self.ann_id], [self.cat_id]])

    async def test_a_failed_notification_does_not_fail_the_request(self):
        with patch(
            "liveblog.blogs.blogs.add_activity", side_effect=RuntimeError("boom")
        ):
            blog = await self.create_blog([self.ann_id])

        self.assertEqual(self.notified(), [])
        stored = self.app.data.mongo.find_one_raw("blogs", _id=ObjectId(blog["_id"]))
        self.assertEqual(stored["title"], "With members")
