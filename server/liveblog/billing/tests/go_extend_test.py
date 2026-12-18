"""
Tests for extending a LiveBlog Go plan before it ends: idempotent fulfilment,
the expiry warning in /billing/status, and the expiry reminder email.
"""
import datetime
import json
import uuid
from base64 import b64encode
from unittest.mock import MagicMock, patch

import stripe
from bson import ObjectId

from superdesk import get_resource_service
from superdesk.celery_app import celery
from superdesk.tests import TestCase as SuperdeskTestCase
from superdesk.utc import utcnow

from liveblog import auth, billing, tenants, users
from liveblog.billing import service
from liveblog.billing.tasks import send_go_expiry_reminders
from liveblog.common import run_once
from settings import CELERY_BEAT_SCHEDULE

GO_DAYS = 3
HOUR = datetime.timedelta(hours=1)


class GoTestCase(SuperdeskTestCase):
    @run_once
    def setup_test_case(self):
        self.app.config.update({"LIVEBLOG_DEBUG": True, "DEBUG": False})
        for lb_app in [tenants, users, auth, billing]:
            lb_app.init_app(self.app)

    def setUp(self):
        super().setUp()
        self.setup_test_case()
        # The test app is shared by the whole run, so the settings are put back
        # after each test.
        config = patch.dict(
            self.app.config,
            {
                "STRIPE_BILLING_REQUIRED": True,
                "STRIPE_SECRET_KEY": "sk_test_123",
                "STRIPE_WEBHOOK_SECRET": "whsec_test_123",
            },
        )
        config.start()
        self.addCleanup(config.stop)
        self.client = self.app.test_client()

    def _create_tenant(self, **fields):
        doc = {"name": "Go Tenant"}
        doc.update(fields)
        return ObjectId(get_resource_service("tenants").post([doc])[0])

    def _get_tenant(self, tenant_id):
        return get_resource_service("tenants").find_one(req=None, _id=tenant_id)

    def _create_user(self, tenant_id):
        user_id = ObjectId(
            get_resource_service("users").post(
                [
                    {
                        "username": "go_" + uuid.uuid4().hex[:8],
                        "email": "go_" + uuid.uuid4().hex[:8] + "@example.com",
                        "password": "securepass123",
                        "first_name": "Go",
                        "last_name": "Owner",
                        "tenant_id": tenant_id,
                        "user_type": "administrator",
                    }
                ]
            )[0]
        )
        get_resource_service("tenants").system_update(
            tenant_id, {"owner_user_id": user_id}, self._get_tenant(tenant_id)
        )
        return user_id

    def _go_user(self, expires_in, **fields):
        tenant_fields = {
            "subscription_level": "liveblog-go",
            "plan_expires_at": utcnow() + expires_in,
            "plan_price_id": "price_old",
            "terms_acceptance": {
                "version": "2026-01-15",
                "source": "registration",
                "accepted_at": utcnow(),
            },
        }
        tenant_fields.update(fields)
        tenant_id = self._create_tenant(**tenant_fields)
        return tenant_id, self._create_user(tenant_id)

    def _auth_headers(self, user_id):
        token = "test-token-" + str(ObjectId())
        self.app.data.insert(
            "auth", [{"user": user_id, "token": token, "_updated": utcnow()}]
        )
        return {
            "Authorization": "basic "
            + b64encode((token + ":").encode("ascii")).decode("ascii"),
            "Content-Type": "application/json",
        }


