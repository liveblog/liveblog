import copy
import json
from base64 import b64encode
from unittest.mock import MagicMock, patch

import flask
import pymongo.errors
from bson import ObjectId
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError
from superdesk.tests import TestCase
from superdesk.utc import utcnow

import liveblog.advertisements as advertisements
import liveblog.client_modules as client_modules
import liveblog.theme_settings as theme_settings
import liveblog.themes as themes
from liveblog import (
    auth,
    billing,
    blogs,
    core,
    liveblog_users,
    marketplace,
    partners,
    syndication,
    tenants,
    users,
)
from liveblog.blogs import embeds
from liveblog.billing import service as billing_service
from liveblog.common import run_once
from liveblog.instance_settings.features_service import FeaturesService
from liveblog.partners.airtime import rate_limit, service
from liveblog.tenancy.registration import RegistrationService
from liveblog.users.reserved import allow_reserved_usernames
from settings import SUBSCRIPTION_LEVEL_AIRTIME_ONAIR

from .endpoints_test import FakeRedis

PREFIX = "/api/partners/airtime/v1"
TOKEN = "airtime-token-current"

BODY = {
    "account_id": "4711",
    "account_name": "Radio Example Ltd",
    "station_name": "Radio Example FM",
    "user": {
        "email": "lb-4711@airtime.example",
        "first_name": "Radio",
        "last_name": "Example",
    },
}

PLANS = {
    SUBSCRIPTION_LEVEL_AIRTIME_ONAIR: {
        "features": {"user_management": False},
        "limits": {"blogs": 0, "blog_members": 1},
    },
    "solo": {
        "features": {"user_management": True},
        "limits": {"blogs": 1, "blog_members": 1},
    },
}


def _body(**changes):
    body = copy.deepcopy(BODY)
    user = changes.pop("user", None)
    body.update(changes)
    if user:
        body["user"].update(user)
    return body


def _db(resource):
    return flask.current_app.data.get_mongo_collection(resource)


