import datetime
import json
from unittest.mock import MagicMock, patch

import stripe

from superdesk.utc import utcnow

from liveblog.billing import service
from liveblog.billing.tests.go_extend_test import GoTestCase

DAY = datetime.timedelta(days=1)
TERMS = {"version": "2026-01-15", "source": "registration", "accepted_at": None}


def _product(level, name=None, active=True, **metadata):
    metadata = dict(metadata)
    if level:
        metadata["subscription_level"] = level
    return {
        "id": "prod_" + (name or level or "none").replace(" ", "_").lower(),
        "name": name or level,
        "active": active,
        "metadata": metadata,
    }


def _price(price_id, product, interval="month", amount=500, active=True):
    return {
        "id": price_id,
        "active": active,
        "type": "recurring",
        "unit_amount": amount,
        "currency": "eur",
        "recurring": {"interval": interval, "interval_count": 1},
        "product": product,
    }


def _price_list(prices):
    listing = MagicMock()
    listing.auto_paging_iter.return_value = iter(prices)
    return listing


class SubscribeTestCase(GoTestCase):
    def _user(self, **fields):
        tenant_fields = {
            "stripe_customer_id": "cus_subscribe",
            "terms_acceptance": dict(TERMS, accepted_at=utcnow()),
        }
        tenant_fields.update(fields)
        tenant_id = self._create_tenant(**tenant_fields)
        return self._create_user(tenant_id)

    def _go_user(self, expires_in, **fields):
        return self._user(
            subscription_level="liveblog-go",
            plan_expires_at=utcnow() + expires_in,
            plan_price_id="price_go",
            **fields
        )

    def _churned_user(self, **fields):
        tenant_fields = {
            "subscription_level": "solo",
            "stripe_subscription_id": "sub_old",
            "stripe_subscription_status": "canceled",
        }
        tenant_fields.update(fields)
        return self._user(**tenant_fields)


class PlansEndpointTest(SubscribeTestCase):
    def _get(self, user_id):
        response = self.client.get(
            "/api/billing/plans", headers=self._auth_headers(user_id)
        )
        return response, json.loads(response.get_data(as_text=True))

    def test_lists_active_monthly_and_yearly_solo_and_team_prices(self):
        user_id = self._go_user(DAY)
        solo = _product("solo", "LiveBlog Solo")
        team = _product("team", "LiveBlog Team")
        prices = [
            _price("price_team_month", team, amount=900),
            _price("price_solo_year", solo, interval="year", amount=5000),
            _price("price_solo_month", solo, amount=500),
            _price("price_go_recurring", _product("liveblog-go", "Go")),
            _price("price_network", _product("network", "Network")),
            _price("price_untagged", _product(None, "Untagged")),
            _price("price_solo_archived_product", _product("solo", "Old", False)),
            _price(
                "price_timed",
                _product("solo", "Timed", plan_duration_days="3"),
            ),
            _price("price_solo_week", solo, interval="week"),
            _price("price_solo_tiered", solo, amount=None),
        ]

        with patch("stripe.Price.list", return_value=_price_list(prices)) as mock_list:
            response, data = self._get(user_id)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [plan["price_id"] for plan in data["plans"]],
            ["price_solo_month", "price_solo_year", "price_team_month"],
        )
        self.assertEqual(
            data["plans"][0],
            {
                "price_id": "price_solo_month",
                "level": "solo",
                "product_name": "LiveBlog Solo",
                "interval": "month",
                "unit_amount": 500,
                "currency": "eur",
            },
        )
        kwargs = mock_list.call_args.kwargs
        self.assertEqual(kwargs["active"], True)
        self.assertEqual(kwargs["type"], "recurring")
        self.assertEqual(kwargs["expand"], ["data.product"])

    def test_answers_502_when_stripe_fails(self):
        user_id = self._go_user(DAY)

        with patch(
            "stripe.Price.list", side_effect=stripe.error.APIConnectionError("down")
        ):
            response, data = self._get(user_id)

        self.assertEqual(response.status_code, 502)
        self.assertIn("Unable to load plans", data["_error"])

    def test_requires_authentication(self):
        with patch("stripe.Price.list") as mock_list:
            response = self.client.get("/api/billing/plans")

        self.assertEqual(response.status_code, 401)
        mock_list.assert_not_called()


def _subscription_list(*statuses):
    listing = MagicMock(data=[])
    listing.auto_paging_iter.return_value = iter(
        [{"id": "sub_%d" % i, "status": status} for i, status in enumerate(statuses)]
    )
    return listing


