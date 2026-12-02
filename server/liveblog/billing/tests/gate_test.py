import datetime
import json
import uuid
from base64 import b64encode
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import flask
import stripe
from bson import ObjectId

from superdesk.errors import SuperdeskApiError
from liveblog.tests.base import TestCase as SuperdeskTestCase
from superdesk import get_resource_service
from superdesk.utc import utcnow

from liveblog import auth, items, tenants, users
from liveblog.billing import _check_billing_gate
from liveblog.billing.endpoints import _checkout_success_url
from liveblog.common import run_once
from liveblog.items.items import drag_and_drop_blueprint
from liveblog.tenancy.registration import RegistrationService


class BillingGateUnitTest(IsolatedAsyncioTestCase):
    async def test_blocks_mutating_request_for_unpaid_tenant(self):
        app = flask.Flask(__name__)
        app.config["STRIPE_BILLING_REQUIRED"] = True

        async with app.test_request_context("/api/archive", method="POST"):
            flask.g.user = {"tenant_id": ObjectId()}

            with patch("liveblog.tenancy.get_tenant") as mock_get_tenant, patch(
                "liveblog.billing.service.get_billing_state"
            ) as mock_get_billing_state:
                mock_get_tenant.return_value = {"_id": ObjectId()}
                mock_get_billing_state.return_value = {
                    "access_allowed": False,
                    "redirect": "pricing",
                    "status": "canceled",
                }

                with self.assertRaises(SuperdeskApiError) as context:
                    _check_billing_gate()

        self.assertEqual(context.exception.status_code, 403)

    async def test_exempt_routes_are_not_blocked(self):
        app = flask.Flask(__name__)
        app.config["STRIPE_BILLING_REQUIRED"] = True

        async with app.test_request_context("/api/register", method="POST"):
            flask.g.user = {"tenant_id": ObjectId()}

            with patch("liveblog.tenancy.get_tenant") as mock_get_tenant:
                _check_billing_gate()

        mock_get_tenant.assert_not_called()


