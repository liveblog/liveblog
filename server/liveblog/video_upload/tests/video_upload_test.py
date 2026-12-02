import json
from base64 import b64encode
from io import BytesIO
from unittest.mock import MagicMock, patch

from bson import ObjectId
from superdesk import get_resource_service
from superdesk.utc import utcnow
from werkzeug.datastructures import FileStorage

from liveblog.core.constants import YOUTUBE_CREDENTIALS, YOUTUBE_SECRETS
from liveblog.tests.base import TestCase
from liveblog.video_upload.video_upload import video_upload_blueprint

WEB_SECRETS = {
    "web": {
        "client_id": "client-id",
        "client_secret": "client-secret",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
}


class VideoUploadEndpointsTestCase(TestCase):
    @classmethod
    async def asyncSetUpClass(cls):
        await super().asyncSetUpClass()
        if video_upload_blueprint.name not in cls.app.blueprints:
            cls.app.register_blueprint(video_upload_blueprint)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()
        tenant_id = ObjectId()
        self.app.data.insert("tenants", [{"_id": tenant_id, "name": "Alpha"}])
        user_id = self.app.data.insert(
            "users",
            [
                {
                    "username": "admin",
                    "email": "admin@example.com",
                    "tenant_id": tenant_id,
                    "user_type": "administrator",
                }
            ],
        )[0]
        self.app.data.insert(
            "auth",
            [{"user": user_id, "token": "video-token", "_updated": utcnow()}],
        )
        credentials = b64encode(b"video-token:").decode("ascii")
        self.auth = {"Authorization": "basic " + credentials}

    async def request(self, method, url, **kwargs):
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            response = await self.client.open(url, method=method, **kwargs)
            response.body = await response.get_data()
        return response

    async def send_secrets(self, content, headers=None):
        return await self.request(
            "POST",
            "/api/video_upload/credential",
            files={"secretsFile": FileStorage(BytesIO(content), filename="s.json")},
            headers=self.auth if headers is None else headers,
        )

    def global_prefs(self):
        return get_resource_service("global_preferences").get_global_prefs()

    async def test_credential_requires_login(self):
        response = await self.send_secrets(json.dumps(WEB_SECRETS).encode(), {})
        self.assertEqual(response.status_code, 401)
        self.assertNotIn(YOUTUBE_SECRETS, self.global_prefs())

    async def test_credential_requires_a_secrets_file(self):
        response = await self.request(
            "POST", "/api/video_upload/credential", headers=self.auth
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            json.loads(response.body)["_error"],
            "Please provide your youtube credentials",
        )

    async def test_credential_rejects_a_non_web_oauth_project(self):
        response = await self.send_secrets(json.dumps({"installed": {}}).encode())
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(YOUTUBE_SECRETS, self.global_prefs())

    async def test_credential_stores_secrets_and_answers_the_consent_url(self):
        response = await self.send_secrets(json.dumps(WEB_SECRETS).encode())
        self.assertEqual(response.status_code, 200, response.body)
        self.assertTrue(
            response.body.startswith(b"https://accounts.google.com/o/oauth2/auth?")
        )
        self.assertIn(b"client_id=client-id", response.body)
        self.assertEqual(self.global_prefs()[YOUTUBE_SECRETS], WEB_SECRETS)

    async def test_callback_stores_the_refresh_token(self):
        get_resource_service("global_preferences").save_preference(
            YOUTUBE_SECRETS, WEB_SECRETS
        )
        with patch("liveblog.video_upload.video_upload.Flow") as flow:
            flow.from_client_config.return_value.credentials = MagicMock(
                client_id="client-id",
                client_secret="client-secret",
                refresh_token="refresh-token",
            )
            response = await self.request(
                "GET", "/api/video_upload/oauth2callback?code=abc&state=xyz"
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], self.app.config["CLIENT_URL"])
        self.assertEqual(
            self.global_prefs()[YOUTUBE_CREDENTIALS],
            {
                "client_id": "client-id",
                "client_secret": "client-secret",
                "refresh_token": "refresh-token",
            },
        )

    async def test_callback_with_access_denied_redirects_without_storing(self):
        get_resource_service("global_preferences").save_preference(
            YOUTUBE_SECRETS, WEB_SECRETS
        )
        response = await self.request(
            "GET", "/api/video_upload/oauth2callback?error=access_denied"
        )
        self.assertEqual(response.status_code, 302)
        self.assertNotIn(YOUTUBE_CREDENTIALS, self.global_prefs())

    async def test_token_without_credentials_answers_501(self):
        response = await self.request("GET", "/api/video_upload/token")
        self.assertEqual(response.status_code, 501)

    async def test_token_answers_a_fresh_access_token(self):
        get_resource_service("global_preferences").save_preference(
            YOUTUBE_CREDENTIALS,
            {
                "client_id": "client-id",
                "client_secret": "client-secret",
                "refresh_token": "refresh-token",
            },
        )
        with patch("liveblog.video_upload.video_upload.requests.post") as post:
            post.return_value.text = json.dumps({"access_token": "access-token"})
            response = await self.request("GET", "/api/video_upload/token")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.body), "access-token")
        self.assertEqual(
            post.call_args.kwargs["data"]["refresh_token"], "refresh-token"
        )
