import json
from unittest.mock import MagicMock, patch

from bson import ObjectId

from superdesk.utc import utcnow

from liveblog.marketplace import marketer
from liveblog.marketplace.marketer import marketers_blueprint
from liveblog.tests.base import TestCase

TOKEN = "token-admin"
BAD_TOKEN = "not-a-token"


def marketplace_response(url, **kwargs):
    if url.endswith("/languages"):
        content = ["en", "de", "xx"]
    elif url.endswith("/marketers/m1"):
        content = {"_id": "m1", "name": "Market One", "url": "https://m1.example.test/"}
    elif url.endswith("/marketers"):
        content = {"_items": [{"picture_url": "/api/pictures/m1.png"}]}
    else:
        content = {"_items": [{"title": "Marketed blog"}]}
    return MagicMock(status_code=200, content=json.dumps(content).encode())


class MarketplaceRoutesTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        if marketers_blueprint.name not in self.app.blueprints:
            self.app.register_blueprint(marketers_blueprint)
        self.client = self.app.test_client()

        tenant_id, user_id = ObjectId(), ObjectId()
        self.app.data.insert("tenants", [{"_id": tenant_id, "name": "Alpha"}])
        self.app.data.insert(
            "users",
            [
                {
                    "_id": user_id,
                    "username": "admin",
                    "email": "admin@example.com",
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
            [{"user": user_id, "token": TOKEN, "_created": now, "_updated": now}],
        )

    async def get(self, url, token=None):
        headers = {"Authorization": token} if token else {}
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            return await self.client.get(url, headers=headers)

    async def test_routes_check_the_token(self):
        routes = [
            ("/api/marketplace/blogs", {"_items": [{"title": "Marketed blog"}]}),
            (
                "/api/marketplace/marketers",
                {
                    "_items": [
                        {
                            "picture_url": marketer.MARKETPLACE_APP_URL.rstrip("/")
                            + "/pictures/m1.png"
                        }
                    ]
                },
            ),
            (
                "/api/marketplace/marketers/m1/blogs",
                {"_items": [{"title": "Marketed blog", "marketer_name": "Market One"}]},
            ),
            (
                "/api/marketplace/languages",
                [{"code": "en", "name": "english"}, {"code": "de", "name": "deutsch"}],
            ),
        ]
        with patch.object(
            marketer.requests,
            "request",
            side_effect=lambda method, url, **kw: marketplace_response(url),
        ) as request:
            for url, _ in routes:
                for token in (None, BAD_TOKEN):
                    response = await self.get(url, token)
                    self.assertEqual(response.status_code, 401, (url, token))
            request.assert_not_called()

            for url, expected in routes:
                response = await self.get(url, TOKEN)
                self.assertEqual(response.status_code, 200, url)
                self.assertEqual(json.loads(await response.get_data()), expected, url)

    async def test_routes_need_the_token_on_every_request(self):
        with patch.object(
            marketer.requests,
            "request",
            side_effect=lambda method, url, **kw: marketplace_response(url),
        ):
            response = await self.get("/api/marketplace/languages", TOKEN)
            self.assertEqual(response.status_code, 200)

            response = await self.get("/api/marketplace/languages")
            self.assertEqual(response.status_code, 401)

    async def test_upstream_error_is_passed_on(self):
        with patch.object(
            marketer.requests,
            "request",
            return_value=MagicMock(status_code=503, content=b"down"),
        ):
            response = await self.get("/api/marketplace/blogs", TOKEN)

        self.assertEqual(response.status_code, 503)