class BillingIntegrationTestCase(SuperdeskTestCase):
    VALID_PNG_DATA_URL = (
        "data:image/png;base64,"
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ"
        "+wP9KobjigAAAABJRU5ErkJggg=="
    )

    @run_once
    def setup_test_case(self):
        self.app.config.update({"LIVEBLOG_DEBUG": True, "DEBUG": False})

        for lb_app in [tenants, users, auth, items]:
            lb_app.init_app(self.app)

        if "drag_and_drop" not in self.app.blueprints:
            self.app.register_blueprint(drag_and_drop_blueprint)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.setup_test_case()
        # The test app is shared by the whole run, so the billing settings are
        # put back after each test.
        billing_config = patch.dict(
            self.app.config,
            {
                "STRIPE_BILLING_REQUIRED": True,
                "STRIPE_SECRET_KEY": "sk_test_123",
                "STRIPE_PRICING_URL": "https://example.com/pricing",
            },
        )
        billing_config.start()
        self.addCleanup(billing_config.stop)
        self.client = self.app.test_client()

    async def request(self, method, url, **kwargs):
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            return await self.client.open(url, method=method, **kwargs)

    def _create_auth_headers(self, user_id):
        token = "test-token-" + str(ObjectId())
        self.app.data.insert(
            "auth", [{"user": user_id, "token": token, "_updated": utcnow()}]
        )
        return {
            "Authorization": "basic "
            + b64encode((token + ":").encode("ascii")).decode("ascii"),
            "Content-Type": "application/json",
        }

    def _create_user_with_tenant(self, tenant_updates=None):
        tenant_doc = {"name": "Billing Tenant"}
        if tenant_updates:
            tenant_doc.update(tenant_updates)

        tenant_id = ObjectId(get_resource_service("tenants").post([tenant_doc])[0])
        user_id = ObjectId(
            get_resource_service("users").post(
                [
                    {
                        "username": "billing_" + uuid.uuid4().hex[:8],
                        "email": "billing_" + uuid.uuid4().hex[:8] + "@example.com",
                        "password": "securepass123",
                        "first_name": "Billing",
                        "last_name": "User",
                        "tenant_id": tenant_id,
                        "user_type": "administrator",
                    }
                ]
            )[0]
        )
        return tenant_id, user_id

    async def test_non_eve_write_is_blocked_when_billing_access_is_denied(self):
        tenant_id, user_id = self._create_user_with_tenant()
        headers = self._create_auth_headers(user_id)

        response = await self.request(
            "POST",
            "/api/archive/draganddrop/",
            data=json.dumps(
                {
                    "image_url": self.VALID_PNG_DATA_URL,
                    "mimetype": "image/png",
                }
            ),
            headers=headers,
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("SUBSCRIPTION_REQUIRED", await response.get_data(as_text=True))

        tenant = get_resource_service("tenants").find_one(req=None, _id=tenant_id)
        self.assertIsNone(tenant.get("stripe_customer_id"))

    async def test_non_eve_write_is_allowed_for_active_subscription(self):
        tenant_id, user_id = self._create_user_with_tenant(
            {
                "stripe_customer_id": "cus_active_123",
                "stripe_subscription_id": "sub_active_123",
                "stripe_subscription_status": "active",
            }
        )
        headers = self._create_auth_headers(user_id)

        response = await self.request(
            "POST",
            "/api/archive/draganddrop/",
            data=json.dumps(
                {
                    "image_url": self.VALID_PNG_DATA_URL,
                    "mimetype": "image/png",
                }
            ),
            headers=headers,
        )

        self.assertEqual(response.status_code, 201)
        tenant = get_resource_service("tenants").find_one(req=None, _id=tenant_id)
        self.assertEqual(tenant.get("stripe_subscription_status"), "active")

    async def test_billing_endpoint_creates_missing_stripe_customer_lazily(self):
        registration_service = RegistrationService()
        unique_id = uuid.uuid4().hex[:8]
        registration_data = {
            "username": f"lazybilling_{unique_id}",
            "email": f"lazybilling_{unique_id}@example.com",
            "password": "securepass123",
            "first_name": "Lazy",
            "last_name": "Billing",
        }

        with patch.object(
            registration_service, "_get_stripe_key", return_value="sk_test_registration"
        ), patch.object(
            registration_service, "_create_stripe_customer", return_value=None
        ):
            result = registration_service.register_new_user(registration_data)

        tenant = get_resource_service("tenants").find_one(
            req=None, _id=result["tenant_id"]
        )
        self.assertIsNone(tenant.get("stripe_customer_id"))

        headers = self._create_auth_headers(ObjectId(result["user_id"]))

        with patch("liveblog.billing.service.stripe") as mock_service_stripe, patch(
            "liveblog.billing.endpoints.stripe"
        ) as mock_endpoint_stripe:
            mock_service_stripe.Customer.create.return_value = type(
                "Customer", (), {"id": "cus_lazy_123"}
            )()
            mock_endpoint_stripe.billing_portal.Session.create.return_value = type(
                "PortalSession", (), {"url": "https://stripe.example.test/portal"}
            )()

            response = await self.request(
                "POST",
                "/api/billing/portal",
                data=json.dumps({"return_url": "https://app.example.test"}),
                headers=headers,
            )

        self.assertEqual(response.status_code, 200)
        tenant = get_resource_service("tenants").find_one(
            req=None, _id=result["tenant_id"]
        )
        self.assertEqual(tenant.get("stripe_customer_id"), "cus_lazy_123")

    def _create_expired_go_tenant_user(self, tenant_updates=None):
        updates = {
            "subscription_level": "liveblog-go",
            "plan_expires_at": utcnow() - datetime.timedelta(days=1),
            "plan_price_id": "price_old",
            "terms_acceptance": {
                "version": "2026-01-15",
                "source": "registration",
                "accepted_at": utcnow(),
            },
        }
        updates.update(tenant_updates or {})
        return self._create_user_with_tenant(updates)

    async def test_status_returns_resolved_extend_price(self):
        _, user_id = self._create_expired_go_tenant_user()
        headers = self._create_auth_headers(user_id)

        with patch(
            "liveblog.billing.service.resolve_extend_price_id",
            return_value="price_new",
        ) as mock_resolve:
            response = await self.request("GET", "/api/billing/status", headers=headers)

        self.assertEqual(response.status_code, 200)
        data = json.loads(await response.get_data(as_text=True))
        self.assertEqual(data["redirect"], "extend")
        self.assertEqual(data["checkout_price_id"], "price_new")
        mock_resolve.assert_called_once_with("price_old")

    async def test_status_redirects_to_pricing_when_no_extend_price(self):
        _, user_id = self._create_expired_go_tenant_user()
        headers = self._create_auth_headers(user_id)

        with patch(
            "liveblog.billing.service.resolve_extend_price_id", return_value=None
        ):
            response = await self.request("GET", "/api/billing/status", headers=headers)

        self.assertEqual(response.status_code, 200)
        data = json.loads(await response.get_data(as_text=True))
        self.assertEqual(data["redirect"], "pricing")
        self.assertNotIn("checkout_price_id", data)

    async def test_status_keeps_extend_with_stored_price_when_stripe_fails(self):
        _, user_id = self._create_expired_go_tenant_user()
        headers = self._create_auth_headers(user_id)

        with patch(
            "liveblog.billing.service.resolve_extend_price_id",
            side_effect=stripe.error.RateLimitError("Too many requests"),
        ):
            response = await self.request("GET", "/api/billing/status", headers=headers)

        self.assertEqual(response.status_code, 200)
        data = json.loads(await response.get_data(as_text=True))
        self.assertEqual(data["redirect"], "extend")
        self.assertEqual(data["checkout_price_id"], "price_old")

    async def test_checkout_rejects_archived_price(self):
        _, user_id = self._create_expired_go_tenant_user(
            {"stripe_customer_id": "cus_go_123"}
        )
        headers = self._create_auth_headers(user_id)

        with patch("stripe.Price.retrieve") as mock_retrieve, patch(
            "stripe.checkout.Session.create"
        ) as mock_session_create:
            mock_retrieve.return_value = {
                "id": "price_old",
                "active": False,
                "product": {
                    "metadata": {
                        "subscription_level": "liveblog-go",
                        "plan_duration_days": "3",
                    }
                },
            }
            response = await self.request(
                "POST",
                "/api/billing/checkout",
                data=json.dumps({"price_id": "price_old"}),
                headers=headers,
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("no longer available", await response.get_data(as_text=True))
        mock_session_create.assert_not_called()

    async def test_checkout_rejects_tenant_without_terms_acceptance(self):
        tenant_id, user_id = self._create_expired_go_tenant_user(
            {"terms_acceptance": None}
        )
        headers = self._create_auth_headers(user_id)

        with patch("liveblog.billing.service.stripe") as mock_service_stripe, patch(
            "liveblog.billing.endpoints.stripe"
        ) as mock_endpoint_stripe:
            response = await self.request(
                "POST",
                "/api/billing/checkout",
                data=json.dumps({"price_id": "price_old"}),
                headers=headers,
            )

        self.assertEqual(response.status_code, 403)
        self.assertIn("Terms of Use", await response.get_data(as_text=True))
        mock_service_stripe.Customer.create.assert_not_called()
        mock_endpoint_stripe.Price.retrieve.assert_not_called()
        mock_endpoint_stripe.checkout.Session.create.assert_not_called()
        tenant = get_resource_service("tenants").find_one(req=None, _id=tenant_id)
        self.assertIsNone(tenant.get("stripe_customer_id"))

    async def test_checkout_creates_session_for_tenant_with_terms_acceptance(self):
        _, user_id = self._create_expired_go_tenant_user(
            {"stripe_customer_id": "cus_go_123"}
        )
        headers = self._create_auth_headers(user_id)

        # The URLs asserted below are built from the Host, which the test client
        # takes from SERVER_NAME (set from SUPERDESK_URL in settings.py).
        with patch.dict(self.app.config, {"SERVER_NAME": "localhost"}), patch(
            "stripe.Price.retrieve"
        ) as mock_retrieve, patch(
            "stripe.checkout.Session.create"
        ) as mock_session_create:
            mock_retrieve.return_value = {
                "id": "price_new",
                "active": True,
                "product": {
                    "metadata": {
                        "subscription_level": "liveblog-go",
                        "plan_duration_days": "3",
                    }
                },
            }
            mock_session_create.return_value = type(
                "CheckoutSession", (), {"url": "https://stripe.example.test/checkout"}
            )()
            response = await self.request(
                "POST",
                "/api/billing/checkout",
                data=json.dumps({"price_id": "price_new"}),
                headers=headers,
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            json.loads(await response.get_data(as_text=True))["url"],
            "https://stripe.example.test/checkout",
        )
        mock_session_create.assert_called_once()
        session_params = mock_session_create.call_args.kwargs
        self.assertEqual(
            session_params["success_url"],
            "http://localhost/?checkout=success&session_id={CHECKOUT_SESSION_ID}",
        )
        self.assertEqual(session_params["cancel_url"], "http://localhost/")

    async def test_config_has_no_conversions_without_google_ads_tag(self):
        with patch.dict(self.app.config, {"GOOGLE_ADS_TAG_ID": ""}):
            response = await self.request("GET", "/api/billing/config")

        data = json.loads(await response.get_data(as_text=True))
        self.assertEqual(data["conversions"], {})

    async def test_config_returns_google_ads_conversions(self):
        with patch.dict(
            self.app.config,
            {
                "GOOGLE_ADS_TAG_ID": "AW-123",
                "GOOGLE_ADS_SIGNUP_LABEL": "signup",
                "GOOGLE_ADS_PURCHASE_LABEL": "purchase",
            },
        ):
            response = await self.request("GET", "/api/billing/config")

        data = json.loads(await response.get_data(as_text=True))
        self.assertEqual(
            data["conversions"],
            {
                "google_ads": {
                    "tag_id": "AW-123",
                    "signup_label": "signup",
                    "purchase_label": "purchase",
                }
            },
        )

    async def test_customer_session_rejects_tenant_without_terms_acceptance(self):
        _, user_id = self._create_expired_go_tenant_user({"terms_acceptance": None})
        headers = self._create_auth_headers(user_id)

        with patch("liveblog.billing.service.stripe") as mock_service_stripe, patch(
            "liveblog.billing.endpoints.stripe"
        ) as mock_endpoint_stripe:
            response = await self.request(
                "POST", "/api/billing/customer-session", data="{}", headers=headers
            )

        self.assertEqual(response.status_code, 403)
        self.assertIn("Terms of Use", await response.get_data(as_text=True))
        mock_service_stripe.Customer.create.assert_not_called()
        mock_endpoint_stripe.api_requestor.APIRequestor.assert_not_called()


class CheckoutSuccessUrlTest(TestCase):
    def test_keeps_existing_query_and_fragment(self):
        self.assertEqual(
            _checkout_success_url("https://app.example.com/?lang=de#/liveblog"),
            "https://app.example.com/?lang=de"
            "&checkout=success&session_id={CHECKOUT_SESSION_ID}#/liveblog",
        )
