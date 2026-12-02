import os
import shutil
import tempfile
from base64 import b64encode
from unittest.mock import MagicMock, patch

from bson import ObjectId
from superdesk import get_resource_service
from superdesk.utc import utcnow
from werkzeug.datastructures import FileStorage

import liveblog.blogs as blogapp
import liveblog.tenants as tenants_app
import liveblog.theme_settings as theme_settings_app
import liveblog.themes as themeapp
from liveblog.tests.base import TestCase
from liveblog.tests.helpers import setup_tenant_for_test
from liveblog.tests.mocked_s3 import MEDIA_PREFIX, MockedS3Mixin
from liveblog.themes.tests.theme_upload_test import make_theme_zip

ROOT = "lb-theme-test"


class S3ThemeAssetsTestCase(MockedS3Mixin, TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        if "upload_theme" not in self.app.blueprints:
            themeapp.init_app(self.app)
        if "blogs" not in self.app.config["DOMAIN"]:
            blogapp.init_app(self.app)
        if "tenants" not in self.app.config["DOMAIN"]:
            tenants_app.init_app(self.app)
        if "theme_settings" not in self.app.config["DOMAIN"]:
            theme_settings_app.init_app(self.app)
        self.tenant_id = setup_tenant_for_test(self.app)
        features = MagicMock()
        features.is_limit_reached.return_value = False
        self.enterContext(patch.object(self.app, "features", features, create=True))

        tmp_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp_root, True)
        for name in ("UPLOAD_THEMES_DIRECTORY", "COMPILED_TEMPLATES_PATH"):
            path = os.path.join(tmp_root, name.lower())
            os.makedirs(path)
            self.enterContext(patch(f"liveblog.themes.themes.{name}", path))

        self.token = self.create_admin_token()
        self.use_mocked_s3()

    def create_admin_token(self):
        user_id = get_resource_service("users").post(
            [
                {
                    "username": "s3_theme_admin",
                    "password": "test_password",
                    "email": "s3_theme_admin@example.com",
                    "is_active": True,
                    "is_enabled": True,
                    "needs_activation": False,
                    "user_type": "administrator",
                    "tenant_id": self.tenant_id,
                }
            ]
        )[0]
        token = f"test-token-{ObjectId()}"
        self.app.data.insert(
            "auth", [{"user": ObjectId(user_id), "token": token, "_updated": utcnow()}]
        )
        return token

    async def upload(self, theme_json, css):
        archive = make_theme_zip(
            theme_json,
            {
                f"{ROOT}/styles/theme.css": css,
                f"{ROOT}/scripts/theme.js": "console.log('theme');",
            },
            root=ROOT,
        )
        credentials = b64encode(self.token.encode("ascii") + b":").decode("ascii")
        async with self.app.app_context():
            response = await self.app.test_client().post(
                "/api/theme-upload",
                files={"media": FileStorage(archive, filename="theme.zip")},
                headers={"Authorization": "basic " + credentials},
            )
            body = await response.get_data()
        self.assertEqual(response.status_code, 200, body)

    def stored_theme(self, name):
        return self.app.data.mongo.find_one_raw("themes", name=name)

    async def test_upload_publishes_the_theme_files_under_its_version(self):
        await self.upload(
            {"name": "s3-theme", "version": "1.2.3"}, "body { color: red; }"
        )

        folder = "1.2.3/s3-theme/"
        self.assertEqual(
            self.s3_keys(),
            [
                folder + "scripts/theme.js",
                folder + "styles/theme.css",
                folder + "template.html",
                folder + "theme.json",
            ],
        )
        self.assertEqual(
            self.s3_object(folder + "styles/theme.css"),
            ("body { color: red; }", "text/css"),
        )
        self.assertEqual(
            self.s3_object(folder + "scripts/theme.js")[1], "application/javascript"
        )
        self.assertEqual(
            self.stored_theme("s3-theme")["public_url"], f"{MEDIA_PREFIX}/{folder}"
        )

    async def test_upload_of_the_same_version_keeps_the_stored_files(self):
        theme_json = {"name": "s3-theme", "version": "1.2.3"}
        await self.upload(theme_json, "body { color: red; }")
        await self.upload(theme_json, "body { color: blue; }")

        css, _ = self.s3_object("1.2.3/s3-theme/styles/theme.css")
        self.assertEqual(css, "body { color: red; }")

    async def test_theme_without_version_is_published_under_one_folder(self):
        await self.upload({"name": "s3-theme"}, "body { color: red; }")

        keys = self.s3_keys()
        self.assertEqual(len(keys), 4)
        folder = keys[0][: keys[0].index("/s3-theme/")] + "/s3-theme/"
        self.assertTrue(all(key.startswith(folder) for key in keys), keys)
        self.assertEqual(
            self.stored_theme("s3-theme")["public_url"], f"{MEDIA_PREFIX}/{folder}"
        )
