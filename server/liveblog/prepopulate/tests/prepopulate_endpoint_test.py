from unittest.mock import MagicMock, patch

from liveblog.tests.base import TestCase

PERSONAS = ("admin", "editor", "contributor", "support")


class PrepopulateEndpointTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()
        # Liveblog's app factory sets `blog_cache`, core's (used by the tests) does not.
        self.enterContext(
            patch.object(self.app, "blog_cache", MagicMock(), create=True)
        )

    async def post(self, url, body):
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            return await self.client.post(url, json=body)

    async def prepopulate(self):
        response = await self.post("/api/prepopulate", {"profile": "test"})
        self.assertEqual(response.status_code, 201, await response.get_data())

    async def test_seeded_users_can_log_in(self):
        await self.prepopulate()

        for username in PERSONAS:
            response = await self.post(
                "/api/auth_db", {"username": username, "password": username}
            )
            self.assertEqual(response.status_code, 201, username)

    async def test_previous_data_is_removed(self):
        blogs = self.app.data.mongo.pymongo().db["blogs"]
        blogs.insert_one({"title": "left over from the previous test"})

        await self.prepopulate()

        self.assertEqual(
            blogs.count_documents({"title": "left over from the previous test"}), 0
        )
