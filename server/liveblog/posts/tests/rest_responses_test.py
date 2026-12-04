from base64 import b64encode
from unittest.mock import MagicMock, patch

from bson import ObjectId

from superdesk.utc import utcnow
from superdesk.utils import get_hash

from liveblog.tests.base import TestCase

POST_ID = "urn:test:listed-post"
ITEM_ID = "urn:test:listed-item"


class RestResponsesTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()
        # Liveblog's app factory sets `blog_cache`, core's (used by the tests)
        # does not. A miss makes the public posts listing query the backend.
        blog_cache = patch.object(
            self.app,
            "blog_cache",
            MagicMock(get=MagicMock(return_value=None)),
            create=True,
        )
        blog_cache.start()
        self.addCleanup(blog_cache.stop)

        self.tenant_id = ObjectId()
        self.app.data.insert("tenants", [{"_id": self.tenant_id, "name": "Alpha"}])

        self.alice_id = ObjectId()
        self.app.data.insert(
            "users",
            [
                {
                    "_id": self.alice_id,
                    "username": "alice",
                    "email": "alice@example.com",
                    "password": get_hash("secret123", 4),
                    "user_type": "administrator",
                    "tenant_id": self.tenant_id,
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
                    "user": self.alice_id,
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
                    "tenant_id": self.tenant_id,
                    "blog_status": "open",
                    "original_creator": str(self.alice_id),
                    "members": [],
                }
            ],
        )
        self.app.data.insert(
            "archive",
            [
                {
                    "_id": POST_ID,
                    "guid": POST_ID,
                    "headline": "Listed",
                    "tenant_id": self.tenant_id,
                    "blog": self.blog_id,
                    "post_status": "open",
                    "particular_type": "post",
                    "type": "composite",
                    "order": 1.0,
                    "published_date": now,
                    "groups": [
                        {"id": "root", "refs": [{"idRef": "main"}]},
                        {"id": "main", "refs": [{"residRef": ITEM_ID}]},
                    ],
                },
                {
                    "_id": ITEM_ID,
                    "guid": ITEM_ID,
                    "text": "Listed item",
                    "tenant_id": self.tenant_id,
                    "blog": self.blog_id,
                    "particular_type": "item",
                    "item_type": "embed",
                    "meta": {"provider_name": "YouTube"},
                    "type": "text",
                },
            ],
        )
        self.app.data.insert(
            "consumers",
            [
                {
                    "name": "Consumer",
                    "api_key": "consumer-key",
                    "tenant_id": self.tenant_id,
                    "webhook_url": "http://consumer.invalid/webhook",
                }
            ],
        )
        self.analytics_id = ObjectId()
        self.app.data.insert(
            "analytics",
            [
                {
                    "_id": self.analytics_id,
                    "blog_id": self.blog_id,
                    "context_url": "http://reader.invalid/page",
                    "hits": 1,
                    "tenant_id": self.tenant_id,
                }
            ],
        )
        self.request_id = ObjectId()
        self.app.data.insert(
            "request_membership",
            [
                {
                    "_id": self.request_id,
                    "blog": self.blog_id,
                    "original_creator": self.alice_id,
                    "tenant_id": self.tenant_id,
                }
            ],
        )

    async def self_links(self, url, authenticated=True, headers=None):
        headers = dict(headers or {})
        if authenticated and not headers:
            token = b64encode(b"alice-token:").decode()
            headers["Authorization"] = "basic " + token
        async with self.app.app_context():
            response = await self.client.get(url, headers=headers)
            body = await response.get_json()
        self.assertEqual(response.status_code, 200, body)
        self.assertTrue(body["_items"], body)
        return {item["_id"]: item["_links"]["self"]["href"] for item in body["_items"]}

    async def test_blog_posts_link_to_the_posts_resource(self):
        links = await self.self_links("/api/blogs/{}/posts".format(self.blog_id))

        self.assertEqual(links, {POST_ID: "/posts/" + POST_ID})

    async def test_public_blog_posts_link_to_the_posts_resource(self):
        links = await self.self_links(
            "/api/client_blogs/{}/posts".format(self.blog_id), authenticated=False
        )

        self.assertEqual(links, {POST_ID: "/posts/" + POST_ID})

    async def test_blog_items_link_to_the_request_path(self):
        links = await self.self_links("/api/blogs/{}/items".format(self.blog_id))

        self.assertEqual(
            links, {ITEM_ID: "blogs/{}/items/{}".format(self.blog_id, ITEM_ID)}
        )

    async def test_membership_requests_link_to_the_request_path(self):
        links = await self.self_links(
            "/api/blogs/{}/request_membership".format(self.blog_id)
        )

        self.assertEqual(
            links,
            {
                str(self.request_id): "blogs/{}/request_membership/{}".format(
                    self.blog_id, self.request_id
                )
            },
        )

    async def test_blog_analytics_link_to_the_request_path(self):
        links = await self.self_links(
            "/api/blogs/{}/bloganalytics".format(self.blog_id)
        )

        self.assertEqual(
            links,
            {
                str(self.analytics_id): "blogs/{}/bloganalytics/{}".format(
                    self.blog_id, self.analytics_id
                )
            },
        )

    async def test_syndicated_blog_posts_link_to_the_request_path(self):
        links = await self.self_links(
            "/api/syndication/blogs/{}/posts".format(self.blog_id),
            headers={"Authorization": "consumer-key"},
        )

        self.assertEqual(
            links,
            {POST_ID: "syndication/blogs/{}/posts/{}".format(self.blog_id, POST_ID)},
        )

    async def get_json(self, url):
        async with self.app.app_context():
            response = await self.client.get(url)
            body = await response.get_json()
        self.assertEqual(response.status_code, 200, body)
        return body

    async def test_public_blog_posts_carry_the_post_type(self):
        body = await self.get_json("/api/client_blogs/{}/posts".format(self.blog_id))

        self.assertEqual(
            [post["post_items_type"] for post in body["_items"]], ["embed-youtube"]
        )