class GoFulfilmentTest(GoTestCase):
    def setUp(self):
        super().setUp()
        self.customer_id = "cus_" + uuid.uuid4().hex[:8]

    def _event(self, session_id):
        return {
            "id": "evt_" + session_id,
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": session_id,
                    "mode": "payment",
                    "customer": self.customer_id,
                },
            },
        }

    def _post(self, session_id):
        event = self._event(session_id)
        expanded = {
            "id": session_id,
            "line_items": {
                "data": [
                    {
                        "price": {
                            "id": "price_go",
                            "product": {
                                "metadata": {
                                    "subscription_level": "liveblog-go",
                                    "plan_duration_days": str(GO_DAYS),
                                },
                            },
                        },
                    }
                ],
            },
        }
        with patch.object(
            stripe.Webhook, "construct_event", return_value=event
        ), patch.object(stripe.checkout.Session, "retrieve", return_value=expanded):
            response = self.client.post(
                "/api/billing/webhook",
                data=json.dumps(event),
                headers={"Stripe-Signature": "t=1,v1=test"},
            )
        self.assertEqual(response.status_code, 200)

    def test_same_session_delivered_twice_moves_the_expiry_once(self):
        tenant_id = self._create_tenant(stripe_customer_id=self.customer_id)

        self._post("cs_once")
        first = self._get_tenant(tenant_id)
        self._post("cs_once")
        second = self._get_tenant(tenant_id)

        self.assertEqual(second["plan_expires_at"], first["plan_expires_at"])
        self.assertEqual(second["fulfilled_checkout_sessions"], ["cs_once"])
        self.assertEqual(second["subscription_level"], "liveblog-go")
        self.assertEqual(second["plan_price_id"], "price_go")

    def test_two_sessions_stack(self):
        tenant_id = self._create_tenant(stripe_customer_id=self.customer_id)

        self._post("cs_first")
        first = self._get_tenant(tenant_id)["plan_expires_at"]
        self._post("cs_second")
        tenant = self._get_tenant(tenant_id)

        self.assertLess(
            abs(first - (utcnow() + datetime.timedelta(days=GO_DAYS))),
            datetime.timedelta(minutes=1),
        )
        self.assertEqual(
            tenant["plan_expires_at"], first + datetime.timedelta(days=GO_DAYS)
        )
        self.assertEqual(
            tenant["fulfilled_checkout_sessions"], ["cs_first", "cs_second"]
        )

    def test_extend_while_active_adds_to_the_current_expiry(self):
        tenant_id = self._create_tenant(
            stripe_customer_id=self.customer_id,
            subscription_level="liveblog-go",
            plan_expires_at=utcnow() + 12 * HOUR,
        )
        current = self._get_tenant(tenant_id)["plan_expires_at"]

        self._post("cs_extend")

        self.assertEqual(
            self._get_tenant(tenant_id)["plan_expires_at"],
            current + datetime.timedelta(days=GO_DAYS),
        )

    def test_extend_after_expiry_counts_from_now(self):
        tenant_id = self._create_tenant(
            stripe_customer_id=self.customer_id,
            subscription_level="liveblog-go",
            plan_expires_at=utcnow() - datetime.timedelta(days=2),
        )

        self._post("cs_late")

        self.assertLess(
            abs(
                self._get_tenant(tenant_id)["plan_expires_at"]
                - (utcnow() + datetime.timedelta(days=GO_DAYS))
            ),
            datetime.timedelta(minutes=1),
        )

    def test_subscriber_paying_for_go_keeps_the_subscription_level(self):
        tenant_id = self._create_tenant(
            stripe_customer_id=self.customer_id,
            stripe_subscription_id="sub_active",
            stripe_subscription_status="active",
            subscription_level="liveblog-solo",
            plan_price_id="price_solo",
        )

        with self.assertLogs("liveblog.billing.service", level="WARNING"):
            self._post("cs_subscriber")

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["subscription_level"], "liveblog-solo")
        self.assertEqual(tenant["plan_price_id"], "price_solo")
        self.assertEqual(tenant["fulfilled_checkout_sessions"], ["cs_subscriber"])
        self.assertLess(
            abs(
                tenant["plan_expires_at"]
                - (utcnow() + datetime.timedelta(days=GO_DAYS))
            ),
            datetime.timedelta(minutes=1),
        )

    def test_retries_when_another_session_changes_the_expiry_first(self):
        tenant_id = self._create_tenant(
            subscription_level="liveblog-go",
            plan_expires_at=utcnow() + 12 * HOUR,
        )
        start = self._get_tenant(tenant_id)["plan_expires_at"]
        tenants_service = get_resource_service("tenants")
        find_and_modify = tenants_service.find_and_modify
        calls = []

        def concurrent_session_wins_first(**kwargs):
            if not calls:
                find_and_modify(
                    query={"_id": tenant_id},
                    update={
                        "$set": {
                            "plan_expires_at": start + datetime.timedelta(days=GO_DAYS)
                        },
                        "$push": {"fulfilled_checkout_sessions": "cs_other"},
                    },
                )
            calls.append(kwargs)
            return find_and_modify(**kwargs)

        with patch.object(
            tenants_service,
            "find_and_modify",
            side_effect=concurrent_session_wins_first,
        ):
            fulfilled = service.fulfil_time_limited_plan(
                tenant_id, "cs_mine", "liveblog-go", "price_go", GO_DAYS
            )

        self.assertTrue(fulfilled)
        self.assertEqual(len(calls), 2)
        tenant = self._get_tenant(tenant_id)
        self.assertEqual(
            tenant["plan_expires_at"], start + datetime.timedelta(days=2 * GO_DAYS)
        )
        self.assertEqual(tenant["fulfilled_checkout_sessions"], ["cs_other", "cs_mine"])

    def test_answers_error_when_the_expiry_keeps_changing(self):
        tenant_id = self._create_tenant(stripe_customer_id=self.customer_id)
        tenants_service = get_resource_service("tenants")

        with patch.object(tenants_service, "find_and_modify", return_value=None):
            event = self._event("cs_busy")
            with patch.object(
                stripe.Webhook, "construct_event", return_value=event
            ), patch.object(
                stripe.checkout.Session,
                "retrieve",
                return_value={
                    "id": "cs_busy",
                    "line_items": {
                        "data": [
                            {
                                "price": {
                                    "id": "price_go",
                                    "product": {
                                        "metadata": {
                                            "subscription_level": "liveblog-go",
                                            "plan_duration_days": str(GO_DAYS),
                                        },
                                    },
                                },
                            }
                        ],
                    },
                },
            ):
                response = self.client.post(
                    "/api/billing/webhook",
                    data=json.dumps(event),
                    headers={"Stripe-Signature": "t=1,v1=test"},
                )

        self.assertEqual(response.status_code, 500)
        self.assertIsNone(self._get_tenant(tenant_id).get("plan_expires_at"))