class SubscriptionCheckoutTest(SubscribeTestCase):
    def _checkout(self, user_id, stripe_subscriptions=(), list_error=None):
        with patch("stripe.Price.retrieve") as mock_retrieve, patch(
            "stripe.Subscription.list",
            return_value=_subscription_list(*stripe_subscriptions),
            side_effect=list_error,
        ) as mock_list, patch("stripe.checkout.Session.create") as mock_create:
            mock_retrieve.return_value = _price(
                "price_solo_month", _product("solo", "LiveBlog Solo")
            )
            mock_create.return_value = MagicMock(url="https://stripe.test/checkout")
            response = self.client.post(
                "/api/billing/checkout",
                data=json.dumps({"price_id": "price_solo_month"}),
                headers=self._auth_headers(user_id),
            )
        return response, mock_create, mock_list

    def _assert_refused(self, user_id, message, **checkout_options):
        response, mock_create, mock_list = self._checkout(user_id, **checkout_options)

        self.assertEqual(response.status_code, 400)
        self.assertIn(message, json.loads(response.get_data(as_text=True))["_error"])
        mock_create.assert_not_called()
        return mock_list

    def _subscriber(self, status):
        return self._user(
            subscription_level="team",
            stripe_subscription_id="sub_live",
            stripe_subscription_status=status,
        )

    def _assert_allowed(self, user_id, stripe_subscriptions=()):
        response, mock_create, mock_list = self._checkout(user_id, stripe_subscriptions)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_create.call_args.kwargs["mode"], "subscription")
        mock_list.assert_called_once_with(
            customer="cus_subscribe", status="all", limit=100
        )

    def test_refuses_a_second_subscription(self):
        mock_list = self._assert_refused(
            self._subscriber("active"), "Use Manage subscription"
        )
        mock_list.assert_not_called()

    def test_refuses_a_second_subscription_while_past_due(self):
        self._assert_refused(self._subscriber("past_due"), "Use Manage subscription")

    def _assert_refused_for_payment_issue(self, status):
        mock_list = self._assert_refused(
            self._subscriber(status), "Fix the payment in Manage subscription"
        )
        mock_list.assert_not_called()

    def test_refuses_while_unpaid(self):
        self._assert_refused_for_payment_issue("unpaid")

    def test_refuses_while_incomplete(self):
        self._assert_refused_for_payment_issue("incomplete")

    def test_refuses_while_paused(self):
        self._assert_refused_for_payment_issue("paused")

    def _assert_refused_for_stripe_subscription(self, status):
        self._assert_refused(
            self._go_user(DAY),
            "Use Manage subscription",
            stripe_subscriptions=("canceled", status),
        )

    def test_refuses_when_stripe_has_a_active_subscription(self):
        self._assert_refused_for_stripe_subscription("active")

    def test_refuses_when_stripe_has_a_trialing_subscription(self):
        self._assert_refused_for_stripe_subscription("trialing")

    def test_refuses_when_stripe_has_a_past_due_subscription(self):
        self._assert_refused_for_stripe_subscription("past_due")

    def test_refuses_when_stripe_has_a_unpaid_subscription(self):
        self._assert_refused_for_stripe_subscription("unpaid")

    def test_refuses_when_stripe_has_a_incomplete_subscription(self):
        self._assert_refused_for_stripe_subscription("incomplete")

    def test_refuses_when_stripe_has_a_paused_subscription(self):
        self._assert_refused_for_stripe_subscription("paused")

    def test_refuses_when_stripe_cannot_be_asked(self):
        response, mock_create, _ = self._checkout(
            self._go_user(DAY), list_error=stripe.error.APIConnectionError("down")
        )

        self.assertEqual(response.status_code, 502)
        mock_create.assert_not_called()

    def test_allows_an_active_go_tenant_to_subscribe(self):
        self._assert_allowed(self._go_user(DAY))

    def test_allows_an_expired_go_tenant_to_subscribe(self):
        self._assert_allowed(self._go_user(-DAY))

    def test_allows_a_churned_tenant_to_subscribe(self):
        self._assert_allowed(
            self._churned_user(),
            stripe_subscriptions=("canceled", "incomplete_expired"),
        )


