import json
import os
import shutil
import tempfile
import zipfile
from base64 import b64encode
from io import BytesIO
from unittest.mock import MagicMock, patch

from bson import ObjectId
from werkzeug.datastructures import FileStorage

import liveblog.blogs as blogapp
import liveblog.tenants as tenants_app
import liveblog.theme_settings as theme_settings_app
import liveblog.themes as themeapp
from superdesk import get_resource_service
from liveblog.tests.base import TestCase
from superdesk.utc import utcnow

from liveblog.tests.helpers import setup_tenant_for_test


def make_theme_zip(theme_json, extra_files=None, root="lb-theme-test"):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("{}/theme.json".format(root), json.dumps(theme_json))
        zf.writestr("{}/template.html".format(root), "<div>{{ blog.title }}</div>")
        for name, content in (extra_files or {}).items():
            zf.writestr(name, content)
    buffer.seek(0)
    return buffer


class ThemeUploadTestCase(TestCase):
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
        self.client = self.app.test_client()
        self.app.features = MagicMock()
        self.app.features.is_limit_reached.return_value = False

        self.tmp_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp_root, True)
        self.upload_dir = os.path.join(self.tmp_root, "a", "b", "themes")
        compiled_dir = os.path.join(self.tmp_root, "a", "b", "compiled")
        os.makedirs(self.upload_dir)
        os.makedirs(compiled_dir)

        for name, value in (
            ("UPLOAD_THEMES_DIRECTORY", self.upload_dir),
            ("COMPILED_TEMPLATES_PATH", compiled_dir),
        ):
            patcher = patch("liveblog.themes.themes.{}".format(name), value)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.admin_token = self.login("theme_admin", "administrator")
        self.creator_token = self.login("theme_creator", "user", {"themes_create": 1})
        self.plain_token = self.login("theme_plain", "user", {})

    def login(self, username, user_type, privileges=None, tenant_id=None):
        user = {
            "username": username,
            "password": "test_password",
            "email": "{}@example.com".format(username),
            "is_active": True,
            "is_enabled": True,
            "needs_activation": False,
            "user_type": user_type,
            "tenant_id": tenant_id or self.tenant_id,
        }
        if privileges is not None:
            role_ids = get_resource_service("roles").post(
                [{"name": "role-{}".format(username), "privileges": privileges}]
            )
            user["role"] = role_ids[0]
        user_id = get_resource_service("users").post([user])[0]

        token = "test-token-{}".format(ObjectId())
        self.app.data.insert(
            "auth", [{"user": ObjectId(user_id), "token": token, "_updated": utcnow()}]
        )
        return token

    def basic_auth(self, token):
        credentials = b64encode(token.encode("ascii") + b":").decode("ascii")
        return {"Authorization": "basic " + credentials}

    async def request(self, method, url, **kwargs):
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            response = await self.client.open(url, method=method, **kwargs)
            response.body = await response.get_data()
        return response

    async def get(self, url, **kwargs):
        return await self.request("GET", url, **kwargs)

    async def upload(self, archive, headers=None):
        return await self.request(
            "POST",
            "/api/theme-upload",
            files={"media": FileStorage(archive, filename="theme.zip")},
            headers=headers or {},
        )

    def list_tree(self):
        found = set()
        for root, dirs, files in os.walk(self.tmp_root):
            for name in dirs + files:
                found.add(os.path.relpath(os.path.join(root, name), self.tmp_root))
        return found

    async def test_requests_without_token_get_401(self):
        archive = make_theme_zip({"name": "no-token-theme"})
        self.assertEqual((await self.upload(archive)).status_code, 401)
        self.assertEqual(
            (await self.get("/api/theme-redeploy/classic")).status_code, 401
        )
        self.assertEqual(
            (await self.get("/api/theme-download/classic")).status_code, 401
        )
        self.assertEqual(
            (
                await self.get(
                    "/api/theme-download/classic", headers={"Authorization": "invalid"}
                )
            ).status_code,
            401,
        )
        self.assertFalse(
            os.path.exists(os.path.join(self.upload_dir, "no-token-theme"))
        )

    async def test_preflight_request_is_not_rejected(self):
        response = await self.request("OPTIONS", "/api/theme-upload")
        self.assertNotIn(response.status_code, (401, 403))

    async def test_user_without_privilege_gets_403(self):
        headers = {"Authorization": self.plain_token}
        archive = make_theme_zip({"name": "plain-user-theme"})
        self.assertEqual((await self.upload(archive, headers)).status_code, 403)
        self.assertEqual(
            (
                await self.get("/api/theme-redeploy/classic", headers=headers)
            ).status_code,
            403,
        )
        self.assertEqual(
            (
                await self.get("/api/theme-download/classic", headers=headers)
            ).status_code,
            403,
        )
        self.assertFalse(
            os.path.exists(os.path.join(self.upload_dir, "plain-user-theme"))
        )

    async def test_create_privilege_allows_upload_only(self):
        headers = {"Authorization": self.creator_token}
        archive = make_theme_zip({"name": "creator-theme", "version": "1.0.0"})
        response = await self.upload(archive, headers)
        self.assertEqual(response.status_code, 200, response.body)
        self.assertTrue(
            os.path.isfile(os.path.join(self.upload_dir, "creator-theme", "theme.json"))
        )
        self.assertEqual(
            (
                await self.get("/api/theme-redeploy/creator-theme", headers=headers)
            ).status_code,
            403,
        )
        self.assertEqual(
            (
                await self.get("/api/theme-download/creator-theme", headers=headers)
            ).status_code,
            403,
        )

    async def test_admin_can_upload_and_download_theme(self):
        headers = self.basic_auth(self.admin_token)
        archive = make_theme_zip({"name": "admin-theme", "version": "2.0.0"})
        response = await self.upload(archive, headers)
        self.assertEqual(response.status_code, 200, response.body)
        self.assertEqual(json.loads(response.body)["theme"]["name"], "admin-theme")
        self.assertIsNotNone(
            get_resource_service("themes").find_one(req=None, name="admin-theme")
        )

        response = await self.get("/api/theme-download/admin-theme", headers=headers)
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(BytesIO(response.body)) as zf:
            self.assertIn("lb-theme-admin-theme-2.0.0/theme.json", zf.namelist())

    async def test_theme_name_must_be_a_single_path_segment(self):
        headers = {"Authorization": self.admin_token}
        before = self.list_tree()
        for name in ("../outside", "nested/name", "a\\b", "..", ".", "", "/abs"):
            archive = make_theme_zip({"name": name})
            response = await self.upload(archive, headers)
            self.assertEqual(response.status_code, 400, name)
        self.assertEqual(self.list_tree(), before)

    async def test_zip_entry_outside_theme_directory_is_rejected(self):
        headers = {"Authorization": self.admin_token}
        before = self.list_tree()
        entries = (
            "lb-theme-test/../../outside.txt",
            "lb-theme-test/templates/../../../outside.txt",
        )
        for entry in entries:
            archive = make_theme_zip({"name": "entry-theme"}, {entry: "content"})
            response = await self.upload(archive, headers)
            self.assertEqual(response.status_code, 400, entry)
        self.assertEqual(self.list_tree(), before)

    async def test_absolute_zip_entry_is_rejected(self):
        headers = {"Authorization": self.admin_token}
        before = self.list_tree()
        target = os.path.join(self.tmp_root, "absolute.txt")
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as zf:
            zf.writestr("theme.json", json.dumps({"name": "abs-theme"}))
            zf.writestr(target, "content")
        buffer.seek(0)
        self.assertEqual((await self.upload(buffer, headers)).status_code, 400)
        self.assertEqual(self.list_tree(), before)

    async def test_invalid_theme_name_param_gets_400(self):
        headers = {"Authorization": self.admin_token}
        for name in ("a..b", "a\\b", ".."):
            for route in ("theme-redeploy", "theme-download"):
                response = await self.get(
                    "/api/{}/{}".format(route, name), headers=headers
                )
                self.assertEqual(response.status_code, 400, (route, name))

    async def test_style_outside_theme_directory_is_not_stored(self):
        marker = os.path.join(self.tmp_root, "a", "b", "marker.txt")
        with open(marker, "w") as f:
            f.write("MARKER-CONTENT")
        archive = make_theme_zip(
            {"name": "style-theme", "styles": ["../../marker.txt", marker]}
        )
        response = await self.upload(archive, {"Authorization": self.admin_token})
        self.assertEqual(response.status_code, 200, response.body)
        self.assertNotIn(b"MARKER-CONTENT", response.body)

        theme = get_resource_service("themes").find_one(req=None, name="style-theme")
        self.assertEqual(theme["files"]["styles"], {})
        self.assertNotIn("MARKER-CONTENT", json.dumps(theme, default=str))

        listing = await self.get(
            "/api/themes", headers={"Authorization": self.admin_token}
        )
        self.assertEqual(listing.status_code, 200)
        self.assertIn(b"style-theme", listing.body)
        self.assertNotIn(b"MARKER-CONTENT", listing.body)

    async def test_style_inside_theme_directory_is_stored(self):
        archive = make_theme_zip(
            {"name": "styled-theme", "styles": ["css/main.css"]},
            {"lb-theme-test/css/main.css": "body { color: red; }"},
        )
        response = await self.upload(archive, {"Authorization": self.admin_token})
        self.assertEqual(response.status_code, 200, response.body)

        theme = get_resource_service("themes").find_one(req=None, name="styled-theme")
        self.assertEqual(
            list(theme["files"]["styles"].values()), ["body { color: red; }"]
        )

    async def test_authorization_header_is_required_on_every_request(self):
        headers = {"Authorization": self.admin_token}
        archive = make_theme_zip({"name": "header-theme"})
        self.assertEqual((await self.upload(archive, headers)).status_code, 200)
        self.assertEqual(
            (
                await self.get("/api/theme-download/header-theme", headers=headers)
            ).status_code,
            200,
        )

        archive = make_theme_zip({"name": "headerless-theme"})
        self.assertEqual((await self.upload(archive)).status_code, 401)
        for route in ("theme-download", "theme-redeploy"):
            response = await self.get("/api/{}/header-theme".format(route))
            self.assertEqual(response.status_code, 401, route)
        self.assertFalse(
            os.path.exists(os.path.join(self.upload_dir, "headerless-theme"))
        )

    async def test_theme_of_another_tenant_is_not_served(self):
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        other_tenant_id = setup_tenant_for_test(self.app, "Other Tenant")
        other_token = self.login(
            "other_admin", "administrator", tenant_id=other_tenant_id
        )
        archive = make_theme_zip({"name": "tenant-theme", "version": "1.0.0"})
        response = await self.upload(archive, {"Authorization": self.admin_token})
        self.assertEqual(response.status_code, 200, response.body)
        self.assertEqual(
            json.loads(response.body)["theme"]["tenant_id"], str(self.tenant_id)
        )

        response = await self.get(
            "/api/theme-download/tenant-theme",
            headers={"Authorization": self.admin_token},
        )
        self.assertEqual(response.status_code, 200)

        response = await self.get(
            "/api/theme-download/tenant-theme", headers={"Authorization": other_token}
        )
        self.assertNotIn(response.status_code, (200, 401, 403))
        self.assertNotEqual(response.headers.get("Content-Type"), "application/zip")
