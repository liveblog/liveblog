from base64 import b64encode
from unittest.mock import MagicMock, patch

from bson import ObjectId

from superdesk.utc import utcnow
from superdesk.utils import get_hash

from liveblog.tests.base import TestCase

MISSING_POST_ID = "urn:test:no-such-post"


class PostsPatchTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()
        # Liveblog's app factory sets `blog_cache`, core's (used by the tests) does not.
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

        self.alice_id = ObjectId()
        self.bob_id = ObjectId()
        password = get_hash("secret123", 4)
        self.app.data.insert(
            "users",
            [
                self.user_doc(self.alice_id, "alice", self.tenant_a_id, password),
                self.user_doc(self.bob_id, "bob", self.tenant_b_id, password),
            ],
        )
        now = utcnow()
        self.app.data.insert(
            "auth",
            [
                {"user": user_id, "token": token, "_created": now, "_updated": now}
                for user_id, token in (
                    (self.alice_id, "alice-token"),
                    (self.bob_id, "bob-token"),
                )
            ],
        )

        self.blog_id = ObjectId()
        self.app.data.insert(
            "blogs",
            [
                {
                    "_id": self.blog_id,
                    "title": "Alpha blog",
                    "tenant_id": self.tenant_a_id,
                    "blog_status": "open",
                    "original_creator": str(self.alice_id),
                    "members": [],
                }
            ],
        )

    def user_doc(self, _id, username, tenant_id, password):
        return {
            "_id": _id,
            "username": username,
            "email": "{}@example.com".format(username),
            "password": password,
            "user_type": "administrator",
            "tenant_id": tenant_id,
            "is_active": True,
            "is_enabled": True,
            "needs_activation": False,
        }

    def post_doc(self, post_id, etag):
        return {
            "_id": post_id,
            "guid": post_id,
            "headline": "Original",
            "tenant_id": self.tenant_a_id,
            "blog": self.blog_id,
            "post_status": "open",
            "particular_type": "post",
            "type": "composite",
            "groups": [
                {"id": "root", "refs": [{"idRef": "main"}]},
                {"id": "main", "refs": []},
            ],
            "_etag": etag,
        }

    def stored_post(self, post_id):
        return self.app.data.mongo.find_one_raw("archive", _id=post_id)

    async def patch_post(self, post_id, token, if_match):
        headers = {
            "Authorization": "basic "
            + b64encode("{}:".format(token).encode()).decode(),
        }
        if if_match is not None:
            headers["If-Match"] = if_match
        async with self.app.app_context():
            response = await self.client.patch(
                "/api/posts/{}".format(post_id),
                headers=headers,
                json={"headline": "Changed"},
            )
            return response.status_code, await response.get_json()

    async def test_if_match_of_the_elastic_copy_updates_an_out_of_sync_post(self):
        post_id = "urn:test:out-of-sync-post"
        self.app.data.insert("archive", [self.post_doc(post_id, "elastic-etag")])
        self.app.data.mongo.update(
            "archive", post_id, {"_etag": "mongo-etag"}, self.stored_post(post_id)
        )

        status, body = await self.patch_post(post_id, "alice-token", "elastic-etag")

        self.assertEqual(status, 200, body)
        self.assertEqual(self.stored_post(post_id)["headline"], "Changed")

    async def test_another_tenants_post_answers_as_an_unknown_id(self):
        in_both_stores = "urn:test:alpha-post"
        self.app.data.insert("archive", [self.post_doc(in_both_stores, "etag-1")])
        mongo_only = "urn:test:alpha-post-mongo-only"
        self.app.data.mongo.insert("archive", [self.post_doc(mongo_only, "etag-2")])

        for post_id in (in_both_stores, mongo_only):
            before = self.stored_post(post_id)
            for if_match in (before["_etag"], "stale-etag", None):
                expected = await self.patch_post(MISSING_POST_ID, "bob-token", if_match)
                answer = await self.patch_post(post_id, "bob-token", if_match)

                self.assertEqual(expected[0], 404, expected)
                self.assertEqual(answer, expected, (post_id, if_match))
            self.assertEqual(self.stored_post(post_id), before)