class StatusPlanChoiceTest(SubscribeTestCase):
    def _status(self, user_id):
        with patch(
            "stripe.Subscription.list", return_value=MagicMock(data=[])
        ) as mock_list, patch("stripe.Subscription.retrieve") as mock_retrieve, patch(
            "stripe.Price.list"
        ) as mock_price_list, patch(
            "liveblog.billing.service.resolve_extend_price_id",
            return_value="price_go",
        ) as mock_extend:
            response = self.client.get(
                "/api/billing/status", headers=self._auth_headers(user_id)
            )
        self.assertEqual(response.status_code, 200)
        mock_retrieve.assert_not_called()
        mock_price_list.assert_not_called()
        return json.loads(response.get_data(as_text=True)), mock_list, mock_extend

    def test_churned_tenant_can_resubscribe_without_a_price_lookup(self):
        data, mock_list, mock_extend = self._status(self._churned_user())

        self.assertEqual(data["redirect"], "pricing")
        self.assertEqual(data["status"], "canceled")
        self.assertTrue(data["can_choose_plan"])
        self.assertTrue(data["can_resubscribe"])
        self.assertNotIn("resubscribe_price_id", data)
        # Only the sync for missed webhooks.
        mock_list.assert_called_once_with(customer="cus_subscribe", limit=1)
        mock_extend.assert_not_called()

    def test_canceled_tenant_with_an_expired_go_plan_can_resubscribe(self):
        user_id = self._churned_user(
            plan_expires_at=utcnow() - DAY, plan_price_id="price_go"
        )

        data, mock_list, mock_extend = self._status(user_id)

        self.assertEqual(data["redirect"], "pricing")
        self.assertTrue(data["can_choose_plan"])
        self.assertTrue(data["can_resubscribe"])
        self.assertNotIn("checkout_price_id", data)
        mock_list.assert_called_once()
        mock_extend.assert_not_called()

    def test_canceled_tenant_with_an_active_go_plan_keeps_access(self):
        user_id = self._churned_user(
            plan_expires_at=utcnow() + 3 * DAY, plan_price_id="price_go"
        )

        data, _, _ = self._status(user_id)

        self.assertTrue(data["access_allowed"])
        self.assertTrue(data["can_choose_plan"])
        self.assertFalse(data["can_resubscribe"])

    def _assert_choice(self, user_id, can_choose_plan, sync_calls):
        data, mock_list, _ = self._status(user_id)

        self.assertEqual(data["can_choose_plan"], can_choose_plan)
        self.assertFalse(data["can_resubscribe"])
        self.assertEqual(mock_list.call_count, sync_calls)
        return data

    def test_active_go_tenant_chooses_a_plan(self):
        self._assert_choice(self._go_user(3 * DAY), True, sync_calls=1)

    def test_expired_go_tenant_chooses_a_plan(self):
        data = self._assert_choice(self._go_user(-DAY), True, sync_calls=1)

        self.assertEqual(data["redirect"], "extend")

    def test_subscriber_cannot_choose_a_plan(self):
        user_id = self._user(
            subscription_level="team",
            stripe_subscription_id="sub_live",
            stripe_subscription_status="active",
            plan_expires_at=utcnow() - DAY,
        )
        self._assert_choice(user_id, False, sync_calls=0)

    def test_tenant_with_a_payment_issue_cannot_choose_a_plan(self):
        user_id = self._user(
            stripe_subscription_id="sub_unpaid", stripe_subscription_status="unpaid"
        )
        self._assert_choice(user_id, False, sync_calls=0)

    def _assert_go_tenant_with_payment_issue(self, status):
        user_id = self._go_user(
            3 * DAY,
            stripe_subscription_id="sub_unpaid",
            stripe_subscription_status=status,
        )
        self._assert_choice(user_id, False, sync_calls=0)

    def test_go_tenant_unpaid_cannot_choose_a_plan(self):
        self._assert_go_tenant_with_payment_issue("unpaid")

    def test_go_tenant_incomplete_cannot_choose_a_plan(self):
        self._assert_go_tenant_with_payment_issue("incomplete")

    def test_go_tenant_paused_cannot_choose_a_plan(self):
        self._assert_go_tenant_with_payment_issue("paused")

    def test_never_subscribed_tenant_cannot_choose_a_plan(self):
        self._assert_choice(self._user(), False, sync_calls=1)

    def test_expired_go_tenant_with_an_unpaid_first_subscription_extends(self):
        user_id = self._go_user(
            -DAY,
            stripe_subscription_id="sub_never_paid",
            stripe_subscription_status="incomplete_expired",
        )

        data = self._assert_choice(user_id, True, sync_calls=1)

        self.assertEqual(data["redirect"], "extend")
        self.assertEqual(data["status"], "expired")
        self.assertEqual(data["checkout_price_id"], "price_go")
        self.assertFalse(data["new_event"])

    def test_unpaid_first_subscription_leads_to_the_plan_picker(self):
        user_id = self._user(
            subscription_level="solo",
            stripe_subscription_id="sub_never_paid",
            stripe_subscription_status="incomplete_expired",
        )

        data = self._assert_choice(user_id, True, sync_calls=1)

        self.assertEqual(data["redirect"], "pricing")
        self.assertEqual(data["status"], "incomplete_expired")

    def test_go_tenant_not_started_chooses_a_plan(self):
        user_id = self._user(
            subscription_level="liveblog-go",
            plan_paid_at=utcnow() - DAY,
            plan_paid_days=3,
            plan_price_id="price_go",
        )
        data = self._assert_choice(user_id, True, sync_calls=1)

        self.assertEqual(data["status"], "scheduled")

    def test_churned_tenant_with_go_days_not_started_keeps_preparing(self):
        user_id = self._churned_user(
            subscription_level="liveblog-go",
            plan_paid_at=utcnow() - DAY,
            plan_paid_days=3,
            plan_price_id="price_go",
        )

        data, _, _ = self._status(user_id)

        self.assertTrue(data["access_allowed"])
        self.assertIsNone(data["redirect"])
        self.assertEqual(data["status"], "scheduled")
        self.assertTrue(data["can_choose_plan"])
        self.assertFalse(data["can_resubscribe"])


