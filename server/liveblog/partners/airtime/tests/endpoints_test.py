import copy
import hashlib
import json
import uuid
from unittest.mock import patch

import redis
from bson import ObjectId
from superdesk import get_resource_service
from superdesk.default_settings import celery_queue as instance_prefix
from superdesk.errors import SuperdeskApiError
from superdesk.tests import TestCase
from superdesk.utc import utcnow

from liveblog import auth, billing, partners, tenants, users
from liveblog.common import run_once
from liveblog.partners.airtime import rate_limit, service
from liveblog.partners.airtime.errors import PartnerApiError, STATION_NOT_FOUND

PREFIX = "/api/partners/airtime/v1"
STATION_URL = PREFIX + "/stations/station-1"
TOKEN = "airtime-token-current"
NEXT_TOKEN = "airtime-token-next"

VALID_BODY = {
    "account_id": "4711",
    "account_name": "Radio Example Ltd",
    "station_name": "Radio Example FM",
    "user": {
        "email": "lb-4711@airtime.example",
        "first_name": "Radio",
        "last_name": "Example",
    },
}

# Inside a window: the next window starts 45 seconds later.
FROZEN_NOW = 1_000_000_020 + 15.5

_DROP = object()

STATION = {"station_id": "station-1"}
REAL_GET_REDIS_CLIENT = rate_limit.get_redis_client
REAL_OPERATIONS = {
    name: getattr(service, name)
    for name in (
        "provision_station",
        "get_station",
        "cancel_station",
        "suspend_station",
        "resume_station",
        "create_login_link",
    )
}


