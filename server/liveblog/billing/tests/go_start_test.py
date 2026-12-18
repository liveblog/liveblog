"""
Tests for the "paid, not started" period of a first LiveBlog Go purchase, or
of one made long after the previous plan expired: the days start on request,
at the blog's scheduled coverage start, or at the prep cap, whichever comes
first.
"""
import datetime
import json
import uuid
from unittest.mock import MagicMock, patch

import flask
from bson import ObjectId

from superdesk import get_resource_service
from superdesk.celery_app import celery
from superdesk.errors import SuperdeskApiError
from superdesk.utc import utcnow

import liveblog.blogs as blogs_app
import liveblog.core as core_app
import liveblog.posts as posts_app
import liveblog.syndication as syndication_app
import liveblog.tenants as tenants_app
from liveblog import billing
from liveblog.billing import service
from liveblog.billing.tasks import process_go_plan_starts
from liveblog.billing.tests.go_extend_test import GO_DAYS, HOUR, GoTestCase
from liveblog.common import run_once
from liveblog.instance_settings.features_service import FeaturesService
from liveblog.tests.tenant_test_case import TenantAwareTestCase
from settings import CELERY_BEAT_SCHEDULE

DAY = datetime.timedelta(days=1)
CAP = datetime.timedelta(days=30)


def parse_api_date(value):
    return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")


def assert_close(test, actual, expected):
    test.assertLess(abs(actual - expected), datetime.timedelta(minutes=1))


class GoStartTestCase(GoTestCase):
    @run_once
    def setup_posts_app(self):
        # process_go_plan_starts reads posts; without this the tests pass only
        # when an earlier test in the run registered the resource.
        posts_app.init_app(self.app)

    def setUp(self):
        super().setUp()
        self.setup_posts_app()

    def _fulfil(self, tenant_id, session_id):
        return service.fulfil_time_limited_plan(
            tenant_id, session_id, "liveblog-go", "price_go", GO_DAYS
        )

    def _prep_tenant(self, paid_ago=HOUR, **fields):
        tenant_fields = {
            "subscription_level": "liveblog-go",
            "plan_paid_at": utcnow() - paid_ago,
            "plan_paid_days": GO_DAYS,
            "plan_price_id": "price_go",
        }
        tenant_fields.update(fields)
        return self._create_tenant(**tenant_fields)


class GoFirstPurchaseTest(GoStartTestCase):
    def test_first_purchase_is_paid_not_started(self):
        tenant_id = self._create_tenant()

        self.assertTrue(self._fulfil(tenant_id, "cs_first"))

        tenant = self._get_tenant(tenant_id)
        self.assertIsNone(tenant.get("plan_expires_at"))
        self.assertIsNone(tenant.get("plan_started_at"))
        self.assertEqual(tenant["plan_paid_days"], GO_DAYS)
        self.assertEqual(tenant["subscription_level"], "liveblog-go")
        assert_close(self, tenant["plan_paid_at"], utcnow())

        state = service.get_billing_state(tenant)
        self.assertTrue(state["access_allowed"])
        self.assertIsNone(state["redirect"])
        self.assertEqual(state["status"], "scheduled")
        self.assertIsNone(state["plan_expires_at"])
        self.assertEqual(state["plan_paid_days"], GO_DAYS)
        self.assertIsNone(state["plan_scheduled_start"])
        self.assertEqual(state["plan_auto_start_at"], tenant["plan_paid_at"] + CAP)

    def test_purchase_after_an_expired_plan_starts_at_once(self):
        tenant_id = self._create_tenant(
            subscription_level="liveblog-go", plan_expires_at=utcnow() - 2 * DAY
        )

        self._fulfil(tenant_id, "cs_again")

        tenant = self._get_tenant(tenant_id)
        assert_close(self, tenant["plan_expires_at"], utcnow() + GO_DAYS * DAY)
        self.assertIsNone(tenant.get("plan_paid_at"))
        self.assertEqual(service.get_billing_state(tenant)["status"], "active")

    def test_extend_while_not_started_adds_paid_days(self):
        tenant_id = self._create_tenant()
        self._fulfil(tenant_id, "cs_first")
        paid_at = self._get_tenant(tenant_id)["plan_paid_at"]

        self._fulfil(tenant_id, "cs_second")

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["plan_paid_days"], 2 * GO_DAYS)
        self.assertEqual(tenant["plan_paid_at"], paid_at)
        self.assertIsNone(tenant.get("plan_expires_at"))
        self.assertEqual(
            tenant["fulfilled_checkout_sessions"], ["cs_first", "cs_second"]
        )

    def test_duplicate_delivery_while_not_started_counts_once(self):
        tenant_id = self._create_tenant()

        self.assertTrue(self._fulfil(tenant_id, "cs_once"))
        self.assertFalse(self._fulfil(tenant_id, "cs_once"))

        self.assertEqual(self._get_tenant(tenant_id)["plan_paid_days"], GO_DAYS)

    def test_purchase_after_a_due_start_extends_from_that_start(self):
        tenant_id = self._prep_tenant(paid_ago=CAP + DAY)
        auto_start = self._get_tenant(tenant_id)["plan_paid_at"] + CAP

        self._fulfil(tenant_id, "cs_late")

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["plan_started_at"], auto_start)
        self.assertEqual(tenant["plan_expires_at"], auto_start + 2 * GO_DAYS * DAY)
        self.assertEqual(tenant["plan_paid_days"], GO_DAYS)

    def test_start_does_not_lose_a_purchase_applied_at_the_same_time(self):
        tenant_id = self._prep_tenant()
        tenants_service = get_resource_service("tenants")
        find_and_modify = tenants_service.find_and_modify
        calls = []

        def purchase_lands_first(**kwargs):
            if not calls:
                find_and_modify(
                    query={"_id": tenant_id},
                    update={"$set": {"plan_paid_days": 2 * GO_DAYS}},
                )
            calls.append(kwargs)
            return find_and_modify(**kwargs)

        with patch.object(
            tenants_service, "find_and_modify", side_effect=purchase_lands_first
        ):
            expires_at, started = service.start_coverage(tenant_id, "requested")

        self.assertTrue(started)
        self.assertEqual(len(calls), 2)
        tenant = self._get_tenant(tenant_id)
        self.assertEqual(
            tenant["plan_expires_at"],
            tenant["plan_started_at"] + 2 * GO_DAYS * DAY,
        )
        self.assertEqual(tenant["plan_expires_at"], expires_at)