class GoExtendEndpointsTest(GoTestCase):
    def _status(self, user_id):
        response = self.client.get(
            "/api/billing/status", headers=self._auth_headers(user_id)
        )
        self.assertEqual(response.status_code, 200)
        return json.loads(response.get_data(as_text=True))

    def test_status_warns_inside_the_window_with_an_extend_price(self):
        _, user_id = self._go_user(18 * HOUR)

        with patch(
            "liveblog.billing.service.resolve_extend_price_id",
            return_value="price_new",
        ) as mock_resolve:
            data = self._status(user_id)

        self.assertTrue(data["access_allowed"])
        self.assertTrue(data["expires_soon"])
        self.assertEqual(data["checkout_price_id"], "price_new")
        self.assertIsNotNone(data["plan_expires_at"])
        mock_resolve.assert_called_once_with("price_old")

    def test_status_offers_stored_price_when_stripe_fails_inside_the_window(self):
        _, user_id = self._go_user(18 * HOUR)

        with patch(
            "liveblog.billing.service.resolve_extend_price_id",
            side_effect=stripe.error.RateLimitError("Too many requests"),
        ):
            data = self._status(user_id)

        self.assertTrue(data["expires_soon"])
        self.assertEqual(data["checkout_price_id"], "price_old")

    def test_status_outside_the_window_skips_the_extend_price_lookup(self):
        """Only the extend-price lookup is skipped: the subscription sync
        still lists the customer's subscriptions on every status call."""
        _, user_id = self._go_user(
            datetime.timedelta(days=2), stripe_customer_id="cus_go_window"
        )

        with patch(
            "stripe.Subscription.list", return_value=MagicMock(data=[])
        ) as mock_list, patch(
            "liveblog.billing.service.resolve_extend_price_id"
        ) as mock_resolve, patch(
            "stripe.Price.retrieve"
        ) as mock_retrieve:
            data = self._status(user_id)

        self.assertTrue(data["access_allowed"])
        self.assertFalse(data["expires_soon"])
        self.assertNotIn("checkout_price_id", data)
        self.assertIsNotNone(data["plan_expires_at"])
        mock_list.assert_called()
        mock_resolve.assert_not_called()
        mock_retrieve.assert_not_called()

    def test_status_window_follows_the_setting(self):
        _, user_id = self._go_user(30 * HOUR)

        with patch.dict(self.app.config, {"GO_EXPIRY_WARNING_HOURS": 48}), patch(
            "liveblog.billing.service.resolve_extend_price_id",
            return_value="price_new",
        ):
            data = self._status(user_id)

        self.assertTrue(data["expires_soon"])
        self.assertEqual(data["checkout_price_id"], "price_new")

    def test_status_ignores_stale_expiry_of_a_subscriber(self):
        _, user_id = self._go_user(
            6 * HOUR,
            subscription_level="solo",
            stripe_subscription_id="sub_123",
            stripe_subscription_status="active",
        )

        with patch("liveblog.billing.service.resolve_extend_price_id") as mock_resolve:
            data = self._status(user_id)

        self.assertFalse(data["expires_soon"])
        self.assertNotIn("checkout_price_id", data)
        mock_resolve.assert_not_called()

    def test_checkout_allows_extending_an_active_go_plan(self):
        _, user_id = self._go_user(
            datetime.timedelta(days=2), stripe_customer_id="cus_go_active"
        )

        with patch("stripe.Price.retrieve") as mock_retrieve, patch(
            "stripe.checkout.Session.create"
        ) as mock_session_create:
            mock_retrieve.return_value = {
                "id": "price_old",
                "active": True,
                "product": {
                    "metadata": {
                        "subscription_level": "liveblog-go",
                        "plan_duration_days": str(GO_DAYS),
                    }
                },
            }
            mock_session_create.return_value = type(
                "CheckoutSession", (), {"url": "https://stripe.example.test/checkout"}
            )()
            response = self.client.post(
                "/api/billing/checkout",
                data=json.dumps({"price_id": "price_old"}),
                headers=self._auth_headers(user_id),
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_session_create.call_args.kwargs["mode"], "payment")

    def test_checkout_refuses_go_while_a_subscription_is_active(self):
        _, user_id = self._go_user(
            datetime.timedelta(days=-30),
            stripe_customer_id="cus_subscriber",
            stripe_subscription_id="sub_active",
            stripe_subscription_status="active",
            subscription_level="liveblog-solo",
        )

        with patch("stripe.Price.retrieve") as mock_retrieve, patch(
            "stripe.checkout.Session.create"
        ) as mock_session_create:
            mock_retrieve.return_value = {
                "id": "price_old",
                "active": True,
                "product": {
                    "metadata": {
                        "subscription_level": "liveblog-go",
                        "plan_duration_days": str(GO_DAYS),
                    }
                },
            }
            response = self.client.post(
                "/api/billing/checkout",
                data=json.dumps({"price_id": "price_old"}),
                headers=self._auth_headers(user_id),
            )

        self.assertEqual(response.status_code, 400)
        mock_session_create.assert_not_called()


