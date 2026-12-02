import json

from bson import ObjectId

from liveblog.advertisements.advertisements import advertisements_blueprint
from liveblog.tests.base import TestCase


class AdvertisementsEndpointTestCase(TestCase):
    @classmethod
    async def asyncSetUpClass(cls):
        await super().asyncSetUpClass()
        if advertisements_blueprint.name not in cls.app.blueprints:
            cls.app.register_blueprint(advertisements_blueprint)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()
        self.alpha = self.create_tenant("Alpha")
        self.bravo = self.create_tenant("Bravo")

    def create_tenant(self, name):
        tenant_id = ObjectId()
        self.app.data.insert("tenants", [{"_id": tenant_id, "name": name}])
        blog_id = ObjectId()
        self.app.data.insert(
            "blogs",
            [{"_id": blog_id, "tenant_id": tenant_id, "title": "Blog " + name}],
        )
        ad_id = self.app.data.insert(
            "advertisements",
            [{"name": "Ad " + name, "tenant_id": tenant_id, "text": "AD-" + name}],
        )[0]
        collection_id = self.app.data.insert(
            "collections",
            [
                {
                    "name": "Collection " + name,
                    "tenant_id": tenant_id,
                    "advertisements": [{"advertisement_id": ad_id}],
                }
            ],
        )[0]
        output_id = self.app.data.insert(
            "outputs",
            [
                {
                    "name": "Output " + name,
                    "blog": blog_id,
                    "tenant_id": tenant_id,
                    "collection": collection_id,
                }
            ],
        )[0]
        return {"blog": blog_id, "output": output_id, "text": "AD-" + name}

    async def get(self, blog_id, output_id):
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            response = await self.client.get(
                "/api/advertisements/{}/{}/".format(blog_id, output_id)
            )
            response.body = json.loads(await response.get_data())
        return response

    async def test_returns_the_ads_of_the_output_collection(self):
        response = await self.get(self.alpha["blog"], self.alpha["output"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual([ad["text"] for ad in response.body], ["AD-Alpha"])

    async def test_unknown_blog_gets_404(self):
        response = await self.get(ObjectId(), self.alpha["output"])
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.body["_error"], "blog not found")

    async def test_unknown_output_gets_404(self):
        response = await self.get(self.alpha["blog"], ObjectId())
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.body["_error"], "output not found")

    async def test_output_is_looked_up_in_the_blog_tenant(self):
        response = await self.get(self.bravo["blog"], self.bravo["output"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual([ad["text"] for ad in response.body], ["AD-Bravo"])

        response = await self.get(self.alpha["blog"], self.bravo["output"])
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"AD-Bravo", json.dumps(response.body).encode())
