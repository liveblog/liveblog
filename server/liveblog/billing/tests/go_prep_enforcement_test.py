"""
Tests for what a LiveBlog Go tenant may show readers before its paid days
start: one post going live and five edits to live posts, then the plan starts
after the user confirms (or directly, when nobody can confirm).
"""
import datetime
import json
import uuid
from unittest.mock import MagicMock, patch

import flask

from bson import ObjectId
from superdesk import get_resource_service
from superdesk.privilege import get_privilege_list
from superdesk.utc import utcnow

import liveblog.blogs as blogs_app
import liveblog.client_modules as client_modules_app
import liveblog.items as items_app
import liveblog.liveblog_users as liveblog_users_app
import liveblog.polls as polls_app
import liveblog.posts as posts_app
import liveblog.syndication as syndication_app
from liveblog.billing import prep, service
from liveblog.billing.tasks import process_go_plan_starts
from liveblog.billing.tests.go_extend_test import GO_DAYS, HOUR, GoTestCase
from liveblog.client_modules.client_modules import voting_blueprint
from liveblog.common import run_once
from liveblog.posts import utils as post_utils
from liveblog.posts.tasks import notify_scheduled_post
from liveblog.syndication.syndication import syndication_blueprint
import settings

CONFIRM = {prep.CONFIRM_HEADER: prep.CONFIRM_VALUE}


class Clock:
    """Stands in for ``prep.utcnow`` so edits can be spaced past the window."""

    def __init__(self):
        self.offset = datetime.timedelta()

    def __call__(self):
        return utcnow() + self.offset

    def advance(self, delta=prep.EDIT_WINDOW + datetime.timedelta(seconds=1)):
        self.offset += delta