class ProvisioningTestCase(TestCase):
    @run_once
    def setup_test_case(self):
        self.app.config.update({"LIVEBLOG_DEBUG": True, "DEBUG": False})
        for lb_app in [
            core,
            tenants,
            users,
            liveblog_users,
            auth,
            billing,
            themes,
            theme_settings,
            blogs,
            advertisements,
            client_modules,
            syndication,
            marketplace,
            partners,
        ]:
            lb_app.init_app(self.app)

    def setUp(self):
        super().setUp()
        self.setup_test_case()
        self.app.init_indexes()
        self.client = self.app.test_client()

        features = FeaturesService(self.app, MagicMock())
        features._settings = copy.deepcopy(PLANS)
        for patcher in (
            patch.object(self.app, "features", features, create=True),
            patch.object(self.app, "blog_cache", MagicMock(), create=True),
            # Rendering the embed needs themes this test app does not have.
            patch("liveblog.blogs.blogs.publish_blog_embed_on_s3"),
            patch.object(rate_limit, "get_redis_client", return_value=FakeRedis()),
            patch.dict(self.app.config, {"AIRTIME_API_TOKENS": [TOKEN]}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        get_resource_service("themes").post(
            [{"name": "default", "tenant_id": None, "options": []}]
        )

    def _put(self, station_id="station-1", body=BODY):
        return self.client.put(
            f"{PREFIX}/stations/{station_id}",
            data=json.dumps(body),
            headers={"Authorization": "Bearer " + TOKEN},
        )

    def _get(self, station_id="station-1"):
        return self.client.get(
            f"{PREFIX}/stations/{station_id}",
            headers={"Authorization": "Bearer " + TOKEN},
        )

    def _json(self, response, status_code):
        self.assertEqual(response.status_code, status_code, response.data)
        return json.loads(response.data)

    def _counts(self):
        return {
            name: _db(name).count_documents({})
            for name in ("tenants", "users", "blogs")
        }

    def _session_headers(self, user_id):
        token = "session-" + str(ObjectId())
        self.app.data.insert(
            "auth", [{"user": user_id, "token": token, "_updated": utcnow()}]
        )
        return {
            "Authorization": "basic "
            + b64encode((token + ":").encode("ascii")).decode("ascii"),
            "Content-Type": "application/json",
        }

    def _provisioned(self, station_id="station-1", body=BODY):
        station = self._json(self._put(station_id, body), 201)
        blog = _db("blogs").find_one({"_id": ObjectId(station["blog_id"])})
        tenant = _db("tenants").find_one({"_id": blog["tenant_id"]})
        user = _db("users").find_one({"_id": tenant["owner_user_id"]})
        return station, blog, tenant, user


class ProvisionStationTest(ProvisioningTestCase):
    def test_creates_account_user_and_blog(self):
        with patch(
            "superdesk.users.services.send_activate_account_email"
        ) as email, patch.dict(
            self.app.config, {"STRIPE_SECRET_KEY": "sk_test_123"}
        ), patch.object(
            RegistrationService, "_create_stripe_customer"
        ) as stripe_customer:
            station, blog, tenant, user = self._provisioned(
                body=_body(user={"email": "LB-4711@Airtime.example"})
            )
        stripe_customer.assert_not_called()

        self.assertEqual(station["station_id"], "station-1")
        self.assertEqual(station["account_id"], "4711")
        self.assertEqual(station["status"], "active")
        self.assertEqual(station["notices"], [])
        self.assertIsNone(station["delete_after"])
        self.assertTrue(station["created_at"].endswith("Z"))

        self.assertEqual(tenant["name"], "Radio Example Ltd")
        self.assertEqual(tenant["subscription_level"], SUBSCRIPTION_LEVEL_AIRTIME_ONAIR)
        self.assertEqual(tenant["airtime_account_id"], "4711")
        self.assertEqual(tenant["billing_provider"], "airtime")
        self.assertNotIn("stripe_customer_id", tenant)
        self.assertNotIn("terms_acceptance", tenant)

        self.assertEqual(user["tenant_id"], tenant["_id"])
        self.assertEqual(user["username"], service.airtime_username("4711"))
        self.assertEqual(user["email"], "lb-4711@airtime.example")
        self.assertEqual((user["first_name"], user["last_name"]), ("Radio", "Example"))
        self.assertEqual(user["user_type"], "administrator")
        self.assertTrue(user["is_active"])
        self.assertTrue(user["is_enabled"])
        self.assertFalse(user["needs_activation"])
        self.assertTrue(user["password"].startswith("$2"))

        self.assertEqual(blog["title"], "Radio Example FM")
        self.assertEqual(blog["blog_status"], "open")
        self.assertEqual(blog["original_creator"], str(user["_id"]))
        self.assertEqual(
            blog["airtime"],
            {
                "station_id": "station-1",
                "account_id": "4711",
                "status": "active",
                "delete_after": None,
            },
        )

        # Nothing is sent to the generated address.
        email.assert_not_called()
        self.assertEqual(_db("reset_user_password").count_documents({}), 0)

        # The account user does not stay on the shared app context.
        self.assertNotIn("user", flask.g)
        self.assertNotIn("tenant_cached", flask.g)

    def test_restores_the_previous_request_user(self):
        flask.g.user = {"_id": "someone"}
        flask.g.tenant_cached = None
        self._json(self._put(), 201)
        self.assertEqual(flask.g.user, {"_id": "someone"})
        self.assertIsNone(flask.g.tenant_cached)

    def test_repeat_returns_current_state_and_creates_nothing(self):
        first = self._json(self._put(), 201)
        counts = self._counts()

        changed = _body(
            account_name="Renamed Ltd",
            station_name="Renamed FM",
            user={"first_name": "Other"},
        )
        second = self._json(self._put(body=changed), 200)

        self.assertEqual(second, first)
        self.assertEqual(self._counts(), counts)
        blog = _db("blogs").find_one({"_id": ObjectId(first["blog_id"])})
        self.assertEqual(blog["title"], "Radio Example FM")
        self.assertEqual(_db("tenants").find_one()["name"], "Radio Example Ltd")

    def test_second_station_of_the_account_reuses_tenant_and_user(self):
        _, first_blog, tenant, user = self._provisioned("station-1")
        # The plan allows no blogs: station blogs are not counted.
        second = self._json(self._put("station-2", _body(station_name="Two")), 201)

        second_blog = _db("blogs").find_one({"_id": ObjectId(second["blog_id"])})
        self.assertNotEqual(second_blog["_id"], first_blog["_id"])
        self.assertEqual(second_blog["tenant_id"], tenant["_id"])
        self.assertEqual(second_blog["original_creator"], str(user["_id"]))
        self.assertEqual(self._counts(), {"tenants": 1, "users": 1, "blogs": 2})

    def test_existing_account_keeps_its_user_for_another_email(self):
        _, _, tenant, user = self._provisioned("station-1")
        body = _body(user={"email": "someone-else@airtime.example"})

        station = self._json(self._put("station-2", body), 201)

        blog = _db("blogs").find_one({"_id": ObjectId(station["blog_id"])})
        self.assertEqual(blog["original_creator"], str(user["_id"]))
        self.assertEqual(self._counts()["users"], 1)

    def test_station_of_another_account(self):
        self._json(self._put(), 201)
        counts = self._counts()

        body = self._json(self._put(body=_body(account_id="9999")), 409)

        self.assertEqual(body["error"]["code"], "account_mismatch")
        self.assertEqual(self._counts(), counts)

    def test_email_of_another_tenant(self):
        tenant_id = get_resource_service("tenants").post([{"name": "Other"}])[0]
        get_resource_service("users").post(
            [
                {
                    "username": "other",
                    "email": "Lb-4711@airtime.example",
                    "password": "securepass123",
                    "tenant_id": tenant_id,
                    "needs_activation": False,
                }
            ]
        )
        counts = self._counts()

        body = self._json(self._put(), 409)

        self.assertEqual(body["error"]["code"], "email_in_use")
        self.assertEqual(self._counts(), counts)

    def test_email_of_a_user_without_tenant(self):
        get_resource_service("users").post(
            [
                {
                    "username": "admin",
                    "email": "lb-4711@airtime.example",
                    "password": "securepass123",
                    "needs_activation": False,
                }
            ]
        )
        body = self._json(self._put(), 409)
        self.assertEqual(body["error"]["code"], "email_in_use")

    def test_existing_account_ignores_the_payload_email(self):
        _, _, tenant, user = self._provisioned("station-1")
        get_resource_service("users").post(
            [
                {
                    "username": "taken",
                    "email": "taken@airtime.example",
                    "password": "securepass123",
                    "tenant_id": ObjectId(),
                    "needs_activation": False,
                }
            ]
        )
        body = _body(user={"email": "taken@airtime.example"})

        station = self._json(self._put("station-2", body), 201)

        blog = _db("blogs").find_one({"_id": ObjectId(station["blog_id"])})
        self.assertEqual(blog["tenant_id"], tenant["_id"])
        self.assertEqual(blog["original_creator"], str(user["_id"]))
        self.assertEqual(
            _db("users").find_one({"_id": user["_id"]})["email"], user["email"]
        )

    def test_provisioning_sends_no_email_and_fires_no_hook(self):
        with patch(
            "liveblog.blogs.blogs.TRIGGER_HOOK_URLS", ["https://hook.example"]
        ), patch("liveblog.blogs.blogs.trigger_hooks") as hooks, patch(
            "liveblog.blogs.blogs.send_email"
        ) as blog_email, patch(
            "superdesk.emails.send_email"
        ) as core_email:
            _, _, _, user = self._provisioned()
            self._json(self._put("station-2"), 201)
            hooks.assert_not_called()

            # Control: a blog that is not a station fires the hook.
            regular = get_resource_service("users").post(
                [
                    {
                        "username": "regular",
                        "email": "regular@example.com",
                        "password": "securepass123",
                        "tenant_id": user["tenant_id"],
                        "needs_activation": False,
                    }
                ]
            )[0]
            with self.app.test_request_context():
                flask.g.user = _db("users").find_one({"_id": regular})
                try:
                    with patch.object(
                        get_resource_service("blogs"), "_check_max_active"
                    ):
                        get_resource_service("blogs").post([{"title": "Regular"}])
                finally:
                    flask.g.pop("user", None)
                    flask.g.pop("tenant_cached", None)
            hooks.assert_called_once()

        blog_email.delay.assert_not_called()
        core_email.delay.assert_not_called()

    def test_retry_after_the_blog_failed(self):
        blogs_service = get_resource_service("blogs")
        with patch.object(
            blogs_service, "create", side_effect=RuntimeError("mongo went away")
        ), self.assertLogs("liveblog.partners.airtime.endpoints", "ERROR"):
            self._json(self._put(), 500)
        self.assertEqual(self._counts(), {"tenants": 1, "users": 1, "blogs": 0})

        station = self._json(self._put(), 201)

        self.assertEqual(self._counts(), {"tenants": 1, "users": 1, "blogs": 1})
        blog = _db("blogs").find_one({"_id": ObjectId(station["blog_id"])})
        self.assertEqual(blog["tenant_id"], _db("tenants").find_one()["_id"])

    def test_retry_after_the_account_was_left_unmarked(self):
        with patch.object(
            service, "_mark_account", side_effect=RuntimeError("mongo went away")
        ), self.assertLogs("liveblog.partners.airtime.endpoints", "ERROR"):
            self._json(self._put(), 500)
        tenant = _db("tenants").find_one()
        self.assertNotIn("airtime_account_id", tenant)

        self._json(self._put(), 201)

        self.assertEqual(self._counts(), {"tenants": 1, "users": 1, "blogs": 1})
        tenant = _db("tenants").find_one()
        self.assertEqual(tenant["airtime_account_id"], "4711")
        self.assertEqual(tenant["billing_provider"], "airtime")

    def test_username_held_by_another_tenant_is_a_server_error(self):
        # Only users that predate the reserved prefix can be in this state.
        tenant_id = get_resource_service("tenants").post([{"name": "Solo"}])[0]
        with allow_reserved_usernames():
            get_resource_service("users").post(
                [
                    {
                        "username": service.airtime_username("4711"),
                        "email": "solo@example.com",
                        "password": "securepass123",
                        "tenant_id": tenant_id,
                        "needs_activation": False,
                    }
                ]
            )
        with self.assertLogs("liveblog.partners.airtime.endpoints", "ERROR"):
            body = self._json(self._put(), 500)
        self.assertEqual(body["error"]["code"], "server_error")
        self.assertNotIn("airtime_account_id", _db("tenants").find_one())

    def test_concurrent_creation_of_the_same_station(self):
        self._json(self._put(), 201)
        counts = self._counts()
        real_find = service.find_station_blog
        calls = []

        def find_late(station_id):
            # The first lookup runs before the other call's blog exists.
            calls.append(station_id)
            return None if len(calls) == 1 else real_find(station_id)

        with patch.object(service, "find_station_blog", side_effect=find_late):
            self._json(self._put(), 200)
            self._json(self._put(body=_body(account_id="9999")), 409)

        self.assertEqual(self._counts(), counts)

    def test_concurrent_creation_of_the_same_account(self):
        self._json(self._put("station-1"), 201)
        real_find = service._find_account
        calls = []

        def find_late(account_id):
            calls.append(account_id)
            return None if len(calls) == 1 else real_find(account_id)

        with patch.object(service, "_find_account", side_effect=find_late):
            self._json(self._put("station-2"), 201)

        self.assertEqual(self._counts(), {"tenants": 1, "users": 1, "blogs": 2})

    def test_concurrent_registration_of_the_same_account(self):
        self._json(self._put("station-1"), 201)
        real_find_email = service._find_user_by_email
        calls = []

        def find_email_late(email):
            # The other call creates the user right after this lookup, so
            # registering fails on the taken username.
            calls.append(email)
            return None if len(calls) == 1 else real_find_email(email)

        real_find_account = service._find_account
        account_calls = []

        def find_account_late(account_id):
            account_calls.append(account_id)
            return None if len(account_calls) == 1 else real_find_account(account_id)

        register = RegistrationService.register_new_user
        with patch.object(
            service, "_find_account", side_effect=find_account_late
        ), patch.object(
            service, "_find_user_by_email", side_effect=find_email_late
        ), patch.object(
            RegistrationService,
            "register_new_user",
            autospec=True,
            side_effect=register,
        ) as registered:
            self._json(self._put("station-2"), 201)

        registered.assert_called_once()
        self.assertEqual(self._counts(), {"tenants": 1, "users": 1, "blogs": 2})

    def test_ids_that_look_like_other_types_are_kept_as_strings(self):
        station_id = str(ObjectId())
        account_id = "2026-11-27"
        station = self._json(self._put(station_id, _body(account_id=account_id)), 201)
        self.assertEqual(station["station_id"], station_id)
        self.assertEqual(station["account_id"], account_id)
        self._json(self._put(station_id, _body(account_id=account_id)), 200)
        self.assertEqual(self._json(self._get(station_id), 200), station)

    def test_cancelled_station_goes_through_the_restore_hook(self):
        self._json(self._put(), 201)
        _db("blogs").update_one({}, {"$set": {"airtime.status": "cancelled"}})

        with patch.object(
            service, "restore_cancelled_station", side_effect=lambda blog: blog
        ) as restore:
            self._json(self._put(), 200)

        restore.assert_called_once()


class GetStationTest(ProvisioningTestCase):
    def test_returns_the_station(self):
        created = self._json(self._put(), 201)
        self.assertEqual(self._json(self._get(), 200), created)

    def test_unknown_station(self):
        body = self._json(self._get("nope"), 404)
        self.assertEqual(body["error"]["code"], "station_not_found")


class UsernameTest(TestCase):
    def test_is_deterministic_safe_and_unique(self):
        name = service.airtime_username("Radio/Example 1")
        self.assertEqual(name, service.airtime_username("Radio/Example 1"))
        self.assertRegex(name, r"^airtime-[a-z0-9_.-]+$")
        self.assertNotEqual(name, service.airtime_username("radio_example_1"))
        self.assertNotEqual(name, service.airtime_username("RADIO/EXAMPLE 1"))
        self.assertLessEqual(len(service.airtime_username("x" * 500)), 60)


class UniqueIndexTest(ProvisioningTestCase):
    def test_station_id_is_unique(self):
        _db("blogs").insert_one({"title": "a", "airtime": {"station_id": "s"}})
        _db("blogs").insert_many([{"title": "plain"}, {"title": "plain too"}])
        with self.assertRaises(pymongo.errors.DuplicateKeyError):
            _db("blogs").insert_one({"title": "b", "airtime": {"station_id": "s"}})

    def test_account_id_is_unique(self):
        _db("tenants").insert_one({"name": "a", "airtime_account_id": "4711"})
        _db("tenants").insert_many([{"name": "plain"}, {"name": "plain too"}])
        with self.assertRaises(pymongo.errors.DuplicateKeyError):
            _db("tenants").insert_one({"name": "b", "airtime_account_id": "4711"})


class BlogLimitTest(ProvisioningTestCase):
    def _as_account_user(self, tenant, user):
        flask.g.user = user
        flask.g.pop("tenant_cached", None)
        self.addCleanup(flask.g.pop, "user", None)
        self.addCleanup(flask.g.pop, "tenant_cached", None)

    def _post_blog(self, title):
        return get_resource_service("blogs").post([{"title": title}])[0]

    def test_editor_cannot_add_blogs_to_an_airtime_account(self):
        _, _, tenant, user = self._provisioned()
        with self.app.test_request_context():
            self._as_account_user(tenant, user)
            with self.assertRaises(SuperdeskApiError) as error:
                self._post_blog("Mine")
        self.assertEqual(error.exception.status_code, 403)

    def test_station_blogs_do_not_count_for_other_blogs(self):
        _, blog, tenant, user = self._provisioned()
        # Same tenant on a plan that allows one blog.
        _db("tenants").update_one(
            {"_id": tenant["_id"]}, {"$set": {"subscription_level": "solo"}}
        )
        with self.app.test_request_context():
            self._as_account_user(tenant, user)
            self._post_blog("First own blog")
            with self.assertRaises(SuperdeskApiError):
                self._post_blog("Second own blog")

    def test_reopening_a_station_blog_skips_the_limit(self):
        _, blog, tenant, user = self._provisioned()
        _db("blogs").update_one(
            {"_id": blog["_id"]}, {"$set": {"blog_status": "closed"}}
        )
        with self.app.test_request_context():
            self._as_account_user(tenant, user)
            blogs_service = get_resource_service("blogs")
            blogs_service.patch(blog["_id"], {"blog_status": "open"})
            self.assertEqual(
                blogs_service.find_one(req=None, _id=blog["_id"])["blog_status"], "open"
            )

    def test_reopening_another_blog_still_checks_the_limit(self):
        _, blog, tenant, user = self._provisioned()
        plain_id = (
            _db("blogs")
            .insert_one(
                {
                    "title": "Plain",
                    "blog_status": "closed",
                    "tenant_id": tenant["_id"],
                    "start_date": utcnow(),
                }
            )
            .inserted_id
        )
        with self.app.test_request_context():
            self._as_account_user(tenant, user)
            with self.assertRaises(SuperdeskApiError):
                get_resource_service("blogs").patch(plain_id, {"blog_status": "open"})

    def test_replace_keeps_the_station_state(self):
        _, blog, tenant, user = self._provisioned()
        document = {k: v for k, v in blog.items() if k != "airtime"}
        document["title"] = "Replaced"
        with self.app.test_request_context():
            self._as_account_user(tenant, user)
            get_resource_service("blogs").replace(blog["_id"], document, blog)
        replaced = _db("blogs").find_one({"_id": blog["_id"]})
        self.assertEqual(replaced["title"], "Replaced")
        self.assertEqual(replaced["airtime"], blog["airtime"])


class StationStateIsReadonlyTest(ProvisioningTestCase):
    def setUp(self):
        super().setUp()
        tenant_id = get_resource_service("tenants").post(
            [{"name": "Team", "subscription_level": "team"}]
        )[0]
        self.app.features._settings["team"] = {"features": {}, "limits": {"blogs": 5}}
        user_id = get_resource_service("users").post(
            [
                {
                    "username": "editor",
                    "email": "editor@example.com",
                    "password": "securepass123",
                    "tenant_id": tenant_id,
                    "user_type": "administrator",
                    "needs_activation": False,
                }
            ]
        )[0]
        self.headers = self._session_headers(user_id)
        self.addCleanup(flask.g.pop, "user", None)
        self.addCleanup(flask.g.pop, "tenant_cached", None)

    def _airtime(self, **changes):
        state = {"station_id": "s", "account_id": "a", "status": "active"}
        state.update(changes)
        return state

    def test_clients_cannot_set_or_change_it(self):
        response = self.client.post(
            "/api/blogs",
            data=json.dumps({"title": "Mine", "airtime": self._airtime()}),
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("airtime", response.get_data(as_text=True))
        self.assertEqual(_db("blogs").count_documents({}), 0)

        created = self._json(
            self.client.post(
                "/api/blogs", data=json.dumps({"title": "Mine"}), headers=self.headers
            ),
            201,
        )
        # Written by the partner API only.
        _db("blogs").update_one(
            {"_id": ObjectId(created["_id"])}, {"$set": {"airtime": self._airtime()}}
        )
        blog = _db("blogs").find_one({"_id": ObjectId(created["_id"])})

        def patch_blog(updates):
            headers = dict(self.headers, **{"If-Match": blog["_etag"]})
            return self.client.patch(
                f"/api/blogs/{created['_id']}",
                data=json.dumps(updates),
                headers=headers,
            )

        for airtime in (self._airtime(status="suspended"), None):
            with self.subTest(airtime=airtime):
                response = patch_blog({"airtime": airtime})
                self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            _db("blogs").find_one({"_id": blog["_id"]})["airtime"], self._airtime()
        )

        response = patch_blog({"title": "Renamed", "airtime": self._airtime()})
        self.assertEqual(response.status_code, 200, response.data)


class PublicReadsTest(ProvisioningTestCase):
    def setUp(self):
        super().setUp()
        _, self.blog, _, self.user = self._provisioned()
        # Through the service so Elastic, which the marketplace list reads,
        # sees the flags too.
        get_resource_service("blogs").system_update(
            self.blog["_id"],
            {"market_enabled": True, "syndication_enabled": True},
            self.blog,
        )
        self.blog_id = str(self.blog["_id"])
        self.addCleanup(flask.g.pop, "user", None)
        self.addCleanup(flask.g.pop, "tenant_cached", None)

    def test_public_blog_endpoint_hides_the_station_state(self):
        body = self._json(self.client.get(f"/api/client_blogs/{self.blog_id}"), 200)
        self.assertEqual(body["title"], "Radio Example FM")
        self.assertNotIn("airtime", body)

    def test_marketplace_listing_hides_the_station_state(self):
        body = self._json(self.client.get("/api/marketed/blogs"), 200)
        self.assertEqual([item["_id"] for item in body["_items"]], [self.blog_id])
        self.assertNotIn("airtime", body["_items"][0])

    def test_syndication_endpoints_hide_the_station_state(self):
        _db("consumers").insert_one({"name": "Consumer", "api_key": "consumer-key"})
        headers = {"Authorization": "consumer-key"}

        listing = self._json(
            self.client.get("/api/syndication/blogs", headers=headers), 200
        )
        item = self._json(
            self.client.get(f"/api/syndication/blogs/{self.blog_id}", headers=headers),
            200,
        )

        self.assertEqual([blog["_id"] for blog in listing["_items"]], [self.blog_id])
        self.assertNotIn("airtime", listing["_items"][0])
        self.assertNotIn("airtime", item)

    def test_service_reads_behind_embeds_and_syndication_hide_it(self):
        for resource in ("client_blogs", "syndication_blogs", "marketplace_blogs"):
            with self.subTest(resource=resource):
                blog = get_resource_service(resource).find_one(
                    req=None, _id=self.blog["_id"]
                )
                self.assertEqual(blog["title"], "Radio Example FM")
                self.assertNotIn("airtime", blog)

    def test_embed_renders_without_the_station_state(self):
        with self.app.test_request_context(), patch.object(
            embeds, "_embed", return_value="html"
        ) as render:
            embeds.embed(self.blog_id)
        rendered_blog = render.call_args[0][0]
        self.assertEqual(rendered_blog["title"], "Radio Example FM")
        self.assertNotIn("airtime", rendered_blog)

    def test_editor_endpoint_keeps_it(self):
        headers = self._session_headers(self.user["_id"])
        body = self._json(
            self.client.get(f"/api/blogs/{self.blog_id}", headers=headers), 200
        )
        self.assertEqual(body["airtime"]["station_id"], "station-1")


class PartnerBilledAccountTest(ProvisioningTestCase):
    def setUp(self):
        super().setUp()
        config = patch.dict(
            self.app.config,
            {"STRIPE_BILLING_REQUIRED": True, "STRIPE_SECRET_KEY": "sk_test_123"},
        )
        config.start()
        self.addCleanup(config.stop)
        _, self.blog, self.tenant, self.user = self._provisioned()
        self.headers = self._session_headers(self.user["_id"])

    def test_billing_state_allows_access_without_stripe(self):
        with patch.object(billing_service, "stripe") as stripe:
            state = billing_service.get_billing_state(self.tenant)
        self.assertTrue(state["access_allowed"])
        self.assertIsNone(state["redirect"])
        self.assertEqual(stripe.mock_calls, [])

    def test_gate_lets_the_account_write(self):
        response = self.client.patch(
            f"/api/no-such-resource/{self.blog['_id']}",
            data=json.dumps({"title": "x"}),
            headers=self.headers,
        )
        self.assertNotIn("SUBSCRIPTION_REQUIRED", response.get_data(as_text=True))
        self.assertEqual(response.status_code, 404)

    def test_status_does_not_touch_stripe(self):
        with patch.object(
            billing_service, "sync_subscription_from_stripe"
        ) as sync, patch.object(billing_service, "ensure_stripe_customer") as ensure:
            response = self.client.get("/api/billing/status", headers=self.headers)

        body = self._json(response, 200)
        self.assertFalse(body["billing_required"])
        self.assertTrue(body["access_allowed"])
        self.assertIsNone(body["redirect"])
        sync.assert_not_called()
        ensure.assert_not_called()
        self.assertNotIn("stripe_customer_id", _db("tenants").find_one())

    def test_checkout_portal_and_customer_session_are_refused(self):
        for url, body in (
            ("/api/billing/checkout", {"price_id": "price_1"}),
            ("/api/billing/portal", {}),
            ("/api/billing/customer-session", {}),
        ):
            with self.subTest(url=url), patch.object(
                billing_service, "ensure_stripe_customer"
            ) as ensure:
                response = self.client.post(
                    url, data=json.dumps(body), headers=self.headers
                )
                self.assertEqual(response.status_code, 403, response.data)
                self.assertIn("provider", response.get_data(as_text=True))
                ensure.assert_not_called()
        self.assertNotIn("stripe_customer_id", _db("tenants").find_one())

    def test_password_reset_answers_like_an_unknown_email(self):
        def reset(email):
            return self.client.post(
                "/api/reset_user_password",
                data=json.dumps({"email": email}),
                headers={"Content-Type": "application/json"},
            )

        with patch("apps.auth.db.reset_password.send_reset_password_email") as email:
            refused = reset(self.user["email"])
            unknown = reset("nobody@example.com")

        self.assertEqual(refused.status_code, unknown.status_code)
        self.assertEqual(json.loads(refused.data), json.loads(unknown.data))
        email.assert_not_called()
        self.assertEqual(_db("reset_user_password").count_documents({}), 0)

    def test_password_reset_still_works_for_other_accounts(self):
        result = RegistrationService().register_new_user(
            {
                "username": "regular",
                "email": "regular@example.com",
                "password": "securepass123",
                "first_name": "Regular",
                "last_name": "User",
                "needs_activation": False,
            },
            create_stripe_customer=False,
        )
        self.assertTrue(result["tenant_id"])
        with patch("apps.auth.db.reset_password.send_reset_password_email") as email:
            response = self.client.post(
                "/api/reset_user_password",
                data=json.dumps({"email": "regular@example.com"}),
                headers={"Content-Type": "application/json"},
            )
        self.assertEqual(response.status_code, 201, response.data)
        email.assert_called_once()


class ReservedUsernameTest(ProvisioningTestCase):
    def _user(self, username, **fields):
        return dict(
            {
                "username": username,
                "email": username.lower() + "@example.com",
                "password": "securepass123",
                "tenant_id": ObjectId(),
                "needs_activation": False,
            },
            **fields,
        )

    def test_users_service_refuses_the_prefix(self):
        for username in (
            "airtime-x",
            "Airtime-4711-abc",
            service.airtime_username("4711"),
        ):
            with self.subTest(username=username), self.assertRaises(
                SuperdeskApiError
            ) as error:
                get_resource_service("users").post([self._user(username)])
            self.assertEqual(error.exception.status_code, 400)
            self.assertIn("reserved", error.exception.message)
        self.assertEqual(_db("users").count_documents({}), 0)

    def test_rename_to_the_prefix_is_refused(self):
        user_id = get_resource_service("users").post([self._user("plain")])[0]
        with self.assertRaises(SuperdeskApiError):
            get_resource_service("users").patch(user_id, {"username": "airtime-plain"})
        get_resource_service("users").patch(user_id, {"first_name": "Still plain"})

    def test_tenant_users_service_refuses_the_prefix(self):
        _, _, tenant, user = self._provisioned()
        # The account's plan refuses new users before the prefix check runs.
        self.app.features._settings[SUBSCRIPTION_LEVEL_AIRTIME_ONAIR]["features"][
            "user_management"
        ] = True
        with self.app.test_request_context():
            flask.g.user = user
            try:
                with self.assertRaises(SuperdeskApiError) as error:
                    get_resource_service("liveblog_users").post(
                        [self._user("airtime-invited", tenant_id=tenant["_id"])]
                    )
            finally:
                flask.g.pop("user", None)
                flask.g.pop("tenant_cached", None)
        self.assertEqual(error.exception.status_code, 400)

    def test_squatting_is_refused_so_provisioning_still_works(self):
        with self.assertRaises(SuperdeskApiError):
            RegistrationService().register_new_user(
                self._user(service.airtime_username("4711"), tenant_id=None)
            )
        self.assertEqual(self._counts(), {"tenants": 0, "users": 0, "blogs": 0})

        _, _, _, user = self._provisioned()
        self.assertEqual(user["username"], service.airtime_username("4711"))
