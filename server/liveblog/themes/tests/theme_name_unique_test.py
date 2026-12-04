import io
import json
import os
import shutil
import tempfile
import zipfile
from base64 import b64encode
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import flask
from bson import ObjectId
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError
from superdesk.tests import TestCase
from superdesk.utc import utcnow

import liveblog.blogs as blogapp
import liveblog.tenants as tenants_app
import liveblog.theme_settings as theme_settings_app
import liveblog.themes as themeapp
import liveblog.themes.themes as themes_module
from liveblog.system_themes import system_themes
from liveblog.tests.helpers import setup_tenant_for_test
from liveblog.tests.tenant_test_case import TenantAwareTestCase
from liveblog.themes.commands import RegisterLocalThemesCommand, RegisterThemeCommand

from .themes_test import init_themes_test_app

NAME_TAKEN = "A theme with the given name ({}) already exists!"


def theme_zip(name, template, script="/* script */", version="1.0.0", extra=None):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(
            "lb-theme/theme.json",
            json.dumps({"name": name, "version": version, "scripts": ["theme.js"]}),
        )
        zf.writestr("lb-theme/template.html", template)
        zf.writestr("lb-theme/theme.js", script)
        for path, content in (extra or {}).items():
            zf.writestr("lb-theme/{}".format(path), content)
    archive.seek(0)
    return archive


def patch_theme_directories(test_case):
    """Point uploads and compiled templates at a temporary directory."""
    root = tempfile.mkdtemp()
    test_case.addCleanup(shutil.rmtree, root, True)
    upload_dir = os.path.join(root, "themes")
    os.makedirs(upload_dir)
    os.makedirs(os.path.join(root, "compiled"))
    for name, value in (
        ("UPLOAD_THEMES_DIRECTORY", upload_dir),
        ("COMPILED_TEMPLATES_PATH", os.path.join(root, "compiled")),
    ):
        patcher = patch.object(themes_module, name, value)
        patcher.start()
        test_case.addCleanup(patcher.stop)
    return upload_dir


def read_file(*parts):
    with open(os.path.join(*parts)) as f:
        return f.read()