class GoReturningCustomerTest(GoStartTestCase):
    """A purchase more than GO_NEW_EVENT_GAP_DAYS (7) after the previous plan
    expired opens a new preparation period. Exactly 7 days still extends."""

    def setUp(self):
        super().setUp()
        # Mongo keeps milliseconds, so the boundary needs a whole-second clock.
        self.now = utcnow().replace(microsecond=0)
        clock = patch("liveblog.billing.service.utcnow", return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def _returning_tenant(self, expired_ago, **fields):
        expired_at = self.now - expired_ago
        started_at = expired_at - GO_DAYS * DAY
        tenant_fields = {
            "subscription_level": "liveblog-go",
            "plan_price_id": "price_go",
            "plan_paid_at": started_at - DAY,
            "plan_paid_days": GO_DAYS,
            "plan_started_at": started_at,
            "plan_expires_at": expired_at,
            "plan_scheduled_start": started_at,
            "go_prep_published_posts": 1,
            "go_prep_edits": 5,
            "go_prep_post_ids": ["old_post"],
            "go_prep_last_edit": {"post": "old_post", "at": started_at},
            "go_prep_warning_sent_for": started_at,
            "go_expiry_reminder_sent_for": expired_at,
            "fulfilled_checkout_sessions": ["cs_previous"],
        }
        tenant_fields.update(fields)
        return self._create_tenant(**tenant_fields)

    def _assert_new_period(self, tenant):
        self.assertEqual(tenant["plan_paid_at"], self.now)
        self.assertEqual(tenant["plan_paid_days"], GO_DAYS)
        self.assertIsNone(tenant.get("plan_started_at"))
        self.assertIsNone(tenant.get("plan_expires_at"))
        self.assertIsNone(tenant.get("plan_scheduled_start"))
        self.assertEqual(tenant["go_prep_published_posts"], 0)
        self.assertEqual(tenant["go_prep_edits"], 0)
        self.assertEqual(tenant["go_prep_post_ids"], [])
        self.assertIsNone(tenant.get("go_prep_last_edit"))
        self.assertIsNone(tenant.get("go_prep_warning_sent_for"))

    def test_purchase_8_days_after_expiry_opens_a_new_period(self):
        tenant_id = self._returning_tenant(8 * DAY)

        self.assertTrue(self._fulfil(tenant_id, "cs_return"))

        tenant = self._get_tenant(tenant_id)
        self._assert_new_period(tenant)
        state = service.get_billing_state(tenant)
        self.assertEqual(state["status"], "scheduled")
        self.assertTrue(state["access_allowed"])
        self.assertIsNone(state["plan_scheduled_start"])
        self.assertEqual(state["plan_auto_start_at"], self.now + CAP)
        self.assertEqual(state["would_expire_at"], self.now + GO_DAYS * DAY)

    def test_purchase_6_days_after_expiry_extends_at_once(self):
        tenant_id = self._returning_tenant(6 * DAY)
        previous = self._get_tenant(tenant_id)

        self._fulfil(tenant_id, "cs_return")

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["plan_expires_at"], self.now + GO_DAYS * DAY)
        self.assertEqual(tenant["plan_paid_at"], previous["plan_paid_at"])
        self.assertEqual(tenant["plan_started_at"], previous["plan_started_at"])
        self.assertEqual(tenant["go_prep_published_posts"], 1)
        self.assertEqual(service.get_billing_state(tenant)["status"], "active")

    def test_purchase_exactly_7_days_after_expiry_extends_at_once(self):
        tenant_id = self._returning_tenant(7 * DAY)

        self._fulfil(tenant_id, "cs_return")

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["plan_expires_at"], self.now + GO_DAYS * DAY)
        self.assertEqual(tenant["go_prep_published_posts"], 1)

    def test_purchase_just_past_7_days_opens_a_new_period(self):
        tenant_id = self._returning_tenant(7 * DAY + datetime.timedelta(seconds=1))

        self._fulfil(tenant_id, "cs_return")

        self._assert_new_period(self._get_tenant(tenant_id))

    def test_gap_follows_the_setting(self):
        tenant_id = self._returning_tenant(8 * DAY)

        with patch.dict(self.app.config, {"GO_NEW_EVENT_GAP_DAYS": 10}):
            self._fulfil(tenant_id, "cs_return")

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["plan_expires_at"], self.now + GO_DAYS * DAY)

    def test_duplicate_delivery_does_not_reset_the_new_period(self):
        tenant_id = self._returning_tenant(8 * DAY)
        self.assertTrue(self._fulfil(tenant_id, "cs_return"))
        get_resource_service("tenants").find_and_modify(
            query={"_id": tenant_id},
            update={
                "$set": {"go_prep_published_posts": 1, "go_prep_post_ids": ["new"]}
            },
        )

        self.assertFalse(self._fulfil(tenant_id, "cs_return"))

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["go_prep_published_posts"], 1)
        self.assertEqual(tenant["go_prep_post_ids"], ["new"])
        self.assertEqual(tenant["plan_paid_days"], GO_DAYS)
        self.assertEqual(
            tenant["fulfilled_checkout_sessions"], ["cs_previous", "cs_return"]
        )

    def test_second_purchase_in_the_new_period_adds_paid_days(self):
        tenant_id = self._returning_tenant(8 * DAY)
        self._fulfil(tenant_id, "cs_return")

        self._fulfil(tenant_id, "cs_more")

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["plan_paid_days"], 2 * GO_DAYS)
        self.assertEqual(tenant["plan_paid_at"], self.now)
        self.assertIsNone(tenant.get("plan_expires_at"))

    def test_due_start_that_expired_long_ago_opens_a_new_period(self):
        paid_at = self.now - CAP - 20 * DAY
        tenant_id = self._prep_tenant(paid_ago=self.now - paid_at)

        self._fulfil(tenant_id, "cs_return")

        self._assert_new_period(self._get_tenant(tenant_id))

    def test_subscriber_keeps_the_current_rule(self):
        tenant_id = self._returning_tenant(
            8 * DAY,
            stripe_subscription_id="sub_1",
            stripe_subscription_status="active",
            subscription_level="team",
        )
        previous = self._get_tenant(tenant_id)

        self._fulfil(tenant_id, "cs_return")

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["plan_expires_at"], self.now + GO_DAYS * DAY)
        self.assertEqual(tenant["plan_paid_at"], previous["plan_paid_at"])
        self.assertEqual(tenant["subscription_level"], "team")

    def test_status_shows_the_new_period(self):
        tenant_id = self._returning_tenant(8 * DAY)
        user_id = self._create_user(tenant_id)
        self._fulfil(tenant_id, "cs_return")

        response = self.client.get(
            "/api/billing/status", headers=self._auth_headers(user_id)
        )

        data = json.loads(response.get_data(as_text=True))
        self.assertEqual(data["status"], "scheduled")
        self.assertTrue(data["access_allowed"])
        self.assertIsNone(data["plan_expires_at"])
        self.assertEqual(data["plan_paid_days"], GO_DAYS)
        self.assertEqual(parse_api_date(data["plan_auto_start_at"]), self.now + CAP)
        self.assertEqual(data["prep_posts_published"], 0)
        self.assertEqual(data["prep_edits_used"], 0)
        self.assertFalse(data["expires_soon"])


