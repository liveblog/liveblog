import json
import os
import shutil
import tempfile
import zipfile
from base64 import b64encode
from io import BytesIO
from unittest.mock import MagicMock, patch

from bson import ObjectId

import liveblog.blogs as blogapp
import liveblog.tenants as tenants_app
import liveblog.theme_settings as theme_settings_app
import liveblog.themes as themeapp
from superdesk import get_resource_service
from superdesk.tests import TestCase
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
    def setUp(self):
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

    def login(self, username, user_type, privileges=None):
        user = {
            "username": username,
            "password": "test_password",
            "email": "{}@example.com".format(username),
            "is_active": True,
            "is_enabled": True,
            "needs_activation": False,
            "user_type": user_type,
            "tenant_id": self.tenant_id,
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
        return {"Authorization": b"basic " + b64encode(token.encode("ascii") + b":")}

    def upload(self, archive, headers=None):
        return self.client.post(
            "/api/theme-upload",
            data={"media": (archive, "theme.zip")},
            headers=headers or {},
            content_type="multipart/form-data",
        )

    def list_tree(self):
        found = set()
        for root, dirs, files in os.walk(self.tmp_root):
            for name in dirs + files:
                found.add(os.path.relpath(os.path.join(root, name), self.tmp_root))
        return found

    def test_requests_without_token_get_401(self):
        archive = make_theme_zip({"name": "no-token-theme"})
        self.assertEqual(self.upload(archive).status_code, 401)
        self.assertEqual(
            self.client.get("/api/theme-redeploy/classic").status_code, 401
        )
        self.assertEqual(
            self.client.get("/api/theme-download/classic").status_code, 401
        )
        self.assertEqual(
            self.client.get(
                "/api/theme-download/classic", headers={"Authorization": "invalid"}
            ).status_code,
            401,
        )
        self.assertFalse(
            os.path.exists(os.path.join(self.upload_dir, "no-token-theme"))
        )

    def test_preflight_request_is_not_rejected(self):
        response = self.client.open("/api/theme-upload", method="OPTIONS")
        self.assertNotIn(response.status_code, (401, 403))

    def test_user_without_privilege_gets_403(self):
        headers = {"Authorization": self.plain_token}
        archive = make_theme_zip({"name": "plain-user-theme"})
        self.assertEqual(self.upload(archive, headers).status_code, 403)
        self.assertEqual(
            self.client.get("/api/theme-redeploy/classic", headers=headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/api/theme-download/classic", headers=headers).status_code,
            403,
        )
        self.assertFalse(
            os.path.exists(os.path.join(self.upload_dir, "plain-user-theme"))
        )

    def test_create_privilege_allows_upload_only(self):
        headers = {"Authorization": self.creator_token}
        archive = make_theme_zip({"name": "creator-theme", "version": "1.0.0"})
        response = self.upload(archive, headers)
        self.assertEqual(response.status_code, 200, response.get_data())
        self.assertTrue(
            os.path.isfile(os.path.join(self.upload_dir, "creator-theme", "theme.json"))
        )
        self.assertEqual(
            self.client.get(
                "/api/theme-redeploy/creator-theme", headers=headers
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/api/theme-download/creator-theme", headers=headers
            ).status_code,
            403,
        )

    def test_read_privilege_allows_download_only(self):
        archive = make_theme_zip({"name": "reader-theme"})
        response = self.upload(archive, {"Authorization": self.admin_token})
        self.assertEqual(response.status_code, 200, response.get_data())

        headers = {
            "Authorization": self.login("theme_reader", "user", {"themes_read": 1})
        }
        self.assertEqual(
            self.client.get(
                "/api/theme-download/reader-theme", headers=headers
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                "/api/theme-redeploy/reader-theme", headers=headers
            ).status_code,
            403,
        )
        self.assertEqual(
            self.upload(make_theme_zip({"name": "reader-upload"}), headers).status_code,
            403,
        )

    def test_admin_can_upload_and_download_theme(self):
        headers = self.basic_auth(self.admin_token)
        archive = make_theme_zip({"name": "admin-theme", "version": "2.0.0"})
        response = self.upload(archive, headers)
        self.assertEqual(response.status_code, 200, response.get_data())
        self.assertEqual(
            json.loads(response.get_data())["theme"]["name"], "admin-theme"
        )
        self.assertIsNotNone(
            get_resource_service("themes").find_one(req=None, name="admin-theme")
        )

        response = self.client.get("/api/theme-download/admin-theme", headers=headers)
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(BytesIO(response.get_data())) as zf:
            self.assertIn("lb-theme-admin-theme-2.0.0/theme.json", zf.namelist())

    def test_upload_rejects_extends_cycle(self):
        headers = self.basic_auth(self.admin_token)
        for theme in (
            {"name": "up-b", "version": "1.0.0"},
            {"name": "up-a", "version": "1.0.0", "extends": "up-b"},
        ):
            response = self.upload(make_theme_zip(theme), headers)
            self.assertEqual(response.status_code, 200, response.get_data())

        archive = make_theme_zip(
            {"name": "up-b", "version": "1.0.1", "extends": "up-a"}
        )
        response = self.upload(archive, headers)

        self.assertEqual(response.status_code, 400, response.get_data())
        stored = get_resource_service("themes").find_one(req=None, name="up-b")
        self.assertNotIn("extends", stored)

    def test_theme_name_must_be_a_single_path_segment(self):
        headers = {"Authorization": self.admin_token}
        before = self.list_tree()
        for name in ("../outside", "nested/name", "a\\b", "..", ".", "", "/abs"):
            archive = make_theme_zip({"name": name})
            response = self.upload(archive, headers)
            self.assertEqual(response.status_code, 400, name)
        self.assertEqual(self.list_tree(), before)

    def test_zip_entry_outside_theme_directory_is_rejected(self):
        headers = {"Authorization": self.admin_token}
        before = self.list_tree()
        entries = (
            "lb-theme-test/../../outside.txt",
            "lb-theme-test/templates/../../../outside.txt",
            "lb-theme-test/../entry-theme-other/sibling.txt",
        )
        for entry in entries:
            archive = make_theme_zip({"name": "entry-theme"}, {entry: "content"})
            response = self.upload(archive, headers)
            self.assertEqual(response.status_code, 400, entry)
        self.assertEqual(self.list_tree(), before)

    def test_absolute_zip_entry_is_rejected(self):
        headers = {"Authorization": self.admin_token}
        before = self.list_tree()
        target = os.path.join(self.tmp_root, "absolute.txt")
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as zf:
            zf.writestr("theme.json", json.dumps({"name": "abs-theme"}))
            zf.writestr(target, "content")
        buffer.seek(0)
        self.assertEqual(self.upload(buffer, headers).status_code, 400)
        self.assertEqual(self.list_tree(), before)

    def test_invalid_theme_name_param_gets_400(self):
        headers = {"Authorization": self.admin_token}
        for name in ("a..b", "a\\b", ".."):
            for route in ("theme-redeploy", "theme-download"):
                response = self.client.get(
                    "/api/{}/{}".format(route, name), headers=headers
                )
                self.assertEqual(response.status_code, 400, (route, name))

    def test_style_outside_theme_directory_is_not_stored(self):
        marker = os.path.join(self.tmp_root, "a", "b", "marker.txt")
        with open(marker, "w") as f:
            f.write("MARKER-CONTENT")
        sibling_dir = os.path.join(self.upload_dir, "style-theme-other")
        os.makedirs(sibling_dir)
        with open(os.path.join(sibling_dir, "sibling.css"), "w") as f:
            f.write("SIBLING-CONTENT")
        archive = make_theme_zip(
            {
                "name": "style-theme",
                "styles": [
                    "../../marker.txt",
                    marker,
                    "../style-theme-other/sibling.css",
                ],
            }
        )
        response = self.upload(archive, {"Authorization": self.admin_token})
        self.assertEqual(response.status_code, 200, response.get_data())
        self.assertNotIn(b"MARKER-CONTENT", response.get_data())

        theme = get_resource_service("themes").find_one(req=None, name="style-theme")
        self.assertEqual(theme["files"]["styles"], {})
        self.assertNotIn("MARKER-CONTENT", json.dumps(theme, default=str))
        self.assertNotIn("SIBLING-CONTENT", json.dumps(theme, default=str))

        listing = self.client.get(
            "/api/themes", headers={"Authorization": self.admin_token}
        )
        self.assertEqual(listing.status_code, 200)
        self.assertIn(b"style-theme", listing.get_data())
        self.assertNotIn(b"MARKER-CONTENT", listing.get_data())

    def test_style_inside_theme_directory_is_stored(self):
        archive = make_theme_zip(
            {"name": "styled-theme", "styles": ["css/main.css"]},
            {"lb-theme-test/css/main.css": "body { color: red; }"},
        )
        response = self.upload(archive, {"Authorization": self.admin_token})
        self.assertEqual(response.status_code, 200, response.get_data())

        theme = get_resource_service("themes").find_one(req=None, name="styled-theme")
        self.assertEqual(
            list(theme["files"]["styles"].values()), ["body { color: red; }"]
        )
