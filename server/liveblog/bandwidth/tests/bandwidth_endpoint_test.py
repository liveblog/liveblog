import json
from base64 import b64encode
from unittest.mock import patch

from bson import ObjectId
from superdesk.utc import utcnow

from liveblog.bandwidth.bandwidth import bandwidth_blueprint
from liveblog.tests.base import TestCase


class BandwidthEndpointTestCase(TestCase):
    @classmethod
    async def asyncSetUpClass(cls):
        await super().asyncSetUpClass()
        if bandwidth_blueprint.name not in cls.app.blueprints:
            cls.app.register_blueprint(bandwidth_blueprint)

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
                        "solo": {"features": {}, "limits": {"bandwidth_limit": 2}},
                        "network": {"features": {}, "limits": {}},
                    }
                }
            ],
        )
        self.app.data.insert("bandwidth", [{"bandwidthUsage": 1024**3}])
        self.solo_token = self.create_admin("solo")
        self.network_token = self.create_admin("network")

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
        token = "bandwidth-token-" + subscription_level
        self.app.data.insert(
            "auth", [{"user": user_id, "token": token, "_updated": utcnow()}]
        )
        return token

    async def get(self, authorization=None):
        headers = {"Authorization": authorization} if authorization else {}
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            response = await self.client.get("/api/bandwidth/current", headers=headers)
            response.body = json.loads(await response.get_data())
        return response

    def basic(self, token):
        return "basic " + b64encode((token + ":").encode("ascii")).decode("ascii")

    async def test_usage_for_a_plan_with_a_bandwidth_limit(self):
        response = await self.get(self.basic(self.solo_token))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.body,
            {
                "bandwidthUsageBytes": 1024**3,
                "bandwidthUsageGB": 1.0,
                "percentageUsed": 50.0,
                "bandwidthLimit": True,
            },
        )

    async def test_limit_follows_the_tenant_of_the_token(self):
        response = await self.get(self.basic(self.network_token))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.body["bandwidthLimit"])

        response = await self.get(self.basic(self.solo_token))
        self.assertTrue(response.body["bandwidthLimit"])

        response = await self.get("Bearer " + self.network_token)
        self.assertFalse(response.body["bandwidthLimit"])

    async def test_without_token_the_instance_level_applies(self):
        with patch(
            "liveblog.instance_settings.features_service.SUBSCRIPTION_LEVEL", "network"
        ):
            response = await self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.body,
            {"bandwidthLimit": False, "message": "Bandwidth Limit not enabled."},
        )