class FakeRedis:
    """Enough of a Redis client for the rate limit pipeline."""

    def __init__(self):
        self.counts = {}

    def pipeline(self):
        return self

    def incr(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        self._result = self.counts[key]

    def expire(self, key, seconds):
        pass

    def execute(self):
        return [self._result, True]


def _body(**changes):
    body = copy.deepcopy(VALID_BODY)
    for path, value in changes.items():
        target = body
        *parents, field = path.split("__")
        for parent in parents:
            target = target[parent]
        if value is _DROP:
            del target[field]
        else:
            target[field] = value
    return body


class AirtimeApiTestCase(TestCase):
    @run_once
    def setup_test_case(self):
        for lb_app in [tenants, users, auth, billing, partners]:
            lb_app.init_app(self.app)

    def setUp(self):
        super().setUp()
        self.setup_test_case()
        self.client = self.app.test_client()

        redis_client = patch.object(
            rate_limit, "get_redis_client", return_value=FakeRedis()
        )
        redis_client.start()
        self.addCleanup(redis_client.stop)

        # Operations answer as if built, so a 2xx proves the call got through.
        operations = patch.multiple(
            service,
            provision_station=lambda station_id, payload: (STATION, True),
            get_station=lambda station_id: STATION,
            suspend_station=lambda station_id: STATION,
        )
        operations.start()
        self.addCleanup(operations.stop)

        config = patch.dict(
            self.app.config,
            {"AIRTIME_API_TOKENS": [TOKEN, NEXT_TOKEN], "AIRTIME_API_RATE_LIMIT": 60},
        )
        config.start()
        self.addCleanup(config.stop)

    def _call(
        self, method, url=STATION_URL, token=TOKEN, body=None, data=None, headers=None
    ):
        request_headers = {"Content-Type": "application/json"}
        if token is not None:
            request_headers["Authorization"] = "Bearer " + token
        request_headers.update(headers or {})
        if body is not None:
            data = json.dumps(body)
        return self.client.open(url, method=method, data=data, headers=request_headers)

    def _assert_error(self, response, status_code, code):
        self.assertEqual(response.status_code, status_code, response.data)
        self.assertEqual(response.mimetype, "application/json")
        body = json.loads(response.data)
        self.assertEqual(set(body), {"error"})
        self.assertEqual(set(body["error"]), {"code", "message"})
        self.assertEqual(body["error"]["code"], code)
        self.assertTrue(body["error"]["message"])
        return body

    # Auth

    def test_missing_token_is_refused(self):
        self._assert_error(self._call("GET", token=None), 401, "unauthorized")

    def test_wrong_token_is_refused(self):
        self._assert_error(
            self._call("GET", token="not-the-token"), 401, "unauthorized"
        )

    def test_empty_or_other_scheme_tokens_are_refused(self):
        for value in [
            "Bearer",
            "Bearer ",
            "Bearer    ",
            "Token " + TOKEN,
            "Basic " + TOKEN,
            TOKEN,
        ]:
            with self.subTest(value=value):
                response = self._call(
                    "GET", token=None, headers={"Authorization": value}
                )
                self._assert_error(response, 401, "unauthorized")

    def test_non_ascii_token_is_refused(self):
        self._assert_error(self._call("GET", token="tokén"), 401, "unauthorized")

    def test_bearer_scheme_is_case_insensitive(self):
        response = self._call(
            "GET", token=None, headers={"Authorization": "bearer " + TOKEN}
        )
        self.assertEqual(response.status_code, 200)

    def test_both_rotated_tokens_work(self):
        for token in (TOKEN, NEXT_TOKEN):
            with self.subTest(token=token):
                self.assertEqual(self._call("GET", token=token).status_code, 200)

    def test_empty_setting_refuses_every_call(self):
        for tokens in ([], [""], None):
            with self.subTest(tokens=tokens), patch.dict(
                self.app.config, {"AIRTIME_API_TOKENS": tokens}
            ):
                self._assert_error(self._call("GET"), 401, "unauthorized")
                self._assert_error(self._call("GET", token=""), 401, "unauthorized")

    def test_missing_setting_refuses_every_call(self):
        del self.app.config["AIRTIME_API_TOKENS"]
        self._assert_error(self._call("GET"), 401, "unauthorized")

    # Routes

    def test_every_operation_reaches_its_stub(self):
        calls = [
            ("PUT", STATION_URL, VALID_BODY),
            ("GET", STATION_URL, None),
            ("DELETE", STATION_URL, None),
            ("POST", STATION_URL + "/suspend", None),
            ("POST", STATION_URL + "/resume", None),
            ("POST", STATION_URL + "/login-link", None),
        ]
        with patch.multiple(service, **REAL_OPERATIONS):
            for method, url, body in calls:
                with self.subTest(method=method, url=url), self.assertLogs(
                    "liveblog.partners.airtime.endpoints", "ERROR"
                ) as logs:
                    response = self._call(method, url=url, body=body)
                self._assert_error(response, 500, "server_error")
                self.assertIs(logs.records[0].exc_info[0], NotImplementedError)

    def test_provision_passes_station_and_payload_to_the_service(self):
        station = {"station_id": "station-1"}
        with patch(
            "liveblog.partners.airtime.service.provision_station",
            return_value=(station, True),
        ) as provision:
            response = self._call("PUT", body=VALID_BODY)

        provision.assert_called_once_with("station-1", VALID_BODY)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(json.loads(response.data), station)

        with patch(
            "liveblog.partners.airtime.service.provision_station",
            return_value=(station, False),
        ):
            self.assertEqual(self._call("PUT", body=VALID_BODY).status_code, 200)

    # Validation

    def test_invalid_provision_requests_are_refused(self):
        cases = {
            "null body": None,
            "list body": [VALID_BODY],
            "string body": "station",
            "number body": 4711,
            "missing account_id": _body(account_id=_DROP),
            "missing account_name": _body(account_name=_DROP),
            "missing station_name": _body(station_name=_DROP),
            "missing user": _body(user=_DROP),
            "empty account_id": _body(account_id=""),
            "empty account_name": _body(account_name=""),
            "empty station_name": _body(station_name=""),
            "int account_id": _body(account_id=4711),
            "bool station_name": _body(station_name=True),
            "null account_name": _body(account_name=None),
            "unknown top-level field": _body(plan="solo"),
            "user not an object": _body(user="lb-4711@airtime.example"),
            "user null": _body(user=None),
            "missing user.email": _body(user__email=_DROP),
            "missing user.first_name": _body(user__first_name=_DROP),
            "missing user.last_name": _body(user__last_name=_DROP),
            "empty user.first_name": _body(user__first_name=""),
            "int user.last_name": _body(user__last_name=1),
            "unknown user field": _body(user__password="secret"),
            "bad email": _body(user__email="lb-4711"),
            "email without domain dot": _body(user__email="lb-4711@airtime"),
        }
        for name, body in cases.items():
            with self.subTest(name):
                response = self._call("PUT", data=json.dumps(body))
                self._assert_error(response, 400, "invalid_request")

    def test_malformed_or_missing_json_is_refused(self):
        for data in ["{not json", "", "{'account_id': 1}"]:
            with self.subTest(data=data):
                self._assert_error(self._call("PUT", data=data), 400, "invalid_request")

    def test_body_without_json_content_type_is_still_parsed(self):
        response = self._call(
            "PUT", body=VALID_BODY, headers={"Content-Type": "text/plain"}
        )
        self.assertEqual(response.status_code, 201, response.data)

    # Error shapes

    def test_unknown_route_under_prefix(self):
        for token in (TOKEN, None):
            for url in (
                PREFIX,
                PREFIX + "/",
                PREFIX + "/nope",
                STATION_URL + "/nope",
                # An empty station_id never matches a route.
                PREFIX + "/stations/",
                PREFIX + "/stations//suspend",
            ):
                with self.subTest(url=url, token=token):
                    self._assert_error(
                        self._call("GET", url=url, token=token), 404, "invalid_request"
                    )

    def test_routing_errors_outside_the_prefix_keep_their_handler(self):
        for url in ("/api/partners/airtime/v10/stations/x", "/api/no-such-resource"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 404)
                self.assertIn("_status", json.loads(response.data))

    def test_wrong_method(self):
        response = self._call("GET", url=STATION_URL + "/suspend")
        self._assert_error(response, 405, "invalid_request")
        self.assertEqual(response.headers.get("Allow"), "OPTIONS, POST")

        self._assert_error(self._call("POST"), 405, "invalid_request")

    def test_no_cors_headers(self):
        origin = {"Origin": "https://evil.example"}
        responses = [
            self._call("GET", headers=origin),
            self._call("GET", token=None, headers=origin),
            self._call("GET", url=PREFIX + "/nope", headers=origin),
            self._call("GET", url=STATION_URL + "/suspend", headers=origin),
        ]
        for response in responses:
            cors = [
                name
                for name in response.headers.keys()
                if name.lower().startswith("access-control-")
            ]
            self.assertEqual(cors, [], response.data)

    def test_unhandled_exception_is_a_logged_server_error(self):
        with patch(
            "liveblog.partners.airtime.service.get_station",
            side_effect=RuntimeError("database exploded"),
        ), self.assertLogs("liveblog.partners.airtime.endpoints", "ERROR") as logs:
            response = self._call("GET")

        body = self._assert_error(response, 500, "server_error")
        self.assertNotIn("exploded", body["error"]["message"])
        self.assertIsNotNone(logs.records[0].exc_info)
        self.assertNotIn(TOKEN, "\n".join(logs.output))

    def test_superdesk_api_errors_use_the_contract_shape(self):
        cases = [
            (SuperdeskApiError.badRequestError("Bad thing"), 400, "invalid_request"),
            (SuperdeskApiError.forbiddenError("Nope"), 403, "unauthorized"),
            (SuperdeskApiError.internalError("Broken"), 500, "server_error"),
            (SuperdeskApiError.notFoundError(), 404, "invalid_request"),
            (SuperdeskApiError(status_code=409), 409, "invalid_request"),
        ]
        for error, status_code, code in cases:
            with self.subTest(code=code), patch(
                "liveblog.partners.airtime.service.get_station", side_effect=error
            ):
                self._assert_error(self._call("GET"), status_code, code)

    def test_partner_errors_are_answered_as_raised(self):
        error = PartnerApiError(404, STATION_NOT_FOUND, "Station not found")
        with patch("liveblog.partners.airtime.service.get_station", side_effect=error):
            body = self._assert_error(self._call("GET"), 404, STATION_NOT_FOUND)
        self.assertEqual(body["error"]["message"], "Station not found")

    # Rate limit

    def test_rate_limit_per_token_and_window(self):
        with patch.dict(self.app.config, {"AIRTIME_API_RATE_LIMIT": 3}), patch.object(
            rate_limit, "_now", return_value=FROZEN_NOW
        ) as now:
            for _ in range(3):
                self.assertEqual(self._call("GET").status_code, 200)

            response = self._call("GET")
            self._assert_error(response, 429, "rate_limited")
            self.assertEqual(response.headers["Retry-After"], "45")

            # Counted per token.
            self.assertEqual(self._call("GET", token=NEXT_TOKEN).status_code, 200)
            self._assert_error(self._call("GET", token="wrong"), 401, "unauthorized")

            now.return_value = FROZEN_NOW + 45
            self.assertEqual(self._call("GET").status_code, 200)

    def test_rate_limit_default(self):
        del self.app.config["AIRTIME_API_RATE_LIMIT"]
        with patch.object(rate_limit, "_now", return_value=FROZEN_NOW):
            for _ in range(60):
                self.assertEqual(self._call("GET").status_code, 200)
            self._assert_error(self._call("GET"), 429, "rate_limited")

    def test_rate_limit_counts_in_redis_with_expiry(self):
        client = redis.StrictRedis.from_url(self.app.config["REDIS_URL"])
        token = "airtime-test-" + uuid.uuid4().hex
        window = int(FROZEN_NOW // 60)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        key = instance_prefix(f"airtime-rate:{token_hash}:{window}")
        self.addCleanup(client.delete, key)

        with patch.object(
            rate_limit, "get_redis_client", return_value=client
        ), patch.object(rate_limit, "_now", return_value=FROZEN_NOW), patch.dict(
            self.app.config, {"AIRTIME_API_RATE_LIMIT": 2}
        ):
            self.assertIsNone(rate_limit.check_rate_limit(token))
            self.assertIsNone(rate_limit.check_rate_limit(token))
            self.assertEqual(rate_limit.check_rate_limit(token), 45)

        self.assertEqual(int(client.get(key)), 3)
        self.assertTrue(0 < client.ttl(key) <= 45)
        self.assertEqual(client.keys("*" + token + "*"), [])

    def test_redis_client_is_created_once_from_redis_url(self):
        get_client = REAL_GET_REDIS_CLIENT
        self.app.extensions.pop("airtime_rate_limit_redis", None)
        self.addCleanup(self.app.extensions.pop, "airtime_rate_limit_redis", None)

        client = get_client()
        self.assertIs(get_client(), client)
        self.assertTrue(client.ping())

    # Billing gate

    def test_billing_gate_does_not_intercept(self):
        # A session whose token equals the partner token, owned by a tenant
        # without a subscription: the gate would refuse it if it looked.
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
        self.app.data.insert(
            "auth", [{"user": ObjectId(user_id), "token": TOKEN, "_updated": utcnow()}]
        )

        with patch.dict(self.app.config, {"STRIPE_BILLING_REQUIRED": True}):
            control = self._call("POST", url="/api/no-such-resource", body={})
            self.assertEqual(control.status_code, 403, control.data)

            self.assertEqual(self._call("PUT", body=VALID_BODY).status_code, 201)
            response = self._call("POST", url=STATION_URL + "/suspend")
            self.assertEqual(response.status_code, 200)