class ResubscribeEndpointTest(SubscribeTestCase):
    def _resubscribe(
        self,
        user_id,
        resolved="price_solo_month",
        resolve_error=None,
        stripe_subscriptions=("canceled",),
    ):
        with patch(
            "liveblog.billing.service.resolve_resubscribe_price_id",
            return_value=resolved,
            side_effect=resolve_error,
        ) as mock_resolve, patch("stripe.Price.retrieve") as mock_retrieve, patch(
            "stripe.Subscription.list",
            return_value=_subscription_list(*stripe_subscriptions),
        ) as mock_list, patch(
            "stripe.checkout.Session.create"
        ) as mock_create:
            mock_retrieve.return_value = _price(
                "price_solo_month", _product("solo", "LiveBlog Solo")
            )
            mock_create.return_value = MagicMock(url="https://stripe.test/checkout")
            response = self.client.post(
                "/api/billing/resubscribe",
                data=json.dumps({"return_url": "https://app.test/"}),
                headers=self._auth_headers(user_id),
            )
        mocks = {
            "resolve": mock_resolve,
            "list": mock_list,
            "create": mock_create,
        }
        return response, json.loads(response.get_data(as_text=True)), mocks

    def test_opens_checkout_for_the_previous_price(self):
        response, data, mocks = self._resubscribe(self._churned_user())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["url"], "https://stripe.test/checkout")
        mocks["resolve"].assert_called_once_with("sub_old")
        mocks["list"].assert_called_once()
        kwargs = mocks["create"].call_args.kwargs
        self.assertEqual(kwargs["mode"], "subscription")
        self.assertEqual(kwargs["customer"], "cus_subscribe")
        self.assertEqual(
            kwargs["line_items"], [{"price": "price_solo_month", "quantity": 1}]
        )
        self.assertEqual(kwargs["cancel_url"], "https://app.test/")

    def test_refuses_when_stripe_already_has_a_new_subscription(self):
        response, data, mocks = self._resubscribe(
            self._churned_user(), stripe_subscriptions=("canceled", "active")
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Use Manage subscription", data["_error"])
        mocks["create"].assert_not_called()

    def test_asks_to_choose_a_plan_when_the_previous_one_is_gone(self):
        response, data, mocks = self._resubscribe(self._churned_user(), resolved=None)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            data["_error"], "Your previous plan is no longer available. Choose a plan."
        )
        mocks["create"].assert_not_called()

    def test_answers_502_when_stripe_fails(self):
        response, _, mocks = self._resubscribe(
            self._churned_user(), resolve_error=stripe.error.APIConnectionError("down")
        )

        self.assertEqual(response.status_code, 502)
        mocks["create"].assert_not_called()

    def test_refuses_a_tenant_without_an_ended_subscription(self):
        response, _, mocks = self._resubscribe(self._go_user(-DAY))

        self.assertEqual(response.status_code, 400)
        mocks["resolve"].assert_not_called()
        mocks["create"].assert_not_called()

    def test_refuses_a_subscription_whose_first_payment_never_completed(self):
        user_id = self._churned_user(stripe_subscription_status="incomplete_expired")

        response, _, mocks = self._resubscribe(
            user_id, stripe_subscriptions=("incomplete_expired",)
        )

        self.assertEqual(response.status_code, 400)
        mocks["resolve"].assert_not_called()
        mocks["create"].assert_not_called()

    def test_requires_terms_acceptance(self):
        response, _, mocks = self._resubscribe(
            self._churned_user(terms_acceptance=None)
        )

        self.assertEqual(response.status_code, 403)
        mocks["resolve"].assert_not_called()