class GoExtendFromMenuTest(GoTestCase):
    GO_PRICE = {
        "active": True,
        "product": {
            "metadata": {
                "subscription_level": "liveblog-go",
                "plan_duration_days": str(GO_DAYS),
            }
        },
    }

    def _extend(self, user_id, **resolve_kwargs):
        """POST /billing/extend with Stripe mocked.

        Returns the response and the Checkout ``Session.create`` mock.
        """
        with patch(
            "liveblog.billing.service.resolve_extend_price_id", **resolve_kwargs
        ) as mock_resolve, patch(
            "stripe.Price.retrieve",
            side_effect=lambda price_id, **kwargs: dict(self.GO_PRICE, id=price_id),
        ), patch(
            "stripe.checkout.Session.create"
        ) as mock_session_create:
            mock_session_create.return_value = MagicMock(
                url="https://stripe.example.test/checkout"
            )
            response = self.client.post(
                "/api/billing/extend",
                data=json.dumps({"return_url": "https://app.example.test/"}),
                headers=self._auth_headers(user_id),
            )
        self.mock_resolve = mock_resolve
        return response, mock_session_create

    def _line_item_price(self, mock_session_create):
        return mock_session_create.call_args.kwargs["line_items"][0]["price"]

    def test_opens_checkout_with_the_resolved_price_outside_the_window(self):
        _, user_id = self._go_user(
            datetime.timedelta(days=3), stripe_customer_id="cus_go_menu"
        )

        response, mock_session_create = self._extend(user_id, return_value="price_new")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            json.loads(response.get_data(as_text=True))["url"],
            "https://stripe.example.test/checkout",
        )
        self.mock_resolve.assert_called_once_with("price_old")
        kwargs = mock_session_create.call_args.kwargs
        self.assertEqual(self._line_item_price(mock_session_create), "price_new")
        self.assertEqual(kwargs["mode"], "payment")
        self.assertEqual(kwargs["customer"], "cus_go_menu")
        self.assertEqual(kwargs["cancel_url"], "https://app.example.test/")

    def test_falls_back_to_the_stored_price_when_stripe_fails(self):
        _, user_id = self._go_user(
            datetime.timedelta(days=3), stripe_customer_id="cus_go_menu"
        )

        response, mock_session_create = self._extend(
            user_id, side_effect=stripe.error.RateLimitError("Too many requests")
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._line_item_price(mock_session_create), "price_old")

    def test_refuses_when_no_price_can_be_offered(self):
        _, user_id = self._go_user(
            datetime.timedelta(days=3), stripe_customer_id="cus_go_menu"
        )

        response, mock_session_create = self._extend(user_id, return_value=None)

        self.assertEqual(response.status_code, 400)
        mock_session_create.assert_not_called()

    def test_refuses_a_subscriber(self):
        _, user_id = self._go_user(
            datetime.timedelta(days=3),
            stripe_customer_id="cus_subscriber",
            stripe_subscription_id="sub_active",
            stripe_subscription_status="active",
            subscription_level="liveblog-solo",
        )

        response, mock_session_create = self._extend(user_id, return_value="price_new")

        self.assertEqual(response.status_code, 400)
        self.mock_resolve.assert_not_called()
        mock_session_create.assert_not_called()

    def test_refuses_without_a_terms_acceptance_before_reaching_stripe(self):
        _, user_id = self._go_user(datetime.timedelta(days=3), terms_acceptance=None)

        with patch("liveblog.billing.service.ensure_stripe_customer") as mock_customer:
            response, mock_session_create = self._extend(
                user_id, return_value="price_new"
            )

        self.assertEqual(response.status_code, 403)
        mock_customer.assert_not_called()
        self.mock_resolve.assert_not_called()
        mock_session_create.assert_not_called()


