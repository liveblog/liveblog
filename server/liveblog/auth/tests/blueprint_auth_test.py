from base64 import b64encode
from unittest.mock import MagicMock, patch

from bson import ObjectId

from superdesk.utc import utcnow

from liveblog.syndication.producer import ProducerService, producers_blueprint
from liveblog.tests.base import TestCase
from liveblog.video_upload.video_upload import video_upload_blueprint

ADMIN_TOKEN = "admin-token"
MEMBER_TOKEN = "member-token"


class BlueprintTokenAuthTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        for blueprint in (producers_blueprint, video_upload_blueprint):
            if blueprint.name not in self.app.blueprints:
                self.app.register_blueprint(blueprint)
        self.client = self.app.test_client()

        tenant_id = ObjectId()
        admin_id = ObjectId()
        member_id = ObjectId()
        self.app.data.insert("tenants", [{"_id": tenant_id, "name": "Alpha"}])
        self.app.data.insert(
            "users",
            [
                self.user_doc(admin_id, "admin", "administrator", tenant_id),
                self.user_doc(member_id, "member", "user", tenant_id),
            ],
        )
        now = utcnow()
        self.app.data.insert(
            "auth",
            [
                {
                    "user": admin_id,
                    "token": ADMIN_TOKEN,
                    "_created": now,
                    "_updated": now,
                },
                {
                    "user": member_id,
                    "token": MEMBER_TOKEN,
                    "_created": now,
                    "_updated": now,
                },
            ],
        )

    def user_doc(self, _id, username, user_type, tenant_id):
        return {
            "_id": _id,
            "username": username,
            "email": "{}@example.com".format(username),
            "user_type": user_type,
            "tenant_id": tenant_id,
            "is_active": True,
            "is_enabled": True,
            "needs_activation": False,
        }

    def headers(self, token=None):
        if token is None:
            return {}
        encoded = b64encode("{}:".format(token).encode()).decode()
        return {"Authorization": "basic {}".format(encoded)}

    async def assert_rejected_without_valid_token(self, method, url):
        for token in (None, "not-a-token"):
            response = await self.client.open(
                url, method=method, headers=self.headers(token)
            )
            self.assertEqual(response.status_code, 401, token)

    async def test_syndication_blueprints_check_the_token(self):
        url = "/api/producers/{}/blogs".format(ObjectId())
        await self.assert_rejected_without_valid_token("GET", url)

        blogs = MagicMock(status_code=200, content=b"[]")
        with patch.object(ProducerService, "get_blogs", return_value=blogs):
            response = await self.client.get(url, headers=self.headers(ADMIN_TOKEN))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(await response.get_data(), b"[]")

    async def test_video_upload_credential_checks_the_token(self):
        url = "/api/video_upload/credential"
        await self.assert_rejected_without_valid_token("POST", url)

        response = await self.client.post(url, headers=self.headers(ADMIN_TOKEN))
        self.assertEqual(response.status_code, 400)
        self.assertIn("youtube credentials", (await response.get_json())["_error"])

    async def test_theme_blueprint_checks_the_token(self):
        url = "/api/theme-download/no-such-theme"
        await self.assert_rejected_without_valid_token("GET", url)

        # A valid token reaches the privilege check, which this user fails.
        response = await self.client.get(url, headers=self.headers(MEMBER_TOKEN))
        self.assertEqual(response.status_code, 403)
