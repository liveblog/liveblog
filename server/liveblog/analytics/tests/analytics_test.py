import json

from bson import ObjectId
from flask_caching import Cache

from liveblog.analytics.analytics import analytics_blueprint
from liveblog.tests.base import TestCase


class AnalyticsHitTestCase(TestCase):
    @classmethod
    async def asyncSetUpClass(cls):
        await super().asyncSetUpClass()
        if analytics_blueprint.name not in cls.app.blueprints:
            cls.app.register_blueprint(analytics_blueprint)
        cls.app.cache = Cache(cls.app, config={"CACHE_TYPE": "SimpleCache"})

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.app.cache.clear()
        self.client = self.app.test_client()
        self.tenant_a, self.blog_a = self.create_blog("Alpha")
        self.tenant_b, self.blog_b = self.create_blog("Bravo")

    def create_blog(self, name):
        tenant_id = ObjectId()
        self.app.data.insert("tenants", [{"_id": tenant_id, "name": name}])
        blog_id = ObjectId()
        self.app.data.insert(
            "blogs",
            [{"_id": blog_id, "tenant_id": tenant_id, "title": "Blog " + name}],
        )
        return tenant_id, blog_id

    async def hit(self, blog_id, context_url, ip, amp=False):
        headers = {"X-Forwarded-For": ip}
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            if amp:
                response = await self.client.post(
                    "/api/analytics/hit",
                    query_string={
                        "amp": "1",
                        "blog_id": str(blog_id),
                        "context_url": context_url,
                    },
                    headers=headers,
                )
            else:
                response = await self.client.post(
                    "/api/analytics/hit",
                    json={"blog_id": str(blog_id), "context_url": context_url},
                    headers=headers,
                )
            response.body = json.loads(await response.get_data())
        return response

    def stored_hits(self):
        collection = self.app.data.mongo.pymongo("analytics").db["analytics"]
        return {
            (doc["blog_id"], doc["context_url"]): doc
            for doc in collection.find({}, {"_id": 0})
        }

    async def test_hit_is_recorded_once_per_ip(self):
        response = await self.hit(self.blog_a, "https://a.example/page", "10.0.0.1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.body, {"_status": "OK"})

        response = await self.hit(self.blog_a, "https://a.example/page", "10.0.0.1")
        self.assertEqual(response.status_code, 406)
        self.assertEqual(response.body["_error"], "hit already registered")

        response = await self.hit(self.blog_a, "https://a.example/page", "10.0.0.2")
        self.assertEqual(response.status_code, 200)

        hits = self.stored_hits()
        self.assertEqual(hits[(self.blog_a, "https://a.example/page")]["hits"], 2)

    async def test_amp_hit_reads_the_query_string(self):
        response = await self.hit(
            self.blog_a, "https://amp.example/page", "10.0.0.3", amp=True
        )
        self.assertEqual(response.status_code, 200)
        hits = self.stored_hits()
        self.assertEqual(hits[(self.blog_a, "https://amp.example/page")]["hits"], 1)

    async def test_hit_for_unknown_blog_is_rejected(self):
        unknown = ObjectId()
        response = await self.hit(unknown, "https://a.example/page", "10.0.0.4")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.body["_status"], "ERR")
        self.assertEqual(self.stored_hits(), {})

    async def test_hit_is_stored_under_the_blog_tenant(self):
        await self.hit(self.blog_a, "https://a.example/page", "10.0.0.5")
        await self.hit(self.blog_b, "https://b.example/page", "10.0.0.6")

        hits = self.stored_hits()
        self.assertEqual(len(hits), 2)
        self.assertEqual(
            hits[(self.blog_a, "https://a.example/page")]["tenant_id"], self.tenant_a
        )
        self.assertEqual(
            hits[(self.blog_b, "https://b.example/page")]["tenant_id"], self.tenant_b
        )
