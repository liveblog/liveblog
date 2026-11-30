"""The `user_management` plan feature: who may create users and blog members.

Runs on the Airtime provisioning test app, which has every resource involved
(users, blogs, membership requests, the partner API) wired up.
"""

import json
from unittest.mock import MagicMock, patch

import flask
from bson import ObjectId
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError

from liveblog.instance_settings.features_service import FeaturesService
from liveblog.partners.airtime.tests.provisioning_test import (
    ProvisioningTestCase,
    _db,
)
from settings import SUBSCRIPTION_LEVEL_AIRTIME_ONAIR, SUBSCRIPTION_LEVEL_NETWORK

REFUSAL = "User management is not available on this plan."


class FeatureDefaultTest(ProvisioningTestCase):
    def _features(self, plans, level):
        features = FeaturesService(self.app, MagicMock())
        features._settings = plans
        features.current_sub_level = lambda: level
        return features

    def test_missing_key_counts_as_enabled(self):
        features = self._features({"team": {"features": {}}}, "team")
        self.assertTrue(features.is_enabled("user_management"))

    def test_missing_plan_counts_as_enabled(self):
        features = self._features({}, "team")
        self.assertTrue(features.is_enabled("user_management"))

    def test_other_missing_features_stay_disabled(self):
        features = self._features({"team": {"features": {}}}, "team")
        self.assertFalse(features.is_enabled("syndication"))

    def test_explicit_false_disables_it(self):
        plans = {"team": {"features": {"user_management": False}}}
        self.assertFalse(self._features(plans, "team").is_enabled("user_management"))

    def test_network_ignores_the_plan(self):
        plans = {SUBSCRIPTION_LEVEL_NETWORK: {"features": {"user_management": False}}}
        features = self._features(plans, SUBSCRIPTION_LEVEL_NETWORK)
        self.assertTrue(features.is_enabled("user_management"))