class ThemeNameUniqueTestCase(TenantAwareTestCase):
    def setUp(self):
        super().setUp()
        init_themes_test_app(self)
        self.setup_tenant_and_user("Tenant A", "user_a")

        features = MagicMock()
        features.is_limit_reached.return_value = False
        features.is_enabled.return_value = False
        features_patch = patch.object(self.app, "features", features)
        features_patch.start()
        self.addCleanup(features_patch.stop)

        # Republishing blogs after a theme update needs S3 and Celery.
        publish_patch = patch.object(
            themes_module.ThemesService, "publish_related_blogs", return_value=[]
        )
        publish_patch.start()
        self.addCleanup(publish_patch.stop)

        self.upload_dir = patch_theme_directories(self)
        self.themes = get_resource_service("themes")
        self.tenant_a, self.user_a = self.tenant_id, self.user
        self.tenant_b = get_resource_service("tenants").post([{"name": "Tenant B"}])[0]
        self.user_b = {
            "_id": ObjectId(),
            "username": "user_b",
            "tenant_id": self.tenant_b,
        }

    def stored(self, name):
        collection = self.app.data.mongo.pymongo("themes").db["themes"]
        return list(collection.find({"name": name}))

    def upload(self, user, archive):
        self.set_user_context(user)
        return themes_module.register_a_theme(archive)

    def create_blog(self, tenant_id, theme_name):
        blog_id = ObjectId()
        self.app.data.insert(
            "blogs",
            [
                {
                    "_id": blog_id,
                    "title": "blog",
                    "tenant_id": tenant_id,
                    "blog_status": "open",
                    "blog_preferences": {"language": "en", "theme": theme_name},
                    "public_urls": {"output": {}, "theme": {}},
                    "members": [],
                }
            ],
        )
        return str(blog_id)

    def embed_html(self, blog_id):
        response = self.client.get("/embed/{}".format(blog_id))
        self.assertEqual(response.status_code, 200)
        return response.data.decode("utf-8")

    @contextmanager
    def outside_request(self):
        """Run code the way `manage.py` runs a command: app context, no request."""
        user = flask.g.get("user")
        self.ctx.pop()
        try:
            with self.app.app_context():
                yield
        finally:
            self.ctx = self.app.test_request_context()
            self.ctx.push()
            self.set_user_context(user)

    def test_owner_can_upload_a_new_version(self):
        self.upload(self.user_a, theme_zip("company-theme", "<p>v1</p>"))

        result, _ = self.upload(
            self.user_a, theme_zip("company-theme", "<p>v2</p>", version="2.0.0")
        )

        self.assertEqual(result["status"], "updated")
        stored = self.stored("company-theme")
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["tenant_id"], self.tenant_a)
        self.assertEqual(stored[0]["version"], "2.0.0")
        self.assertEqual(
            read_file(self.upload_dir, "company-theme", "template.html"), "<p>v2</p>"
        )

    def test_upload_of_other_tenant_theme_name_writes_no_file(self):
        self.upload(self.user_a, theme_zip("company-theme", "<p>tenant a</p>"))

        error, status = self.upload(
            self.user_b,
            theme_zip("company-theme", "<p>tenant b</p>", extra={"b.js": "b"}),
        )

        self.assertEqual(status, 400)
        self.assertEqual(json.loads(error)["error"], NAME_TAKEN.format("company-theme"))
        self.assertEqual(
            sorted(os.listdir(os.path.join(self.upload_dir, "company-theme"))),
            ["template.html", "theme.js", "theme.json"],
        )
        self.assertEqual(
            read_file(self.upload_dir, "company-theme", "template.html"),
            "<p>tenant a</p>",
        )

    def test_upload_of_system_theme_name_is_rejected(self):
        for name in system_themes:
            error, status = self.upload(self.user_b, theme_zip(name, "<p>b</p>"))
            self.assertEqual(status, 400, name)
            self.assertEqual(json.loads(error)["error"], NAME_TAKEN.format(name))
        self.assertEqual(os.listdir(self.upload_dir), [])

    def test_upload_of_tenantless_theme_name_is_rejected(self):
        self.app.data.insert("themes", [{"name": "legacy-theme", "tenant_id": None}])

        error, status = self.upload(self.user_b, theme_zip("legacy-theme", "<p>b</p>"))

        self.assertEqual(status, 400)
        self.assertFalse(os.path.exists(os.path.join(self.upload_dir, "legacy-theme")))

    def test_api_create_of_other_tenant_theme_name_is_rejected(self):
        self.set_user_context(self.user_a)
        self.themes.post([{"name": "company-theme"}])

        self.set_user_context(self.user_b)
        with self.assertRaises(SuperdeskApiError) as ctx:
            self.themes.post([{"name": "company-theme"}])

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.message, NAME_TAKEN.format("company-theme"))
        self.assertEqual(
            [t["tenant_id"] for t in self.stored("company-theme")], [self.tenant_a]
        )

    def test_api_create_of_system_theme_name_is_rejected(self):
        self.set_user_context(self.user_b)

        with self.assertRaises(SuperdeskApiError) as ctx:
            self.themes.post([{"name": "angular"}])

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(self.stored("angular"), [])

    def test_rename_to_other_tenant_theme_name_is_rejected(self):
        self.set_user_context(self.user_a)
        self.themes.post([{"name": "company-theme"}])
        self.set_user_context(self.user_b)
        self.themes.post([{"name": "b-theme"}])
        b_theme = self.themes.find_one(req=None, name="b-theme")

        for write in (
            lambda: self.themes.patch(b_theme["_id"], {"name": "company-theme"}),
            lambda: self.themes.put(b_theme["_id"], {"name": "company-theme"}),
        ):
            with self.assertRaises(SuperdeskApiError) as ctx:
                write()
            self.assertEqual(ctx.exception.status_code, 400)

        self.assertEqual(len(self.stored("company-theme")), 1)

    def test_register_local_themes_keeps_uploaded_theme_tenant(self):
        self.upload(self.user_a, theme_zip("company-theme", "<div>TENANT-A</div>"))
        blog_a = self.create_blog(self.tenant_a, "company-theme")

        # Deploys run the command on every release, so it must be idempotent.
        for _ in range(2):
            with self.outside_request():
                RegisterLocalThemesCommand().run()

        for name in system_themes + ("company-theme",):
            self.assertEqual(len(self.stored(name)), 1, name)
        self.assertEqual(self.stored("company-theme")[0]["tenant_id"], self.tenant_a)
        self.assertIsNone(self.stored("classic")[0]["tenant_id"])
        self.assertIn("TENANT-A", self.embed_html(blog_a))

        self.set_user_context(self.user_b)
        self.assertIsNone(self.themes.find_one(req=None, name="company-theme"))

    def test_register_local_themes_with_legacy_duplicate_names(self):
        self.upload(self.user_a, theme_zip("company-theme", "<div>ON-DISK</div>"))
        self.app.data.insert(
            "themes",
            [{"name": "company-theme", "template": "B", "tenant_id": self.tenant_b}],
        )

        with self.outside_request():
            RegisterLocalThemesCommand().run()

        self.assertEqual(
            sorted(str(t["tenant_id"]) for t in self.stored("company-theme")),
            sorted([str(self.tenant_a), str(self.tenant_b)]),
        )

    def test_register_theme_command_updates_the_owner_theme(self):
        self.upload(self.user_a, theme_zip("company-theme", "<p>v1</p>"))
        archive_path = os.path.join(self.upload_dir, "..", "company-theme.zip")
        with open(archive_path, "wb") as f:
            f.write(theme_zip("company-theme", "<p>v2</p>", version="2.0.0").read())

        with self.outside_request():
            RegisterThemeCommand().run(archive_path)

        stored = self.stored("company-theme")
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["tenant_id"], self.tenant_a)
        self.assertEqual(stored[0]["version"], "2.0.0")


