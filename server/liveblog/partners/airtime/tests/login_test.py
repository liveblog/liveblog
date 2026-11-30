import datetime
import hashlib
import json
import uuid
from base64 import b64encode
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import flask
from bson import ObjectId
from superdesk import get_resource_service
from superdesk.utc import utcnow

from liveblog.partners.airtime import service

from .provisioning_test import PREFIX, TOKEN, ProvisioningTestCase, _db

LOGIN_URL = "/api/airtime_login"
GENERIC_401 = {"_status": "ERR", "_error": "This login link is invalid or has expired"}


def _basic(token):
    return "basic " + b64encode((token + ":").encode("ascii")).decode("ascii")


class LoginLinkTestCase(ProvisioningTestCase):
    def setUp(self):
        super().setUp()
        patcher = patch.dict(self.app.config, {"CLIENT_URL": "https://lb.example/"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _link(self, station_id="station-1"):
        return self.client.post(
            f"{PREFIX}/stations/{station_id}/login-link",
            headers={"Authorization": "Bearer " + TOKEN},
        )

    def _token(self, station_id="station-1"):
        link = self._json(self._link(station_id), 200)
        fragment = urlsplit(link["url"]).fragment
        return parse_qs(fragment.split("?", 1)[1])["token"][0]

    def _exchange(self, body, **kwargs):
        data = body if isinstance(body, (str, bytes)) else json.dumps(body)
        return self.client.post(LOGIN_URL, data=data, **kwargs)

    def _set_station_status(self, blog, status):
        _db("blogs").update_one(
            {"_id": blog["_id"]}, {"$set": {"airtime.status": status}}
        )

    def _assert_refused(self, response):
        self.assertEqual(response.status_code, 401, response.data)
        self.assertEqual(json.loads(response.data), GENERIC_401)


class CreateLoginLinkTest(LoginLinkTestCase):
    def test_link_for_active_station(self):
        station, blog, tenant, user = self._provisioned()
        before = utcnow()
        link = self._json(self._link(), 200)

        self.assertEqual(set(link), {"url", "expires_at"})
        prefix = "https://lb.example/#/airtime-login?token="
        self.assertTrue(link["url"].startswith(prefix), link["url"])
        token = link["url"][len(prefix) :]
        self.assertGreaterEqual(len(token), 40)

        expires_at = datetime.datetime.strptime(
            link["expires_at"], "%Y-%m-%dT%H:%M:%SZ"
        ).replace(tzinfo=datetime.timezone.utc)
        expected = before + datetime.timedelta(seconds=60)
        self.assertLessEqual(abs((expires_at - expected).total_seconds()), 2)

        stored = list(_db(service.LOGIN_TOKENS).find())
        self.assertEqual(len(stored), 1)
        self.assertEqual(
            stored[0]["_id"], hashlib.sha256(token.encode("utf-8")).hexdigest()
        )
        self.assertEqual(stored[0]["user"], user["_id"])
        self.assertEqual(stored[0]["blog"], blog["_id"])
        self.assertNotIn(token, json.dumps(stored, default=str))

    def test_every_call_gives_a_new_token(self):
        self._provisioned()
        self.assertNotEqual(self._token(), self._token())
        self.assertEqual(_db(service.LOGIN_TOKENS).count_documents({}), 2)

    def test_unknown_station(self):
        response = self._link("nope")
        self.assertEqual(
            self._json(response, 404)["error"]["code"], "station_not_found"
        )

    def test_inactive_stations_are_refused(self):
        _, blog, _, _ = self._provisioned()
        for status, code in (
            ("suspended", "station_suspended"),
            ("cancelled", "station_cancelled"),
        ):
            with self.subTest(status=status):
                self._set_station_status(blog, status)
                self.assertEqual(self._json(self._link(), 409)["error"]["code"], code)
        self.assertEqual(_db(service.LOGIN_TOKENS).count_documents({}), 0)

    def test_tokens_expire_through_a_ttl_index(self):
        indexes = _db(service.LOGIN_TOKENS).index_information()
        ttl = [index for index in indexes.values() if "expireAfterSeconds" in index]
        self.assertEqual(len(ttl), 1)
        self.assertEqual(ttl[0]["key"], [("expires_at", 1)])
        self.assertEqual(ttl[0]["expireAfterSeconds"], 0)


class ExchangeLoginTokenTest(LoginLinkTestCase):
    def test_exchange_opens_a_working_session(self):
        _, blog, _, user = self._provisioned()
        token = self._token()

        payload = self._json(self._exchange({"token": token}), 200)

        self.assertEqual(payload["blog_id"], str(blog["_id"]))
        self.assertEqual(payload["identity"]["_id"], str(user["_id"]))
        self.assertEqual(payload["identity"]["username"], user["username"])
        self.assertNotIn("password", payload["identity"])
        session = payload["session"]
        self.assertEqual(session["user"], str(user["_id"]))
        self.assertEqual(session["_links"]["self"]["href"], f"auth_db/{session['_id']}")

        auth_doc = _db("auth").find_one({"token": session["token"]})
        self.assertEqual(auth_doc["user"], user["_id"])
        self.assertEqual(auth_doc["username"], user["username"])
        self.assertNotIn("impersonated_by", auth_doc)

        # Test requests share `flask.g`; the next request must authenticate
        # from its own header, not from anything the exchange left behind.
        self.assertIsNone(flask.g.get("user"))
        self.assertIsNone(flask.g.get("auth"))

        unauthenticated = self.client.get(
            f"/api/blogs/{blog['_id']}", headers={"Authorization": _basic("nope")}
        )
        self.assertEqual(unauthenticated.status_code, 401)
        response = self.client.get(
            f"/api/blogs/{blog['_id']}",
            headers={"Authorization": _basic(session["token"])},
        )
        self.assertEqual(self._json(response, 200)["_id"], str(blog["_id"]))

    def test_token_is_single_use(self):
        self._provisioned()
        token = self._token()
        self._json(self._exchange({"token": token}), 200)
        self._assert_refused(self._exchange({"token": token}))
        self.assertEqual(_db(service.LOGIN_TOKENS).count_documents({}), 0)
        self.assertEqual(_db("auth").count_documents({}), 1)

    def test_expired_token_is_refused(self):
        self._provisioned()
        token = self._token()
        _db(service.LOGIN_TOKENS).update_many(
            {}, {"$set": {"expires_at": utcnow() - datetime.timedelta(seconds=1)}}
        )
        self._assert_refused(self._exchange({"token": token}))
        self.assertEqual(_db("auth").count_documents({}), 0)

    def test_station_suspended_after_link_creation(self):
        _, blog, _, _ = self._provisioned()
        token = self._token()
        self._set_station_status(blog, "suspended")

        self._assert_refused(self._exchange({"token": token}))
        self.assertEqual(_db("auth").count_documents({}), 0)
        # The refused token is burnt: resuming does not revive it.
        self._set_station_status(blog, "active")
        self._assert_refused(self._exchange({"token": token}))

    def test_disabled_or_inactive_user_is_refused(self):
        _, _, _, user = self._provisioned()
        for field, value in (
            ("is_enabled", False),
            ("is_active", False),
            ("needs_activation", True),
        ):
            with self.subTest(field=field):
                token = self._token()
                _db("users").update_one({"_id": user["_id"]}, {"$set": {field: value}})
                try:
                    self._assert_refused(self._exchange({"token": token}))
                finally:
                    _db("users").update_one(
                        {"_id": user["_id"]}, {"$set": {field: not value}}
                    )
        self.assertEqual(_db("auth").count_documents({}), 0)

    def test_malformed_requests_get_the_same_answer(self):
        self._provisioned()
        self._token()
        for body in (
            "",
            "not json",
            [],
            {},
            {"token": None},
            {"token": 42},
            {"token": ""},
        ):
            with self.subTest(body=body):
                self._assert_refused(self._exchange(body))
        self._assert_refused(self._exchange({"token": "unknown"}))
        self.assertEqual(_db(service.LOGIN_TOKENS).count_documents({}), 1)

    def test_cors_on_success_and_refusal(self):
        self._provisioned()
        origin = {"Origin": "https://lb.example"}

        preflight = self.client.open(
            LOGIN_URL,
            method="OPTIONS",
            headers=dict(origin, **{"Access-Control-Request-Method": "POST"}),
        )
        self.assertIn("Access-Control-Allow-Origin", preflight.headers)

        refused = self._exchange({"token": "unknown"}, headers=origin)
        self.assertEqual(refused.status_code, 401)
        self.assertIn("Access-Control-Allow-Origin", refused.headers)

        accepted = self._exchange({"token": self._token()}, headers=origin)
        self.assertEqual(accepted.status_code, 200)
        self.assertIn("Access-Control-Allow-Origin", accepted.headers)

    def test_billing_gate_does_not_intercept(self):
        self._provisioned()
        # A leftover session of a tenant without a subscription, sent along
        # with the exchange: the gate would refuse it if it looked.
        tenant_id = ObjectId(
            get_resource_service("tenants").post([{"name": "Unpaid"}])[0]
        )
        user_id = get_resource_service("users").post(
            [
                {
                    "username": "unpaid_" + uuid.uuid4().hex[:8],
                    "email": "unpaid_" + uuid.uuid4().hex[:8] + "@example.com",
                    "password": "securepass123",
                    "first_name": "Unpaid",
                    "last_name": "User",
                    "tenant_id": tenant_id,
                    "user_type": "administrator",
                }
            ]
        )[0]
        unpaid = "unpaid-session"
        self.app.data.insert(
            "auth", [{"user": ObjectId(user_id), "token": unpaid, "_updated": utcnow()}]
        )
        headers = {"Authorization": _basic(unpaid)}
        token = self._token()

        with patch.dict(self.app.config, {"STRIPE_BILLING_REQUIRED": True}):
            control = self.client.post("/api/no-such-resource", headers=headers)
            self.assertEqual(control.status_code, 403, control.data)
            response = self._exchange({"token": token}, headers=headers)
        self._json(response, 200)
