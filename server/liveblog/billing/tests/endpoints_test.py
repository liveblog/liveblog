import hashlib
import hmac
import json
import time
from unittest.mock import MagicMock, patch

from bson import ObjectId

from superdesk.utc import utcnow

from liveblog.syndication.producer import producers_blueprint
from liveblog.tests.base import TestCase

TOKEN_PAID = "token-paid"
TOKEN_UNPAID = "token-unpaid"
BAD_TOKEN = "not-a-token"
WEBHOOK_SECRET = "whsec_test_123"

PRICE = {
    "id": "price_team",
    "active": True,
    "unit_amount": 1000,
    "currency": "eur",
    "recurring": {"interval": "month", "interval_count": 1},
    "metadata": {},
    "product": {"name": "Team", "metadata": {"subscription_level": "team"}},
}


class BillingRoutesTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        if producers_blueprint.name not in self.app.blueprints:
            self.app.register_blueprint(producers_blueprint)
        config = patch.dict(
            self.app.config,
            {
                "STRIPE_BILLING_REQUIRED": True,
                "STRIPE_SECRET_KEY": "sk_test_123",
                "STRIPE_WEBHOOK_SECRET": WEBHOOK_SECRET,
                "STRIPE_PRICING_URL": "https://example.com/pricing",
            },
        )
        config.start()
        self.addCleanup(config.stop)
        self.client = self.app.test_client()

        terms = {
            "version": "2026-01-15",
            "source": "registration",
            "accepted_at": utcnow(),
        }
        self.paid_tenant, self.unpaid_tenant = ObjectId(), ObjectId()
        self.app.data.insert(
            "tenants",
            [
                {
                    "_id": self.paid_tenant,
                    "name": "Paid",
                    "subscription_level": "team",
                    "stripe_customer_id": "cus_paid",
                    "stripe_subscription_id": "sub_paid",
                    "stripe_subscription_status": "active",
                    "terms_acceptance": terms,
                },
                {
                    "_id": self.unpaid_tenant,
                    "name": "Unpaid",
                    "subscription_level": "solo",
                    "stripe_customer_id": "cus_unpaid",
                    "terms_acceptance": terms,
                },
            ],
        )
        paid_user, unpaid_user = ObjectId(), ObjectId()
        self.app.data.insert(
            "users",
            [
                self.user_doc(paid_user, "paid", self.paid_tenant),
                self.user_doc(unpaid_user, "unpaid", self.unpaid_tenant),
            ],
        )
        now = utcnow()
        self.app.data.insert(
            "auth",
            [
                {
                    "user": paid_user,
                    "token": TOKEN_PAID,
                    "_created": now,
                    "_updated": now,
                },
                {
                    "user": unpaid_user,
                    "token": TOKEN_UNPAID,
                    "_created": now,
                    "_updated": now,
                },
            ],
        )

    def user_doc(self, _id, username, tenant_id):
        return {
            "_id": _id,
            "username": username,
            "email": "{}@example.com".format(username),
            "user_type": "administrator",
            "tenant_id": tenant_id,
            "is_active": True,
            "is_enabled": True,
            "needs_activation": False,
        }

    async def request(self, method, url, token=None, body=None, headers=None):
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = token
        kwargs = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            return await self.client.open(url, method=method, **kwargs)

    async def json(self, response):
        return json.loads(await response.get_data())

    def stripe_patches(self):
        requestor = MagicMock()
        requestor.return_value.request.return_value = (
            MagicMock(body='{"client_secret": "cs_secret"}'),
            None,
        )
        return [
            patch("stripe.Price.retrieve", return_value=PRICE),
            patch(
                "stripe.checkout.Session.create",
                return_value=MagicMock(url="https://stripe.example.test/checkout"),
            ),
            patch(
                "stripe.billing_portal.Session.create",
                return_value=MagicMock(url="https://stripe.example.test/portal"),
            ),
            patch("stripe.api_requestor.APIRequestor", requestor),
            patch("stripe.Subscription.list", return_value=MagicMock(data=[])),
        ]

    def start(self, patches):
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    async def test_authenticated_routes_check_the_token(self):
        self.start(self.stripe_patches())
        routes = [
            ("GET", "/api/billing/status", None, "access_allowed", True),
            (
                "POST",
                "/api/billing/checkout",
                {"price_id": "price_team"},
                "url",
                "https://stripe.example.test/checkout",
            ),
            (
                "POST",
                "/api/billing/portal",
                {},
                "url",
                "https://stripe.example.test/portal",
            ),
            ("POST", "/api/billing/customer-session", {}, "client_secret", "cs_secret"),
        ]
        for method, url, body, key, expected in routes:
            for token in (None, BAD_TOKEN):
                response = await self.request(method, url, token, body)
                self.assertEqual(response.status_code, 401, (url, token))

            response = await self.request(method, url, TOKEN_PAID, body)
            self.assertEqual(response.status_code, 200, url)
            self.assertEqual((await self.json(response))[key], expected, url)

    async def test_session_cookie_does_not_authenticate(self):
        response = await self.request("GET", "/api/billing/status", TOKEN_PAID)
        self.assertEqual(response.status_code, 200)

        response = await self.request("GET", "/api/billing/status")
        self.assertEqual(response.status_code, 401)

    async def test_status_is_the_state_of_the_callers_tenant(self):
        with patch("stripe.Subscription.list", return_value=MagicMock(data=[])):
            paid = await self.request("GET", "/api/billing/status", TOKEN_PAID)
            unpaid = await self.request("GET", "/api/billing/status", TOKEN_UNPAID)

        self.assertEqual(paid.status_code, 200)
        self.assertTrue((await self.json(paid))["access_allowed"])
        self.assertEqual(unpaid.status_code, 200)
        unpaid_state = await self.json(unpaid)
        self.assertFalse(unpaid_state["access_allowed"])
        self.assertEqual(unpaid_state["redirect"], "pricing")

    async def test_public_routes_need_no_token(self):
        with patch("stripe.Price.retrieve", return_value=PRICE):
            response = await self.request(
                "GET", "/api/billing/plan-info?price_id=price_team"
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual((await self.json(response))["productName"], "Team")

        response = await self.request("GET", "/api/billing/plan-info")
        self.assertEqual(response.status_code, 400)

        response = await self.request("GET", "/api/billing/config")
        self.assertEqual(response.status_code, 200)
        self.assertTrue((await self.json(response))["billing_required"])

    async def test_webhook_authenticates_by_signature(self):
        payload = json.dumps(
            {"id": "evt_1", "type": "invoice.created", "data": {"object": {}}}
        )
        timestamp = int(time.time())
        signature = hmac.new(
            WEBHOOK_SECRET.encode(),
            "{}.{}".format(timestamp, payload).encode(),
            hashlib.sha256,
        ).hexdigest()

        async def post(signature_header, token=None):
            headers = {"Content-Type": "application/json"}
            if signature_header:
                headers["Stripe-Signature"] = signature_header
            if token:
                headers["Authorization"] = token
            async with self.app.app_context():
                return await self.client.post(
                    "/api/billing/webhook", data=payload, headers=headers
                )

        response = await post("t={},v1={}".format(timestamp, "0" * 64), TOKEN_PAID)
        self.assertEqual(response.status_code, 400)
        self.assertEqual((await self.json(response))["_error"], "Invalid signature")

        response = await post(None)
        self.assertEqual(response.status_code, 400)

        response = await post("t={},v1={}".format(timestamp, signature))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(await self.json(response), {"received": True})

    async def test_gate_blocks_writes_of_unpaid_tenant(self):
        for token in (None, BAD_TOKEN):
            response = await self.request("POST", "/api/producers", token, {})
            self.assertEqual(response.status_code, 401, token)

        response = await self.request("POST", "/api/producers", TOKEN_UNPAID, {})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            (await self.json(response))["_issues"]["billing_error"],
            "SUBSCRIPTION_REQUIRED",
        )

        # Past the gate, Eve validates the empty document.
        response = await self.request("POST", "/api/producers", TOKEN_PAID, {})
        self.assertEqual(response.status_code, 400)

        url = "/api/producers/{}/syndicate/{}".format(ObjectId(), ObjectId())
        response = await self.request("PATCH", url, TOKEN_UNPAID, {})
        self.assertEqual(response.status_code, 403)
        response = await self.request("PATCH", url, TOKEN_PAID, {})
        self.assertEqual(response.status_code, 422)

        response = await self.request("GET", "/api/producers", TOKEN_UNPAID)
        self.assertEqual(response.status_code, 200)

    async def test_gate_lets_exempt_routes_through(self):
        with patch(
            "stripe.billing_portal.Session.create",
            return_value=MagicMock(url="https://stripe.example.test/portal"),
        ):
            response = await self.request(
                "POST", "/api/billing/portal", TOKEN_UNPAID, {}
            )
        self.assertEqual(response.status_code, 200)