@patch("liveblog.billing.tasks.send_email")
class GoExpiryReminderTest(GoTestCase):
    def _go_tenant(self, expires_in, **fields):
        tenant_id = self._create_tenant(
            subscription_level="liveblog-go",
            plan_expires_at=utcnow() + expires_in,
            **fields
        )
        user_id = self._create_user(tenant_id)
        owner = get_resource_service("users").find_one(req=None, _id=user_id)
        return tenant_id, owner["email"]

    def _recipients(self, mock_send_email):
        return [
            call.kwargs["recipients"] for call in mock_send_email.delay.call_args_list
        ]

    def test_sends_once_per_expiry(self, mock_send_email):
        tenant_id, email = self._go_tenant(10 * HOUR)

        send_go_expiry_reminders()
        send_go_expiry_reminders()

        self.assertEqual(self._recipients(mock_send_email), [[email]])
        tenant = self._get_tenant(tenant_id)
        self.assertEqual(
            tenant["go_expiry_reminder_sent_for"], tenant["plan_expires_at"]
        )
        self.assertIn("plan ends", mock_send_email.delay.call_args.kwargs["subject"])

    def test_sends_again_after_the_expiry_changes(self, mock_send_email):
        tenant_id, email = self._go_tenant(10 * HOUR)
        send_go_expiry_reminders()

        tenant = self._get_tenant(tenant_id)
        get_resource_service("tenants").system_update(
            tenant_id,
            {"plan_expires_at": tenant["plan_expires_at"] + 5 * HOUR},
            tenant,
        )
        send_go_expiry_reminders()

        self.assertEqual(self._recipients(mock_send_email), [[email], [email]])

    def test_skips_subscribers_with_a_stale_expiry(self, mock_send_email):
        self._go_tenant(
            10 * HOUR,
            stripe_subscription_id="sub_123",
            stripe_subscription_status="active",
        )

        send_go_expiry_reminders()

        mock_send_email.delay.assert_not_called()

    def test_skips_plans_outside_the_window(self, mock_send_email):
        self._go_tenant(datetime.timedelta(days=2))
        self._go_tenant(-HOUR)

        send_go_expiry_reminders()

        mock_send_email.delay.assert_not_called()

    def test_is_scheduled_as_a_registered_task(self, mock_send_email):
        task_name = CELERY_BEAT_SCHEDULE["billing:go_expiry_reminders"]["task"]

        self.assertEqual(task_name, send_go_expiry_reminders.name)
        self.assertIn(task_name, celery.tasks)

    def test_does_nothing_when_billing_is_not_required(self, mock_send_email):
        self._go_tenant(10 * HOUR)

        with patch.dict(self.app.config, {"STRIPE_BILLING_REQUIRED": False}):
            send_go_expiry_reminders()

        mock_send_email.delay.assert_not_called()