class GoStartStateTest(GoStartTestCase):
    def test_lazy_start_at_the_scheduled_time(self):
        scheduled = utcnow() - HOUR
        tenant_id = self._prep_tenant(paid_ago=DAY, plan_scheduled_start=scheduled)
        tenant = self._get_tenant(tenant_id)

        state = service.get_billing_state(tenant)

        self.assertEqual(state["status"], "active")
        self.assertTrue(state["access_allowed"])
        expected = tenant["plan_scheduled_start"] + GO_DAYS * DAY
        self.assertEqual(state["plan_expires_at"], expected)
        saved = self._get_tenant(tenant_id)
        self.assertEqual(saved["plan_started_at"], tenant["plan_scheduled_start"])
        self.assertEqual(saved["plan_expires_at"], expected)

    def test_lazy_start_at_the_cap(self):
        tenant_id = self._prep_tenant(paid_ago=CAP + DAY)
        tenant = self._get_tenant(tenant_id)

        state = service.get_billing_state(tenant)

        expected = tenant["plan_paid_at"] + CAP + GO_DAYS * DAY
        self.assertEqual(state["status"], "active")
        self.assertEqual(state["plan_expires_at"], expected)
        self.assertEqual(self._get_tenant(tenant_id)["plan_expires_at"], expected)

    def test_plan_that_started_at_the_cap_long_ago_is_expired(self):
        tenant_id = self._prep_tenant(paid_ago=CAP + 10 * DAY)

        state = service.get_billing_state(self._get_tenant(tenant_id))

        self.assertFalse(state["access_allowed"])
        self.assertEqual(state["redirect"], "extend")
        self.assertEqual(state["status"], "expired")

    def test_expired_plan_is_a_new_event_only_after_the_gap(self):
        now = utcnow()

        def new_event(expired_ago):
            return service.is_new_event(now - expired_ago, now)

        self.assertFalse(new_event(DAY))
        self.assertFalse(new_event(7 * DAY - HOUR))
        self.assertTrue(new_event(7 * DAY + HOUR))

    def test_cap_follows_the_setting(self):
        tenant_id = self._prep_tenant(paid_ago=8 * DAY)

        with patch.dict(self.app.config, {"GO_PREP_CAP_DAYS": 7}):
            state = service.get_billing_state(self._get_tenant(tenant_id))

        self.assertEqual(state["status"], "active")

    def test_active_subscription_wins_over_a_plan_not_started(self):
        tenant = self._get_tenant(
            self._prep_tenant(
                stripe_subscription_id="sub_1", stripe_subscription_status="active"
            )
        )

        state = service.get_billing_state(tenant)

        self.assertEqual(state["status"], "active")
        self.assertNotIn("plan_paid_days", state)
        self.assertIsNone(service.go_prep_state(tenant))

    def test_go_prep_state(self):
        tenant = self._get_tenant(self._prep_tenant())

        prep = service.go_prep_state(tenant)

        self.assertEqual(prep["plan_paid_days"], GO_DAYS)
        self.assertEqual(prep["plan_auto_start_at"], tenant["plan_paid_at"] + CAP)
        self.assertIsNone(service.go_prep_state({"_id": ObjectId()}))

    def test_gate_allows_writes_while_not_started(self):
        user_id = self._create_user(self._prep_tenant())
        user = get_resource_service("users").find_one(req=None, _id=user_id)

        with self.app.test_request_context("/api/items", method="POST"):
            flask.g.user = user
            billing._check_billing_gate()

    def test_gate_still_blocks_a_tenant_that_never_paid(self):
        user_id = self._create_user(self._create_tenant())
        user = get_resource_service("users").find_one(req=None, _id=user_id)

        with self.app.test_request_context("/api/items", method="POST"):
            flask.g.user = user
            with self.assertRaises(SuperdeskApiError) as raised:
                billing._check_billing_gate()

        self.assertEqual(raised.exception.payload["redirect"], "pricing")