class ThemeUploadTenantRulesTestCase(TestCase):
    """Tenant rules of the theme upload, redeploy and download endpoints."""

    def setUp(self):
        if "upload_theme" not in self.app.blueprints:
            themeapp.init_app(self.app)
        if "blogs" not in self.app.config["DOMAIN"]:
            blogapp.init_app(self.app)
        if "tenants" not in self.app.config["DOMAIN"]:
            tenants_app.init_app(self.app)
        if "theme_settings" not in self.app.config["DOMAIN"]:
            theme_settings_app.init_app(self.app)
        self.client = self.app.test_client()
        self.app.features = MagicMock()
        self.app.features.is_limit_reached.return_value = False
        self.upload_dir = patch_theme_directories(self)
        publish_patch = patch.object(
            themes_module.ThemesService, "publish_related_blogs", return_value=[]
        )
        publish_patch.start()
        self.addCleanup(publish_patch.stop)

        self.tenant_a = setup_tenant_for_test(self.app, "Tenant A")
        self.tenant_b = setup_tenant_for_test(self.app, "Tenant B")
        self.headers_a = self.admin_headers("admin_a", self.tenant_a)
        self.headers_b = self.admin_headers("admin_b", self.tenant_b)

    def admin_headers(self, username, tenant_id):
        user_id = get_resource_service("users").post(
            [
                {
                    "username": username,
                    "password": "test_password",
                    "email": "{}@example.com".format(username),
                    "is_active": True,
                    "is_enabled": True,
                    "needs_activation": False,
                    "user_type": "administrator",
                    "tenant_id": tenant_id,
                }
            ]
        )[0]
        token = "test-token-{}".format(ObjectId())
        self.app.data.insert(
            "auth", [{"user": ObjectId(user_id), "token": token, "_updated": utcnow()}]
        )
        return {"Authorization": b"basic " + b64encode(token.encode("ascii") + b":")}

    def upload(self, archive, headers):
        return self.client.post(
            "/api/theme-upload",
            data={"media": (archive, "theme.zip")},
            headers=headers,
            content_type="multipart/form-data",
        )

    def stored(self, name):
        collection = self.app.data.mongo.pymongo("themes").db["themes"]
        return list(collection.find({"name": name}))

    def test_upload_lands_in_caller_tenant(self):
        response = self.upload(theme_zip("a-theme", "<p>a</p>"), self.headers_a)

        self.assertEqual(response.status_code, 200, response.get_data())
        self.assertEqual(
            [t["tenant_id"] for t in self.stored("a-theme")], [self.tenant_a]
        )

    def test_owner_can_redeploy_and_download(self):
        self.upload(theme_zip("a-theme", "<p>a</p>"), self.headers_a)

        redeploy = self.client.get(
            "/api/theme-redeploy/a-theme", headers=self.headers_a
        )
        download = self.client.get(
            "/api/theme-download/a-theme", headers=self.headers_a
        )

        self.assertEqual(redeploy.status_code, 200, redeploy.get_data())
        self.assertEqual(json.loads(redeploy.get_data())["_action"], "updated")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.headers["Content-Type"], "application/zip")

    def test_other_tenant_theme_cannot_be_redeployed_downloaded_or_overwritten(self):
        self.upload(theme_zip("a-theme", "<p>a</p>"), self.headers_a)
        version = self.stored("a-theme")[0]["_etag"]

        for route in ("theme-redeploy", "theme-download"):
            response = self.client.get(
                "/api/{}/a-theme".format(route), headers=self.headers_b
            )
            self.assertEqual(response.status_code, 404, route)

        response = self.upload(theme_zip("a-theme", "<p>b</p>"), self.headers_b)
        self.assertEqual(response.status_code, 400)
        self.assertIn(NAME_TAKEN.format("a-theme"), response.get_data(as_text=True))

        self.assertEqual(
            read_file(self.upload_dir, "a-theme", "template.html"), "<p>a</p>"
        )
        self.assertEqual(self.stored("a-theme")[0]["_etag"], version)

    def test_system_theme_can_be_downloaded_but_not_overwritten(self):
        self.app.data.insert("themes", [{"name": "classic", "tenant_id": None}])

        download = self.client.get(
            "/api/theme-download/classic", headers=self.headers_b
        )
        upload = self.upload(theme_zip("classic", "<p>b</p>"), self.headers_b)

        self.assertEqual(download.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(download.get_data())) as zf:
            self.assertTrue(any(n.endswith("theme.json") for n in zf.namelist()))
        self.assertEqual(upload.status_code, 400)
        self.assertEqual(os.listdir(self.upload_dir), [])
        self.assertEqual(len(self.stored("classic")), 1)