class GoPrepTestCase(GoTestCase):
    @run_once
    def setup_prep_apps(self):
        for lb_app in [
            blogs_app,
            posts_app,
            items_app,
            polls_app,
            syndication_app,
            client_modules_app,
            liveblog_users_app,
        ]:
            lb_app.init_app(self.app)
        self.app.register_blueprint(voting_blueprint)
        if "syndication" not in self.app.blueprints:
            self.app.register_blueprint(syndication_blueprint)

    def setUp(self):
        super().setUp()
        self.setup_prep_apps()
        self.app.blog_cache = MagicMock()
        for target in (
            "liveblog.posts.posts.update_post_blog_embed",
            "liveblog.posts.tasks.update_post_blog_embed",
        ):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.clock = Clock()
        clock = patch("liveblog.billing.prep.utcnow", self.clock)
        clock.start()
        self.addCleanup(clock.stop)

        self.tenant_id = self._create_tenant(
            subscription_level="liveblog-go",
            plan_paid_at=utcnow() - HOUR,
            plan_paid_days=GO_DAYS,
            plan_price_id="price_go",
        )
        self.user_id = self._create_user(self.tenant_id)
        self.headers = self._auth_headers(self.user_id)
        self.blog_id = self.app.data.insert(
            "blogs",
            [
                {
                    "title": "Go blog",
                    "blog_status": "open",
                    "tenant_id": self.tenant_id,
                    "members": [],
                    "posts_order_sequence": 0,
                }
            ],
        )[0]

    def _tenant(self):
        return self._get_tenant(self.tenant_id)

    def _new_request(self):
        """Test requests share the test's app context, and so ``flask.g``,
        where a real request starts empty."""
        for name in ("user", "role", "tenant_cached"):
            flask.g.pop(name, None)

    def _request(self, method, url, data=None, headers=None, etag=None):
        self._new_request()
        all_headers = dict(self.headers)
        all_headers.update(headers or {})
        if etag:
            all_headers["If-Match"] = etag
        return getattr(self.client, method)(
            url, data=json.dumps(data or {}), headers=all_headers
        )

    def _item(self, text):
        response = self._request(
            "post",
            "/api/items",
            {"text": text, "item_type": "text", "blog": str(self.blog_id)},
        )
        self.assertEqual(response.status_code, 201, response.data)
        return json.loads(response.data)

    def _poll(self, question):
        response = self._request(
            "post",
            "/api/polls",
            {
                "blog": str(self.blog_id),
                "poll_body": {
                    "question": question,
                    "answers": [{"option": "Yes"}, {"option": "No"}],
                },
            },
        )
        self.assertEqual(response.status_code, 201, response.data)
        return json.loads(response.data)

    def _groups(self, *items):
        refs = []
        for item in items:
            ref = {"residRef": item["_id"]}
            if item.get("particular_type") == "poll":
                ref.update(location="polls", type="poll")
            refs.append(ref)
        return [
            {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
            {"id": "main", "refs": refs, "role": "grpRole:Main"},
        ]

    def _new_post(self, text="Hello", headers=None, **fields):
        doc = {
            "blog": str(self.blog_id),
            "post_status": "open",
            "groups": self._groups(self._item(text)),
        }
        doc.update(fields)
        return self._request("post", "/api/posts", doc, headers)

    def _publish(self, text="Hello", **fields):
        response = self._new_post(text, **fields)
        self.assertEqual(response.status_code, 201, response.data)
        return self._post(json.loads(response.data)["_id"])

    def _post(self, post_id):
        return get_resource_service("posts").find_one(req=None, _id=post_id)

    def _patch_post(self, post, updates, headers=None):
        return self._request(
            "patch", "/api/posts/" + post["_id"], updates, headers, post["_etag"]
        )

    def _publish_with(self, *items):
        response = self._request(
            "post",
            "/api/posts",
            {
                "blog": str(self.blog_id),
                "post_status": "open",
                "groups": self._groups(*items),
            },
        )
        self.assertEqual(response.status_code, 201, response.data)
        return self._post(json.loads(response.data)["_id"])

    def _edit(self, post, text, headers=None, *extra_items):
        """Save a post like the editor does: new items, then the post PATCH."""
        groups = self._groups(self._item(text), *extra_items)
        return self._patch_post(self._post(post["_id"]), {"groups": groups}, headers)

    def _plain_user_headers(self):
        """A user with every privilege but billing."""
        privileges = {
            privilege["name"]: 1
            for privilege in get_privilege_list()
            if privilege["name"] != prep.BILLING_PRIVILEGE
        }
        user_id = get_resource_service("users").post(
            [
                {
                    "username": "plain_" + uuid.uuid4().hex[:8],
                    "email": "plain_" + uuid.uuid4().hex[:8] + "@example.com",
                    "password": "securepass123",
                    "tenant_id": self.tenant_id,
                    "user_type": "user",
                    "privileges": privileges,
                }
            ]
        )[0]
        self.app.data.driver.db["blogs"].update_one(
            {"_id": self.blog_id}, {"$push": {"members": {"user": ObjectId(user_id)}}}
        )
        return self._auth_headers(ObjectId(user_id))

    def _assert_coverage_required(self, response, reason, can_start=True):
        self.assertEqual(response.status_code, 409, response.data)
        issues = json.loads(response.data)["_issues"]
        self.assertEqual(issues["billing_error"], prep.ERROR_CODE)
        self.assertEqual(issues["reason"], reason)
        self.assertEqual(issues["can_start"], can_start)
        self.assertEqual(issues["plan_paid_days"], GO_DAYS)
        would_expire = datetime.datetime.fromisoformat(issues["would_expire_at"])
        expected = self.clock() + datetime.timedelta(days=GO_DAYS)
        self.assertLess(abs(would_expire - expected), datetime.timedelta(minutes=1))
        self.assertTrue(service.is_awaiting_start(self._tenant()))

    def _assert_started(self):
        tenant = self._tenant()
        self.assertIsNotNone(tenant.get("plan_started_at"))
        self.assertIsNotNone(tenant.get("plan_expires_at"))


class GoPrepPublishTest(GoPrepTestCase):
    def test_first_publish_allowed(self):
        post = self._publish()

        tenant = self._tenant()
        self.assertEqual(tenant["go_prep_published_posts"], 1)
        self.assertEqual(tenant["go_prep_post_ids"], [post["_id"]])
        self.assertTrue(service.is_awaiting_start(tenant))

    def test_second_publish_needs_confirm_then_starts_plan(self):
        self._publish()

        self._assert_coverage_required(self._new_post("Second"), "second_post")

        response = self._new_post("Second", headers=CONFIRM)
        self.assertEqual(response.status_code, 201, response.data)
        self._assert_started()

        # Once started nothing is counted or refused.
        self.assertEqual(self._new_post("Third").status_code, 201)
        self.assertEqual(self._tenant()["go_prep_published_posts"], 1)

    def test_confirm_within_allowance_does_not_start(self):
        item = self._request(
            "post",
            "/api/items",
            {"text": "Text", "item_type": "text", "blog": str(self.blog_id)},
            CONFIRM,
        )
        self.assertEqual(item.status_code, 201)
        response = self._new_post(headers=CONFIRM)

        self.assertEqual(response.status_code, 201)
        self.assertTrue(service.is_awaiting_start(self._tenant()))

    def test_drafts_do_not_count(self):
        self._new_post(post_status="draft")
        self._new_post(post_status="draft")

        self.assertNotIn("go_prep_published_posts", self._tenant())

    def test_publishing_a_draft_counts(self):
        self._publish()
        draft = self._post(json.loads(self._new_post(post_status="draft").data)["_id"])

        response = self._patch_post(draft, {"post_status": "open"})

        self._assert_coverage_required(response, "second_post")

    def test_delete_then_publish_new_counts(self):
        post = self._publish()
        response = self._patch_post(post, {"deleted": True})
        self.assertEqual(response.status_code, 200, response.data)

        self._assert_coverage_required(self._new_post("New"), "second_post")

    def test_unpublish_and_republish_counts_an_edit(self):
        post = self._publish()

        response = self._patch_post(post, {"post_status": "draft"})
        self.assertEqual(response.status_code, 200, response.data)
        self.clock.advance()
        response = self._patch_post(self._post(post["_id"]), {"post_status": "open"})
        self.assertEqual(response.status_code, 200, response.data)

        tenant = self._tenant()
        self.assertEqual(tenant["go_prep_published_posts"], 1)
        self.assertEqual(tenant["go_prep_edits"], 1)
        self.assertEqual(response.headers[prep.EDITS_REMAINING_HEADER], "4")

    def test_second_request_publishing_the_same_post_costs_nothing(self):
        draft = self._post(json.loads(self._new_post(post_status="draft").data)["_id"])
        # Read by a second request that publishes the same draft at once.
        tenant_before = self._tenant()

        response = self._patch_post(draft, {"post_status": "open"})
        self.assertEqual(response.status_code, 200, response.data)
        prep._count_publish(tenant_before, draft["_id"], None)

        tenant = self._tenant()
        self.assertEqual(tenant["go_prep_published_posts"], 1)
        self.assertNotIn("go_prep_edits", tenant)

    def test_multi_post_request_past_the_limit_counts_nothing(self):
        self.app.config["GO_PREP_MAX_POSTS"] = 3
        self.addCleanup(self.app.config.pop, "GO_PREP_MAX_POSTS")
        self._publish()

        def docs(count):
            return [
                {
                    "blog": str(self.blog_id),
                    "post_status": "open",
                    "groups": self._groups(self._item("Bulk")),
                }
                for _ in range(count)
            ]

        self._assert_coverage_required(
            self._request("post", "/api/posts", docs(3)), "second_post"
        )
        self.assertEqual(self._tenant()["go_prep_published_posts"], 1)

        response = self._request("post", "/api/posts", docs(2))
        self.assertEqual(response.status_code, 201, response.data)
        tenant = self._tenant()
        self.assertEqual(tenant["go_prep_published_posts"], 3)
        self.assertEqual(len(tenant["go_prep_post_ids"]), 3)
        self.assertTrue(service.is_awaiting_start(tenant))

    def test_multi_post_request_confirmed_starts_the_plan(self):
        self._publish()
        docs = [
            {
                "blog": str(self.blog_id),
                "post_status": "open",
                "groups": self._groups(self._item(text)),
            }
            for text in ("One", "Two")
        ]

        response = self._request("post", "/api/posts", docs, CONFIRM)

        self.assertEqual(response.status_code, 201, response.data)
        self._assert_started()
        self.assertEqual(self._tenant()["go_prep_published_posts"], 1)

    def test_user_without_billing_privilege_cannot_confirm(self):
        self._publish()
        self.headers = self._plain_user_headers()

        response = self._new_post("Second", headers=CONFIRM)

        self._assert_coverage_required(response, "second_post", can_start=False)
        self.assertEqual(self._tenant()["go_prep_published_posts"], 1)

    def test_billing_status_shows_counters(self):
        self._publish()

        self._new_request()
        response = self.client.get("/api/billing/status", headers=self.headers)

        data = json.loads(response.data)
        self.assertEqual(data["status"], "scheduled")
        self.assertEqual(data["prep_posts_published"], 1)
        self.assertEqual(data["prep_edits_used"], 0)
        self.assertEqual(data["prep_max_posts"], 1)
        self.assertEqual(data["prep_free_edits"], 5)


class GoPrepEditTest(GoPrepTestCase):
    def test_five_free_edits_then_confirm(self):
        post = self._publish("v0")

        for number in range(1, 6):
            self.clock.advance()
            response = self._edit(post, "v{}".format(number))
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(
                response.headers[prep.EDITS_REMAINING_HEADER], str(5 - number)
            )

        self.clock.advance()
        self._assert_coverage_required(self._edit(post, "v6"), "edit_limit")
        self.assertEqual(self._tenant()["go_prep_edits"], 5)

        response = self._edit(post, "v6", CONFIRM)
        self.assertEqual(response.status_code, 200, response.data)
        self._assert_started()

    def test_no_op_save_does_not_count(self):
        post = self._publish("Same")
        self.clock.advance()

        response = self._edit(post, "Same")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("go_prep_edits", self._tenant())
        self.assertNotIn(prep.EDITS_REMAINING_HEADER, response.headers)

    def test_metadata_changes_do_not_count(self):
        post = self._publish()
        self.clock.advance()

        for updates in ({"sticky": True}, {"lb_highlight": True}, {"order": 5.0}):
            response = self._patch_post(self._post(post["_id"]), updates)
            self.assertEqual(response.status_code, 200, response.data)

        self.assertNotIn("go_prep_edits", self._tenant())

    def test_editor_save_with_poll_counts_once(self):
        poll = self._poll("Question?")
        post_response = self._request(
            "post",
            "/api/posts",
            {
                "blog": str(self.blog_id),
                "post_status": "open",
                "groups": self._groups(self._item("Text"), poll),
            },
        )
        self.assertEqual(post_response.status_code, 201, post_response.data)
        post = self._post(json.loads(post_response.data)["_id"])
        self.clock.advance()

        poll_response = self._request(
            "patch",
            "/api/polls/" + poll["_id"],
            {
                "poll_body": {
                    "question": "New question?",
                    "answers": poll["poll_body"]["answers"],
                }
            },
            etag=poll["_etag"],
        )
        self.assertEqual(poll_response.status_code, 200, poll_response.data)
        self.assertEqual(poll_response.headers[prep.EDITS_REMAINING_HEADER], "4")

        post_response = self._edit(post, "New text", None, poll)
        self.assertEqual(post_response.status_code, 200, post_response.data)
        self.assertEqual(post_response.headers[prep.EDITS_REMAINING_HEADER], "4")

        self.assertEqual(self._tenant()["go_prep_edits"], 1)

    def test_poll_patch_past_the_limit_is_refused_first(self):
        poll = self._poll("Question?")
        self._request(
            "post",
            "/api/posts",
            {
                "blog": str(self.blog_id),
                "post_status": "open",
                "groups": self._groups(poll),
            },
        )
        get_resource_service("tenants").system_update(
            self.tenant_id, {"go_prep_edits": 5}, self._tenant()
        )
        self.clock.advance()

        response = self._request(
            "patch",
            "/api/polls/" + poll["_id"],
            {
                "poll_body": {
                    "question": "Changed?",
                    "answers": poll["poll_body"]["answers"],
                }
            },
            etag=poll["_etag"],
        )

        self._assert_coverage_required(response, "edit_limit")
        stored = get_resource_service("polls").find_one(req=None, _id=poll["_id"])
        self.assertEqual(stored["poll_body"]["question"], "Question?")

    def test_direct_item_patch_on_a_live_post_counts(self):
        item = self._item("Text")
        self._request(
            "post",
            "/api/posts",
            {
                "blog": str(self.blog_id),
                "post_status": "open",
                "groups": self._groups(item),
            },
        )
        self.clock.advance()

        response = self._request(
            "patch",
            "/api/items/" + item["_id"],
            {"text": "Changed"},
            etag=item["_etag"],
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self._tenant()["go_prep_edits"], 1)

    def test_item_of_another_blog_shown_by_a_live_post_counts(self):
        other_blog = self.app.data.insert(
            "blogs",
            [{"title": "Other", "blog_status": "open", "tenant_id": self.tenant_id}],
        )[0]
        response = self._request(
            "post",
            "/api/items",
            {"text": "Text", "item_type": "text", "blog": str(other_blog)},
        )
        item = json.loads(response.data)
        self._publish_with(item)
        self.clock.advance()

        response = self._request(
            "patch",
            "/api/items/" + item["_id"],
            {"text": "Changed"},
            etag=item["_etag"],
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self._tenant()["go_prep_edits"], 1)

    def test_moving_an_item_to_another_blog_counts(self):
        other_blog = self.app.data.insert(
            "blogs",
            [{"title": "Other", "blog_status": "open", "tenant_id": self.tenant_id}],
        )[0]
        item = self._item("Text")
        self._publish_with(item)
        self.clock.advance()

        response = self._request(
            "patch",
            "/api/items/" + item["_id"],
            {"blog": str(other_blog)},
            etag=item["_etag"],
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self._tenant()["go_prep_edits"], 1)

    def test_resending_the_same_blog_does_not_count(self):
        item = self._item("Text")
        self._publish_with(item)
        self.clock.advance()

        response = self._request(
            "patch",
            "/api/items/" + item["_id"],
            {"blog": str(self.blog_id), "text": "Text"},
            etag=item["_etag"],
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("go_prep_edits", self._tenant())

    def test_item_patch_in_another_tenant_post_does_not_count(self):
        item = self._item("Text")
        self._publish_with(item)
        other_tenant = self._create_tenant(name="Other")
        self.app.data.driver.db["archive"].update_many(
            {"particular_type": "post", "blog": self.blog_id},
            {"$set": {"tenant_id": other_tenant}},
        )
        self.clock.advance()

        response = self._request(
            "patch",
            "/api/items/" + item["_id"],
            {"text": "Changed"},
            etag=item["_etag"],
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("go_prep_edits", self._tenant())

    def test_item_patch_outside_a_live_post_does_not_count(self):
        item = self._item("Text")

        response = self._request(
            "patch",
            "/api/items/" + item["_id"],
            {"text": "Changed"},
            etag=item["_etag"],
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("go_prep_edits", self._tenant())

    def test_reader_poll_vote_does_not_count(self):
        poll = self._poll("Question?")
        post = self._publish_with(poll)
        self.clock.advance()

        self._new_request()
        hooks = ("check_new_posts", "check_post_update", "check_item_update")
        spies = {
            name: patch.object(prep, name, wraps=getattr(prep, name)) for name in hooks
        }
        mocks = {name: spy.start() for name, spy in spies.items()}
        for spy in spies.values():
            self.addCleanup(spy.stop)
        resave = patch.object(
            post_utils,
            "update_associated_post",
            wraps=post_utils.update_associated_post,
        )
        update_associated_post = resave.start()
        self.addCleanup(resave.stop)
        response = self.client.post(
            "/api/client_poll_vote/" + poll["_id"],
            data=json.dumps({"option_selected": "Yes"}),
            headers={"Content-Type": "application/json"},
        )

        self.assertEqual(response.status_code, 201, response.data)
        stored = get_resource_service("polls").find_one(req=None, _id=poll["_id"])
        self.assertEqual(stored["poll_body"]["answers"][0]["votes"], 1)
        # The vote saves the post too, through the reader service.
        update_associated_post.assert_called_once_with(post["blog"], poll["_id"])
        for name, mock in mocks.items():
            self.assertFalse(mock.called, name)
        self.assertNotIn("go_prep_edits", self._tenant())


class GoPrepRescheduleTest(GoPrepTestCase):
    def _later(self):
        return (self.clock() + HOUR).strftime("%Y-%m-%dT%H:%M:%S+0000")

    def test_edits_of_a_rescheduled_counted_post_count(self):
        poll = self._poll("Question?")
        item = self._item("Text")
        post = self._publish_with(item, poll)
        self.clock.advance()

        response = self._patch_post(
            post,
            {
                "groups": self._groups(self._item("New"), poll),
                "published_date": self._later(),
            },
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self._tenant()["go_prep_edits"], 1)
        self.assertFalse(prep.is_live(self._post(post["_id"]), self.clock()))

        self.clock.advance()
        response = self._edit(self._post(post["_id"]), "Newer", None, poll)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self._tenant()["go_prep_edits"], 2)

        self.clock.advance()
        poll = get_resource_service("polls").find_one(req=None, _id=poll["_id"])
        response = self._request(
            "patch",
            "/api/polls/" + str(poll["_id"]),
            {
                "poll_body": {
                    "question": "Changed?",
                    "answers": poll["poll_body"]["answers"],
                }
            },
            etag=poll["_etag"],
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self._tenant()["go_prep_edits"], 3)

    def test_item_patch_of_a_rescheduled_counted_post_counts(self):
        item = self._item("Text")
        post = self._publish_with(item)
        self.clock.advance()
        response = self._patch_post(post, {"published_date": self._later()})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("go_prep_edits", self._tenant())

        response = self._request(
            "patch",
            "/api/items/" + item["_id"],
            {"text": "Changed"},
            etag=item["_etag"],
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self._tenant()["go_prep_edits"], 1)

    def test_rescheduled_post_going_live_again_costs_nothing(self):
        post = self._publish()
        self.clock.advance()
        response = self._patch_post(post, {"published_date": self._later()})
        self.assertEqual(response.status_code, 200, response.data)
        post = self._post(post["_id"])

        self.clock.advance(2 * HOUR)
        notify_scheduled_post(
            {"_id": post["_id"], "blog": post["blog"]}, post["published_date"]
        )

        tenant = self._tenant()
        self.assertEqual(tenant["go_prep_published_posts"], 1)
        self.assertNotIn("go_prep_edits", tenant)

    def test_edits_of_an_uncounted_scheduled_post_are_free(self):
        published = (self.clock() + HOUR).strftime("%Y-%m-%dT%H:%M:%S+0000")
        post = self._publish("Later", published_date=published)
        self.clock.advance()

        response = self._edit(post, "Changed")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("go_prep_edits", self._tenant())


class GoPrepPollTest(GoPrepTestCase):
    def _live_poll(self, **poll_body):
        response = self._request(
            "post",
            "/api/polls",
            {
                "blog": str(self.blog_id),
                "poll_body": dict(
                    question="Question?",
                    answers=[{"option": "Yes"}, {"option": "No"}],
                    **poll_body
                ),
            },
        )
        poll = json.loads(response.data)
        self._request(
            "post",
            "/api/posts",
            {
                "blog": str(self.blog_id),
                "post_status": "open",
                "groups": self._groups(poll),
            },
        )
        return poll

    def test_unchanged_poll_with_a_deadline_does_not_count(self):
        deadline = (utcnow() + HOUR).replace(microsecond=0)
        poll = self._live_poll(active_until=deadline.strftime("%Y-%m-%dT%H:%M:%S+0000"))
        self.clock.advance()

        response = self._request(
            "patch",
            "/api/polls/" + poll["_id"],
            {"poll_body": poll["poll_body"]},
            etag=poll["_etag"],
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("go_prep_edits", self._tenant())
        self.assertNotIn(prep.EDITS_REMAINING_HEADER, response.headers)


class GoPrepCorsTest(GoPrepTestCase):
    def test_confirm_header_allowed_and_remaining_header_exposed(self):
        # The test app is built from superdesk's default settings.
        cors = patch.dict(
            self.app.config,
            {
                "X_HEADERS": settings.X_HEADERS,
                "X_EXPOSE_HEADERS": settings.X_EXPOSE_HEADERS,
            },
        )
        cors.start()
        self.addCleanup(cors.stop)
        post = self._publish("v0")
        origin = {"Origin": "http://client.example"}

        self._new_request()
        preflight = self.client.options(
            "/api/posts/" + post["_id"],
            headers=dict(
                origin,
                **{
                    "Access-Control-Request-Method": "PATCH",
                    "Access-Control-Request-Headers": prep.CONFIRM_HEADER,
                }
            ),
        )
        self.assertIn(
            prep.CONFIRM_HEADER.lower(),
            preflight.headers.get("Access-Control-Allow-Headers", "").lower(),
        )

        response = self._edit(post, "v1", origin)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn(
            prep.EDITS_REMAINING_HEADER,
            response.headers.get("Access-Control-Expose-Headers", ""),
        )


class GoPrepScheduledTest(GoPrepTestCase):
    def _schedule(self, text="Later"):
        published = (utcnow() + HOUR).replace(microsecond=0)
        return self._publish(
            text, published_date=published.strftime("%Y-%m-%dT%H:%M:%S+0000")
        )

    def _go_live(self, post):
        self.clock.advance(2 * HOUR)
        notify_scheduled_post(
            {"_id": post["_id"], "blog": post["blog"]}, post["published_date"]
        )

    def test_scheduling_does_not_count(self):
        self._schedule()

        self.assertNotIn("go_prep_published_posts", self._tenant())

    def test_scheduled_post_going_live_counts(self):
        post = self._schedule()

        self._go_live(post)
        self._go_live(post)

        tenant = self._tenant()
        self.assertEqual(tenant["go_prep_published_posts"], 1)
        self.assertNotIn("go_prep_edits", tenant)
        self.assertTrue(service.is_awaiting_start(tenant))

    def test_scheduled_second_post_starts_the_plan(self):
        self._publish()
        post = self._schedule()

        self._go_live(post)

        self._assert_started()

    def test_hourly_task_goes_on_after_a_tenant_error(self):
        other_id = self._create_tenant(
            subscription_level="liveblog-go",
            plan_paid_at=utcnow() - HOUR,
            plan_paid_days=GO_DAYS,
            plan_price_id="price_go",
        )
        count_posts_gone_live = prep.count_posts_gone_live
        seen = []

        def failing_for_one(tenant):
            seen.append(tenant["_id"])
            if tenant["_id"] == self.tenant_id:
                raise RuntimeError("broken tenant")
            return count_posts_gone_live(tenant)

        with patch.object(prep, "count_posts_gone_live", side_effect=failing_for_one):
            process_go_plan_starts()

        self.assertCountEqual(seen, [self.tenant_id, other_id])

    def test_hourly_task_counts_a_post_gone_live_uncounted(self):
        post = self._schedule()
        get_resource_service("posts").system_update(
            post["_id"],
            {"published_date": utcnow() - datetime.timedelta(minutes=1)},
            post,
        )

        process_go_plan_starts()

        self.assertEqual(self._tenant()["go_prep_post_ids"], [post["_id"]])


class GoPrepSyndicationTest(GoPrepTestCase):
    def test_syndicated_post_over_the_limit_starts_without_asking(self):
        token = "blog-token-" + uuid.uuid4().hex
        self.app.data.insert(
            "syndication_in",
            [
                {
                    "tenant_id": self.tenant_id,
                    "blog_id": self.blog_id,
                    "blog_token": token,
                    "producer_id": ObjectId(),
                    "producer_blog_id": ObjectId(),
                    "producer_blog_title": "producer",
                    "auto_publish": True,
                }
            ],
        )
        for target in (
            "liveblog.posts.posts.update_post_blog_data",
            "liveblog.syndication.syndication.send_post_to_consumer",
        ):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        self._publish()

        # The producer calls with the blog token only, no user.
        self._new_request()
        response = self.client.post(
            "/api/syndication/webhook",
            data=json.dumps(
                {
                    "items": [
                        {"item_type": "text", "text": "Hi", "group_type": "default"}
                    ],
                    "post": {
                        "_id": "producer-post-" + uuid.uuid4().hex,
                        "post_status": "open",
                        "published_date": "2026-01-01T10:00:00+00:00",
                    },
                }
            ),
            content_type="application/json",
            headers={"Authorization": token},
        )

        self.assertEqual(response.status_code, 201, response.data)
        post = self._post(json.loads(response.data)["post_id"])
        self.assertEqual(post["post_status"], "open")
        self._assert_started()


class GoPrepUnaffectedTest(GoPrepTestCase):
    def _assert_no_tenant_writes(self, tenant_fields):
        get_resource_service("tenants").system_update(
            self.tenant_id, tenant_fields, self._tenant()
        )
        with patch.object(
            type(get_resource_service("tenants")), "find_and_modify"
        ) as find_and_modify:
            for text in ("One", "Two", "Three"):
                self.assertEqual(self._new_post(text).status_code, 201)
        find_and_modify.assert_not_called()

    def test_subscriber_unaffected(self):
        self._assert_no_tenant_writes(
            {"stripe_subscription_status": "active", "stripe_subscription_id": "sub_1"}
        )

    def test_started_plan_unaffected(self):
        self._assert_no_tenant_writes(
            {
                "plan_started_at": utcnow(),
                "plan_expires_at": utcnow() + datetime.timedelta(days=GO_DAYS),
            }
        )

    def test_instance_without_billing_reads_no_tenant(self):
        self.app.config["STRIPE_BILLING_REQUIRED"] = False
        with patch("liveblog.tenancy.get_tenant") as get_tenant:
            prep.check_new_posts([{"_id": "p", "post_status": "open"}])
            prep.check_post_update(
                {"groups": []}, {"_id": "p", "post_status": "open"}, True
            )
            prep.check_item_update({"text": "x"}, {"_id": "i", "text": "y"})
        get_tenant.assert_not_called()


class GoPrepNewPeriodTest(GoPrepTestCase):
    """A purchase more than GO_NEW_EVENT_GAP_DAYS after the plan expired opens
    a new preparation period with its own allowance."""

    def _end_previous_event(self, post):
        days = datetime.timedelta(days=1)
        get_resource_service("posts").system_update(
            post["_id"], {"published_date": utcnow() - 15 * days}, post
        )
        get_resource_service("tenants").system_update(
            self.tenant_id,
            {
                "plan_started_at": utcnow() - 13 * days,
                "plan_expires_at": utcnow() - 10 * days,
            },
            self._tenant(),
        )

    def test_posts_of_the_previous_event_do_not_count(self):
        old_post = self._publish("Previous event")
        self._end_previous_event(old_post)

        service.fulfil_time_limited_plan(
            self.tenant_id, "cs_return", "liveblog-go", "price_go", GO_DAYS
        )
        self.assertEqual(self._tenant()["go_prep_published_posts"], 0)

        new_post = self._publish("New event")
        process_go_plan_starts()

        tenant = self._tenant()
        self.assertTrue(service.is_awaiting_start(tenant))
        self.assertEqual(tenant["go_prep_published_posts"], 1)
        self.assertEqual(tenant["go_prep_post_ids"], [new_post["_id"]])

        self._assert_coverage_required(self._new_post("Second"), "second_post")