class GoStartEndpointsTest(GoStartTestCase):
    def _call(self, method, path, user_id):
        response = getattr(self.client, method)(
            path, headers=self._auth_headers(user_id)
        )
        return response.status_code, json.loads(response.get_data(as_text=True))

    def test_status_reports_the_plan_not_started(self):
        scheduled = utcnow() + DAY
        tenant_id = self._prep_tenant(plan_scheduled_start=scheduled)
        user_id = self._create_user(tenant_id)

        with patch("liveblog.billing.service.resolve_extend_price_id") as resolve:
            status, data = self._call("get", "/api/billing/status", user_id)

        self.assertEqual(status, 200)
        self.assertEqual(data["tenant_id"], str(tenant_id))
        self.assertTrue(data["access_allowed"])
        self.assertEqual(data["status"], "scheduled")
        self.assertFalse(data["expires_soon"])
        self.assertIsNone(data["plan_expires_at"])
        self.assertNotIn("checkout_price_id", data)
        self.assertEqual(data["plan_paid_days"], GO_DAYS)
        self.assertIsNotNone(data["plan_scheduled_start"])
        self.assertIsNotNone(data["plan_auto_start_at"])
        resolve.assert_not_called()

    def test_status_reports_what_a_start_now_gives(self):
        tenant_id = self._prep_tenant(plan_scheduled_start=utcnow() + DAY)
        user_id = self._create_user(tenant_id)

        status, data = self._call("get", "/api/billing/status", user_id)

        self.assertEqual(status, 200)
        would_start = parse_api_date(data["would_start_at"])
        would_expire = parse_api_date(data["would_expire_at"])
        assert_close(self, would_start, utcnow())
        self.assertEqual(would_expire, would_start + GO_DAYS * DAY)

    def test_start_coverage_starts_once(self):
        tenant_id = self._prep_tenant()
        user_id = self._create_user(tenant_id)

        status, first = self._call("post", "/api/billing/start-coverage", user_id)
        tenant = self._get_tenant(tenant_id)
        again, second = self._call("post", "/api/billing/start-coverage", user_id)

        self.assertEqual((status, again), (200, 200))
        self.assertTrue(first["started"])
        self.assertFalse(second["started"])
        self.assertEqual(first["plan_expires_at"], second["plan_expires_at"])
        assert_close(self, tenant["plan_started_at"], utcnow())
        self.assertEqual(
            tenant["plan_expires_at"], tenant["plan_started_at"] + GO_DAYS * DAY
        )
        self.assertEqual(
            self._get_tenant(tenant_id)["plan_expires_at"], tenant["plan_expires_at"]
        )

    def test_start_coverage_after_a_due_start_keeps_that_start(self):
        scheduled = utcnow() - 2 * HOUR
        tenant_id = self._prep_tenant(paid_ago=DAY, plan_scheduled_start=scheduled)
        user_id = self._create_user(tenant_id)

        status, data = self._call("post", "/api/billing/start-coverage", user_id)

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(status, 200)
        self.assertEqual(tenant["plan_started_at"], tenant["plan_scheduled_start"])

    def test_start_coverage_needs_the_billing_privilege(self):
        tenant_id = self._prep_tenant()
        user_id = get_resource_service("users").post(
            [
                {
                    "username": "plain_" + uuid.uuid4().hex[:8],
                    "email": "plain_" + uuid.uuid4().hex[:8] + "@example.com",
                    "password": "securepass123",
                    "tenant_id": tenant_id,
                    "user_type": "user",
                    "privileges": {"posts": 1},
                }
            ]
        )[0]

        status, _ = self._call("post", "/api/billing/start-coverage", user_id)

        self.assertEqual(status, 403)
        self.assertIsNone(self._get_tenant(tenant_id).get("plan_started_at"))

    def test_start_coverage_without_a_paid_plan(self):
        user_id = self._create_user(self._create_tenant())

        status, _ = self._call("post", "/api/billing/start-coverage", user_id)

        self.assertEqual(status, 400)