class UserManagementTest(ProvisioningTestCase):
    def setUp(self):
        super().setUp()
        self.app.features._settings.update(
            {
                # No `user_management` key: the default applies.
                "team": {"features": {}, "limits": {"blogs": 5, "blog_members": 5}},
                # Ignored: network has every feature.
                SUBSCRIPTION_LEVEL_NETWORK: {
                    "features": {"user_management": False},
                    "limits": {},
                },
            }
        )
        # The plan allows station blogs only; editor blogs make the member
        # checks reachable over REST.
        self.app.features._settings[SUBSCRIPTION_LEVEL_AIRTIME_ONAIR]["limits"][
            "blogs"
        ] = 5
        for patcher in (
            patch.dict(self.app.config, {"STRIPE_BILLING_REQUIRED": False}),
            patch("superdesk.users.services.send_activate_account_email"),
            patch("liveblog.blogs.request_membership.notify_the_owner"),
            patch("liveblog.blogs.blogs.notify_members"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _tenant(self, level):
        tenant_id = (
            _db("tenants")
            .insert_one({"name": level, "subscription_level": level})
            .inserted_id
        )
        return tenant_id, self._user(tenant_id, "owner"), self._user(tenant_id, "other")

    def _user(self, tenant_id, name):
        username = "{}-{}".format(name, tenant_id)
        return (
            _db("users")
            .insert_one(
                {
                    "username": username,
                    "email": username + "@example.com",
                    "display_name": name,
                    "user_type": "administrator",
                    "tenant_id": tenant_id,
                    "is_active": True,
                    "is_enabled": True,
                    "needs_activation": False,
                }
            )
            .inserted_id
        )

    def _post(self, url, payload, user_id):
        return self.client.post(
            url, data=json.dumps(payload), headers=self._session_headers(user_id)
        )

    def _create_user(self, owner_id):
        return self._post(
            "/api/liveblog_users",
            {"username": "new-" + str(ObjectId()), "email": "new@example.com"},
            owner_id,
        )

    def _create_blog(self, owner_id, members=()):
        payload = {"title": "Blog", "members": [{"user": str(m)} for m in members]}
        return self._post("/api/blogs", payload, owner_id)

    def _patch_blog(self, blog_id, owner_id, members):
        headers = self._session_headers(owner_id)
        blog = json.loads(
            self.client.get("/api/blogs/" + blog_id, headers=headers).data
        )
        headers["If-Match"] = blog["_etag"]
        return self.client.patch(
            "/api/blogs/" + blog_id,
            data=json.dumps({"members": [{"user": str(m)} for m in members]}),
            headers=headers,
        )

    def _assert_refused(self, response):
        self.assertEqual(response.status_code, 403, response.data)
        self.assertIn(REFUSAL, response.get_data(as_text=True))

    def _assert_allows_everything(self, level):
        _, owner, other = self._tenant(level)
        self.assertEqual(self._create_user(owner).status_code, 201)

        blog_id = self._json(self._create_blog(owner, [other]), 201)["_id"]
        response = self._post("/api/request_membership", {"blog": blog_id}, other)
        self.assertEqual(response.status_code, 201, response.data)
        self._json(self._patch_blog(blog_id, owner, []), 200)
        self._json(self._patch_blog(blog_id, owner, [other]), 200)

    def test_plan_with_the_feature_on_keeps_user_management(self):
        self._assert_allows_everything("solo")

    def test_plan_without_the_key_keeps_user_management(self):
        self._assert_allows_everything("team")

    def test_network_keeps_user_management(self):
        self._assert_allows_everything(SUBSCRIPTION_LEVEL_NETWORK)

    def test_plan_with_the_feature_off_refuses_new_users(self):
        tenant_id, owner, _ = self._tenant(SUBSCRIPTION_LEVEL_AIRTIME_ONAIR)
        self._assert_refused(self._create_user(owner))
        self.assertEqual(_db("users").count_documents({"tenant_id": tenant_id}), 2)

    def test_plan_with_the_feature_off_refuses_members(self):
        _, owner, other = self._tenant(SUBSCRIPTION_LEVEL_AIRTIME_ONAIR)
        self._assert_refused(self._create_blog(owner, [other]))

        # A blog without members, and saves that do not add any, still work.
        blog_id = self._json(self._create_blog(owner), 201)["_id"]
        self._json(self._patch_blog(blog_id, owner, []), 200)
        self._json(self._patch_blog(blog_id, owner, [owner]), 200)
        self._assert_refused(self._patch_blog(blog_id, owner, [other]))
        self._assert_refused(
            self._post("/api/request_membership", {"blog": blog_id}, other)
        )
        blog = _db("blogs").find_one({"_id": ObjectId(blog_id)})
        self.assertEqual(blog["members"], [{"user": owner}])

    def test_internal_update_cannot_add_members_either(self):
        _, owner, other = self._tenant(SUBSCRIPTION_LEVEL_AIRTIME_ONAIR)
        blog_id = self._json(self._create_blog(owner), 201)["_id"]
        blog = _db("blogs").find_one({"_id": ObjectId(blog_id)})
        with self.app.test_request_context():
            self._as_user(owner)
            with self.assertRaisesRegex(SuperdeskApiError, REFUSAL):
                get_resource_service("blogs").on_update(
                    {"members": [{"user": other}]}, blog
                )

    def _as_user(self, user_id):
        flask.g.user = _db("users").find_one({"_id": user_id})
        flask.g.pop("tenant_cached", None)


class AirtimeAccountTest(ProvisioningTestCase):
    def test_provisioning_creates_the_user_with_the_feature_off(self):
        self.assertFalse(
            self.app.features._settings[SUBSCRIPTION_LEVEL_AIRTIME_ONAIR]["features"][
                "user_management"
            ]
        )
        _, _, tenant, user = self._provisioned()
        self.assertEqual(user["tenant_id"], tenant["_id"])

    def test_account_user_cannot_create_users(self):
        _, _, tenant, user = self._provisioned()
        with patch("superdesk.users.services.send_activate_account_email"):
            response = self.client.post(
                "/api/liveblog_users",
                data=json.dumps({"username": "colleague", "email": "c@example.com"}),
                headers=self._session_headers(user["_id"]),
            )
        self.assertEqual(response.status_code, 403, response.data)
        self.assertIn(REFUSAL, response.get_data(as_text=True))
        self.assertEqual(_db("users").count_documents({"tenant_id": tenant["_id"]}), 1)
