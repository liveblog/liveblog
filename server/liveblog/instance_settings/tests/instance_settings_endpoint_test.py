import json
from base64 import b64encode

from bson import ObjectId
from superdesk.utc import utcnow

from liveblog.instance_settings.instance_settings import instance_settings_blueprint
from liveblog.tests.base import TestCase


class InstanceSettingsEndpointTestCase(TestCase):
    @classmethod
    async def asyncSetUpClass(cls):
        await super().asyncSetUpClass()
        if instance_settings_blueprint.name not in cls.app.blueprints:
            cls.app.register_blueprint(instance_settings_blueprint)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()
        # The features service caches the settings on the app between requests.
        self.app.features._settings = None
        self.app.data.mongo.insert(
            "instance_settings",
            [
                {
                    "settings": {
                        "solo": {
                            "features": {"custom_themes": False},
                            "limits": {"blogs": 1},
                        },
                        "team": {
                            "features": {"custom_themes": True},
                            "limits": {"blogs": 5},
                        },
                    }
                }
            ],
        )
        self.solo_token = self.create_admin("solo")
        self.team_token = self.create_admin("team")

    def create_admin(self, subscription_level):
        tenant_id = ObjectId()
        self.app.data.insert(
            "tenants",
            [
                {
                    "_id": tenant_id,
                    "name": subscription_level,
                    "subscription_level": subscription_level,
                }
            ],
        )
        user_id = self.app.data.insert(
            "users",
            [
                {
                    "username": "admin-" + subscription_level,
                    "email": "admin-{}@example.com".format(subscription_level),
                    "tenant_id": tenant_id,
                    "user_type": "administrator",
                }
            ],
        )[0]
        token = "settings-token-" + subscription_level
        self.app.data.insert(
            "auth", [{"user": user_id, "token": token, "_updated": utcnow()}]
        )
        return token

    async def get(self, authorization=None):
        headers = {"Authorization": authorization} if authorization else {}
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            response = await self.client.get(
                "/api/instance_settings/current", headers=headers
            )
            response.body = json.loads(await response.get_data())
        return response

    def basic(self, token):
        return "basic " + b64encode((token + ":").encode("ascii")).decode("ascii")

    async def test_without_token_answers_not_authenticated(self):
        response = await self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.body, {"authenticated": False})

    async def test_invalid_token_answers_not_authenticated(self):
        response = await self.get(self.basic("no-such-token"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.body, {"authenticated": False})

    async def test_settings_follow_the_tenant_of_the_token(self):
        response = await self.get(self.basic(self.solo_token))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.body,
            {
                "features": {"custom_themes": False},
                "limits": {"blogs": 1},
                "authenticated": True,
                "isNetworkSubscription": False,
            },
        )

        response = await self.get(self.basic(self.team_token))
        self.assertEqual(response.body["features"], {"custom_themes": True})
        self.assertEqual(response.body["limits"], {"blogs": 5})

        response = await self.get("Bearer " + self.solo_token)
        self.assertEqual(response.body["limits"], {"blogs": 1})