@patch("liveblog.billing.tasks.send_email")
class GoStartTaskTest(GoStartTestCase):
    def _owner_email(self, tenant_id):
        user_id = self._create_user(tenant_id)
        return get_resource_service("users").find_one(req=None, _id=user_id)["email"]

    def _recipients(self, mock_send_email):
        return [
            call.kwargs["recipients"] for call in mock_send_email.delay.call_args_list
        ]

    def test_saves_due_starts(self, mock_send_email):
        scheduled = self._prep_tenant(
            paid_ago=DAY, plan_scheduled_start=utcnow() - HOUR
        )
        capped = self._prep_tenant(paid_ago=CAP + HOUR)
        waiting = self._prep_tenant()

        process_go_plan_starts()

        self.assertIsNotNone(self._get_tenant(scheduled).get("plan_expires_at"))
        self.assertIsNotNone(self._get_tenant(capped).get("plan_expires_at"))
        self.assertIsNone(self._get_tenant(waiting).get("plan_started_at"))
        mock_send_email.delay.assert_not_called()

    def test_warns_once_before_the_automatic_start(self, mock_send_email):
        tenant_id = self._prep_tenant(paid_ago=CAP - 2 * DAY)
        email = self._owner_email(tenant_id)

        process_go_plan_starts()
        process_go_plan_starts()

        self.assertEqual(self._recipients(mock_send_email), [[email]])
        kwargs = mock_send_email.delay.call_args.kwargs
        self.assertIn("start automatically", kwargs["text_body"])
        tenant = self._get_tenant(tenant_id)
        self.assertEqual(
            tenant["go_prep_warning_sent_for"], tenant["plan_paid_at"] + CAP
        )
        self.assertIsNone(tenant.get("plan_started_at"))

    def test_no_warning_outside_the_window(self, mock_send_email):
        self._owner_email(self._prep_tenant(paid_ago=CAP - 5 * DAY))

        process_go_plan_starts()

        mock_send_email.delay.assert_not_called()

    def test_no_warning_when_an_earlier_start_is_scheduled(self, mock_send_email):
        self._owner_email(
            self._prep_tenant(
                paid_ago=CAP - 2 * DAY, plan_scheduled_start=utcnow() + DAY
            )
        )

        process_go_plan_starts()

        mock_send_email.delay.assert_not_called()

    def test_no_warning_for_subscribers(self, mock_send_email):
        self._owner_email(
            self._prep_tenant(
                paid_ago=CAP - 2 * DAY,
                stripe_subscription_id="sub_1",
                stripe_subscription_status="active",
            )
        )

        process_go_plan_starts()

        mock_send_email.delay.assert_not_called()

    def test_expiry_reminder_is_silent_before_the_start(self, mock_send_email):
        from liveblog.billing.tasks import send_go_expiry_reminders

        self._owner_email(self._prep_tenant())

        send_go_expiry_reminders()

        mock_send_email.delay.assert_not_called()

    def test_does_nothing_when_billing_is_not_required(self, mock_send_email):
        tenant_id = self._prep_tenant(paid_ago=CAP + HOUR)

        with patch.dict(self.app.config, {"STRIPE_BILLING_REQUIRED": False}):
            process_go_plan_starts()

        self.assertIsNone(self._get_tenant(tenant_id).get("plan_started_at"))

    def test_is_scheduled_as_a_registered_task(self, mock_send_email):
        task_name = CELERY_BEAT_SCHEDULE["billing:go_plan_starts"]["task"]

        self.assertEqual(task_name, process_go_plan_starts.name)
        self.assertIn(task_name, celery.tasks)