class ResolveResubscribePriceTest(GoTestCase):
    def _subscription(self, price):
        return {"id": "sub_old", "items": {"data": [{"price": price}]}}

    def _resolve(self, price, listed=()):
        with patch(
            "stripe.Subscription.retrieve", return_value=self._subscription(price)
        ) as mock_retrieve, patch(
            "stripe.Price.list", return_value=_price_list(list(listed))
        ) as mock_list:
            price_id = service.resolve_resubscribe_price_id("sub_old")
        return price_id, mock_retrieve, mock_list

    def test_returns_the_previous_price_while_active(self):
        product = _product("solo")
        price_id, mock_retrieve, mock_list = self._resolve(_price("price_old", product))

        self.assertEqual(price_id, "price_old")
        mock_retrieve.assert_called_once_with(
            "sub_old", expand=["items.data.price.product"]
        )
        mock_list.assert_not_called()

    def test_rejects_a_price_whose_product_is_not_a_subscription_plan(self):
        for product in (
            _product("liveblog-go"),
            _product("network"),
            _product(None, "Untagged"),
            _product("solo", "Timed", plan_duration_days="3"),
        ):
            with self.subTest(product=product["name"]):
                price_id, _, mock_list = self._resolve(_price("price_old", product))

                self.assertIsNone(price_id)
                mock_list.assert_not_called()

    def test_archived_price_falls_back_to_the_default_with_the_same_interval(self):
        product = dict(_product("solo"), default_price="price_default")
        archived = _price("price_old", product, active=False)
        listed = [
            _price("price_other", product),
            _price("price_yearly_default", product, interval="year"),
            _price("price_default", product),
        ]

        price_id, _, mock_list = self._resolve(archived, listed)

        self.assertEqual(price_id, "price_default")
        self.assertEqual(mock_list.call_args.kwargs["product"], product["id"])

    def test_archived_price_falls_back_to_any_active_price_with_the_same_interval(self):
        product = dict(_product("solo"), default_price="price_yearly")
        archived = _price("price_old", product, active=False)
        listed = [
            _price("price_yearly", product, interval="year"),
            _price("price_monthly", product),
        ]

        price_id, _, _ = self._resolve(archived, listed)

        self.assertEqual(price_id, "price_monthly")

    def test_archived_price_fallback_matches_interval_count_and_currency(self):
        product = _product("solo")
        archived = _price("price_old", product, active=False)
        quarterly = _price("price_quarterly", product)
        quarterly["recurring"] = {"interval": "month", "interval_count": 3}
        in_dollars = dict(_price("price_usd", product), currency="usd")
        listed = [quarterly, in_dollars, _price("price_eur", product)]

        price_id, _, _ = self._resolve(archived, listed)

        self.assertEqual(price_id, "price_eur")

    def test_archived_price_without_a_matching_interval(self):
        product = _product("solo")
        archived = _price("price_old", product, active=False)
        listed = [_price("price_yearly", product, interval="year")]

        price_id, _, _ = self._resolve(archived, listed)

        self.assertIsNone(price_id)

    def test_archived_product(self):
        product = _product("solo", active=False)

        price_id, _, mock_list = self._resolve(_price("price_old", product))

        self.assertIsNone(price_id)
        mock_list.assert_not_called()

    def test_missing_subscription(self):
        error = stripe.error.InvalidRequestError(
            "No such subscription", param="id", code="resource_missing"
        )
        with patch("stripe.Subscription.retrieve", side_effect=error):
            self.assertIsNone(service.resolve_resubscribe_price_id("sub_gone"))