def db_service_mock():
    db_service = MagicMock()
    db_service.get_existing_config = MagicMock()
    return db_service


class GoStartFromBlogTest(TenantAwareTestCase):
    @run_once
    def setup_test_case(self):
        self.app.config.update(
            {"LIVEBLOG_DEBUG": True, "DEBUG": False, "CELERY_ALWAYS_EAGER": True}
        )
        for lb_app in [core_app, tenants_app, blogs_app, syndication_app]:
            lb_app.init_app(self.app)

    def setUp(self):
        super().setUp()
        self.setup_test_case()
        config = patch.dict(self.app.config, {"STRIPE_BILLING_REQUIRED": True})
        config.start()
        self.addCleanup(config.stop)
        self.setup_tenant_and_user()
        self.app.features = FeaturesService(self.app, db_service_mock())
        self.app.features.current_sub_level = MagicMock(return_value="network")
        patchers = [
            patch("liveblog.blogs.blogs.publish_blog_embed_on_s3"),
            patch("liveblog.blogs.blogs.notify_members"),
            patch.object(self.app, "blog_cache", MagicMock(), create=True),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _set_tenant(self, **fields):
        tenants_service = get_resource_service("tenants")
        tenants_service.system_update(
            ObjectId(self.tenant_id),
            fields,
            tenants_service.find_one(req=None, _id=self.tenant_id),
        )

    def _tenant(self):
        return get_resource_service("tenants").find_one(req=None, _id=self.tenant_id)

    def _prep(self, **fields):
        self._set_tenant(
            subscription_level="liveblog-go",
            plan_paid_at=utcnow() - HOUR,
            plan_paid_days=GO_DAYS,
            **fields
        )

    def _create_blog(self, start_date=None):
        blogs = get_resource_service("blogs")
        blog_id = blogs.post([{"title": "Go blog", "start_date": start_date}])[0]
        return blogs.find_one(req=None, _id=blog_id)

    def _blog(self, blog_id):
        return get_resource_service("blogs").find_one(req=None, _id=blog_id)

    def _update_blog(self, blog, start_date):
        blogs = get_resource_service("blogs")
        blogs.patch(blog["_id"], {"start_date": start_date})

    def test_future_start_date_schedules_the_start(self):
        self._prep()
        start = utcnow() + 2 * DAY

        self._create_blog(start)

        assert_close(self, self._tenant()["plan_scheduled_start"], start)

    def test_updating_the_start_date_moves_the_schedule(self):
        self._prep()
        blog = self._create_blog()
        self.assertIsNone(self._tenant().get("plan_scheduled_start"))

        start = utcnow() + 5 * DAY
        # Dates parsed from a request may come without a timezone.
        self._update_blog(blog, start.replace(tzinfo=None))

        assert_close(self, self._tenant()["plan_scheduled_start"], start)

    def test_past_start_date_clears_the_schedule(self):
        self._prep(plan_scheduled_start=utcnow() + DAY)
        blog = self._create_blog(utcnow() + DAY)

        self._update_blog(blog, utcnow() - HOUR)

        tenant = self._tenant()
        self.assertIsNone(tenant.get("plan_scheduled_start"))
        self.assertIsNone(tenant.get("plan_started_at"))

    def test_start_date_after_the_cap_is_saved_without_a_schedule(self):
        self._prep()
        blog = self._create_blog()
        start = utcnow() + CAP + DAY

        self._update_blog(blog, start)

        assert_close(self, self._blog(blog["_id"])["start_date"], start)
        self.assertIsNone(self._tenant().get("plan_scheduled_start"))

    def test_start_date_after_the_start_is_ignored(self):
        started = utcnow() - HOUR
        self._prep(plan_started_at=started, plan_expires_at=started + GO_DAYS * DAY)
        blog = self._create_blog()

        self._update_blog(blog, utcnow() + 2 * DAY)

        tenant = self._tenant()
        self.assertIsNone(tenant.get("plan_scheduled_start"))
        self.assertEqual(tenant["plan_expires_at"], started + GO_DAYS * DAY)

    def test_tenant_without_a_go_plan_is_untouched(self):
        self._create_blog(utcnow() + CAP + DAY)

        self.assertIsNone(self._tenant().get("plan_scheduled_start"))

    def test_nothing_happens_without_billing(self):
        self._prep()

        with patch.dict(self.app.config, {"STRIPE_BILLING_REQUIRED": False}):
            self._create_blog(utcnow() + CAP + DAY)

        self.assertIsNone(self._tenant().get("plan_scheduled_start"))

    def test_start_date_after_the_cap_is_saved_on_create_without_a_schedule(self):
        self._prep()

        blog = self._create_blog(utcnow() + CAP + DAY)

        self.assertIsNotNone(blog)
        self.assertIsNone(self._tenant().get("plan_scheduled_start"))

    def test_resaving_a_start_date_that_passed_keeps_the_schedule(self):
        scheduled = utcnow() - HOUR
        self._set_tenant(
            subscription_level="liveblog-go",
            plan_paid_at=utcnow() - DAY,
            plan_paid_days=GO_DAYS,
            plan_scheduled_start=scheduled,
        )
        blog = self._create_blog(scheduled)

        self._update_blog(blog, scheduled)

        assert_close(self, self._tenant()["plan_scheduled_start"], scheduled)

    def _set_status(self, blog, status):
        get_resource_service("blogs").patch(blog["_id"], {"blog_status": status})

    def _scheduled(self):
        return self._tenant().get("plan_scheduled_start")

    def test_archiving_the_blog_clears_the_schedule(self):
        self._prep()
        blog = self._create_blog(utcnow() + 2 * DAY)

        self._set_status(blog, "closed")

        self.assertIsNone(self._scheduled())

    def test_deleting_the_blog_clears_the_schedule(self):
        self._prep()
        blog = self._create_blog(utcnow() + 2 * DAY)

        self._set_status(blog, "deleted")

        self.assertIsNone(self._scheduled())

    def test_reopening_a_blog_schedules_its_start_again(self):
        self._prep()
        start = utcnow() + 2 * DAY
        blog = self._create_blog(start)
        self._set_status(blog, "closed")

        self._set_status(blog, "open")

        assert_close(self, self._scheduled(), start)

    def test_archiving_falls_back_to_the_next_open_blog(self):
        self._prep()
        first = self._create_blog(utcnow() + 2 * DAY)
        later = utcnow() + 5 * DAY
        self._create_blog(later)

        self._set_status(first, "closed")

        assert_close(self, self._scheduled(), later)

    def test_earliest_open_blog_wins(self):
        self._prep()
        earliest = utcnow() + 2 * DAY
        first = self._create_blog(earliest)
        later = utcnow() + 5 * DAY
        self._create_blog(later)
        assert_close(self, self._scheduled(), earliest)

        self._update_blog(first, utcnow() + 7 * DAY)

        assert_close(self, self._scheduled(), later)

    def test_saving_a_blog_with_its_default_start_keeps_the_schedule(self):
        self._prep()
        start = utcnow() + 2 * DAY
        self._create_blog(start)
        other = self._create_blog()

        self._update_blog(other, other["start_date"])

        assert_close(self, self._scheduled(), start)

    def test_other_tenants_blogs_are_ignored(self):
        self._prep()
        self.app.data.driver.db["blogs"].insert_one(
            {
                "title": "Other",
                "tenant_id": ObjectId(),
                "blog_status": "open",
                "start_date": utcnow() + DAY,
            }
        )

        service.recompute_scheduled_start(self.tenant_id)

        self.assertIsNone(self._scheduled())

    def test_first_purchase_picks_up_a_start_set_before_paying(self):
        start = utcnow() + 3 * DAY
        self._create_blog(start)
        self._create_blog(utcnow() + CAP + DAY)

        service.fulfil_time_limited_plan(
            self.tenant_id, "cs_first", "liveblog-go", "price_go", GO_DAYS
        )

        assert_close(self, self._scheduled(), start)

    def test_returning_purchase_picks_up_the_start_of_a_new_blog(self):
        expired_at = utcnow() - 8 * DAY
        self._set_tenant(
            subscription_level="liveblog-go",
            plan_paid_at=expired_at - 2 * GO_DAYS * DAY,
            plan_paid_days=GO_DAYS,
            plan_started_at=expired_at - GO_DAYS * DAY,
            plan_expires_at=expired_at,
            plan_scheduled_start=expired_at - GO_DAYS * DAY,
        )
        start = utcnow() + 3 * DAY
        self._create_blog(start)

        service.fulfil_time_limited_plan(
            self.tenant_id, "cs_return", "liveblog-go", "price_go", GO_DAYS
        )

        tenant = self._tenant()
        self.assertIsNone(tenant.get("plan_started_at"))
        assert_close(self, tenant["plan_scheduled_start"], start)
        self.assertEqual(service.get_billing_state(tenant)["status"], "scheduled")

    def test_first_purchase_ignores_a_start_after_the_cap(self):
        self._create_blog(utcnow() + CAP + DAY)

        service.fulfil_time_limited_plan(
            self.tenant_id, "cs_first", "liveblog-go", "price_go", GO_DAYS
        )

        tenant = self._tenant()
        self.assertEqual(tenant["plan_paid_days"], GO_DAYS)
        self.assertIsNone(tenant.get("plan_scheduled_start"))


@patch("liveblog.billing.tasks.send_email")
class GoStartSubscriberTest(GoStartTestCase):
    """An active subscription pauses the wait of a paid, not started plan."""

    def _subscribed_prep_tenant(self, **fields):
        return self._prep_tenant(
            paid_ago=CAP + 10 * DAY,
            plan_scheduled_start=utcnow() - 5 * DAY,
            stripe_subscription_id="sub_1",
            stripe_subscription_status="active",
            **fields
        )

    def _assert_waiting_from_now(self, tenant_id):
        tenant = self._get_tenant(tenant_id)
        self.assertIsNone(tenant.get("plan_started_at"))
        self.assertIsNone(tenant.get("plan_scheduled_start"))
        assert_close(self, tenant["plan_paid_at"], utcnow())
        state = service.get_billing_state(tenant)
        self.assertEqual(state["status"], "scheduled")
        self.assertTrue(state["access_allowed"])
        self.assertEqual(state["plan_paid_days"], GO_DAYS)
        assert_close(self, state["plan_auto_start_at"], utcnow() + CAP)

    def test_task_does_not_start_a_subscriber(self, mock_send_email):
        tenant_id = self._subscribed_prep_tenant()
        self._create_user(tenant_id)

        process_go_plan_starts()

        self.assertIsNone(self._get_tenant(tenant_id).get("plan_started_at"))
        mock_send_email.delay.assert_not_called()

    def test_billing_state_does_not_start_a_subscriber(self, mock_send_email):
        tenant_id = self._subscribed_prep_tenant()

        state = service.get_billing_state(self._get_tenant(tenant_id))

        self.assertEqual(state["status"], "active")
        self.assertIsNone(service.resolve_plan_expiry(self._get_tenant(tenant_id)))
        self.assertIsNone(self._get_tenant(tenant_id).get("plan_started_at"))

    def test_purchase_while_subscribed_adds_paid_days(self, mock_send_email):
        tenant_id = self._subscribed_prep_tenant()

        self.assertTrue(self._fulfil(tenant_id, "cs_more"))

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["plan_paid_days"], 2 * GO_DAYS)
        self.assertIsNone(tenant.get("plan_started_at"))

    def test_canceled_subscription_restarts_the_wait(self, mock_send_email):
        tenant_id = self._subscribed_prep_tenant()

        service.reset_tenant_subscription(tenant_id)

        self._assert_waiting_from_now(tenant_id)
        process_go_plan_starts()
        self.assertIsNone(self._get_tenant(tenant_id).get("plan_started_at"))

    def test_canceled_subscription_gives_back_the_go_level(self, mock_send_email):
        tenant_id = self._subscribed_prep_tenant(subscription_level="solo")

        service.reset_tenant_subscription(tenant_id)
        self.assertEqual(
            self._get_tenant(tenant_id)["subscription_level"], "liveblog-go"
        )
        # Stripe can send the deletion again, or after the status already left
        # the active ones.
        service.reset_tenant_subscription(tenant_id)
        self.assertEqual(
            self._get_tenant(tenant_id)["subscription_level"], "liveblog-go"
        )

    def test_canceled_subscription_without_paid_days_is_solo(self, mock_send_email):
        tenant_id = self._create_tenant(
            subscription_level="team",
            stripe_subscription_id="sub_1",
            stripe_subscription_status="active",
        )

        service.reset_tenant_subscription(tenant_id)

        self.assertEqual(self._get_tenant(tenant_id)["subscription_level"], "solo")

    def test_subscription_leaving_active_gives_back_the_go_level(self, mock_send_email):
        tenant_id = self._subscribed_prep_tenant(subscription_level="solo")

        service.update_tenant_subscription(
            tenant_id,
            {
                "id": "sub_1",
                "status": "unpaid",
                "items": {
                    "data": [
                        {
                            "price": {
                                "product": {"metadata": {"subscription_level": "solo"}}
                            }
                        }
                    ]
                },
            },
        )

        self.assertEqual(
            self._get_tenant(tenant_id)["subscription_level"], "liveblog-go"
        )

    def test_subscription_update_out_of_active_restarts_the_wait(self, mock_send_email):
        tenant_id = self._subscribed_prep_tenant()

        service.update_tenant_subscription(
            tenant_id, {"id": "sub_1", "status": "incomplete_expired"}
        )

        self._assert_waiting_from_now(tenant_id)

    def test_subscription_end_picks_up_a_future_blog_start(self, mock_send_email):
        tenant_id = self._subscribed_prep_tenant()
        start = utcnow() + 2 * DAY
        self.app.data.driver.db["blogs"].insert_one(
            {"tenant_id": tenant_id, "blog_status": "open", "start_date": start}
        )

        service.reset_tenant_subscription(tenant_id)

        assert_close(self, self._get_tenant(tenant_id)["plan_scheduled_start"], start)

    def test_subscription_still_active_keeps_the_wait_paused(self, mock_send_email):
        tenant_id = self._subscribed_prep_tenant()
        paid_at = self._get_tenant(tenant_id)["plan_paid_at"]

        service.update_tenant_subscription(
            tenant_id, {"id": "sub_1", "status": "past_due"}
        )

        tenant = self._get_tenant(tenant_id)
        self.assertEqual(tenant["plan_paid_at"], paid_at)
        self.assertIsNone(tenant.get("plan_started_at"))

    def test_start_coverage_by_a_subscriber_counts_from_now(self, mock_send_email):
        tenant_id = self._subscribed_prep_tenant()

        expires_at, started = service.start_coverage(tenant_id, "requested")

        self.assertTrue(started)
        assert_close(self, expires_at, utcnow() + GO_DAYS * DAY)
