import json
from unittest.mock import MagicMock, patch

from bson import ObjectId

import liveblog.advertisements as advertisements
import liveblog.blogs as blogs
import liveblog.client_modules as client_modules_app
import liveblog.items as items
import liveblog.liveblog_users as liveblog_users_app
import liveblog.polls as polls
import liveblog.posts as posts
import liveblog.syndication as syndication
import liveblog.tenants as tenants
import liveblog.themes as themes
import superdesk.users as users_app
from liveblog.common import run_once
from liveblog.syndication.syndication import syndication_blueprint
from liveblog.tests.tenant_test_case import TenantAwareTestCase

BLOG_TOKEN = "consumer-blog-token"
PRODUCER_POST_ID = "producer-post-1"


class SyndicationWebhookTest(TenantAwareTestCase):
    """The webhook is called by the producer with a blog token and no user."""

    @run_once
    def setup_test_case(self):
        self.app.config.update(
            {"LIVEBLOG_DEBUG": True, "CORS_ENABLED": False, "DEBUG": False}
        )
        for module in [
            tenants,
            blogs,
            posts,
            syndication,
            client_modules_app,
            users_app,
            themes,
            advertisements,
            polls,
            items,
            liveblog_users_app,
        ]:
            module.init_app(self.app)
        if "syndication" not in self.app.blueprints:
            self.app.register_blueprint(syndication_blueprint)

    def setUp(self):
        super().setUp()
        self.setup_test_case()
        self.setup_tenant_and_user()
        self.client = self.app.test_client()
        self.app.blog_cache = MagicMock()

        self.blog_id = self.app.data.insert(
            "blogs",
            [
                {
                    "title": "consumer",
                    "blog_status": "open",
                    "tenant_id": self.tenant_id,
                    "members": [],
                    "original_creator": str(ObjectId()),
                    "blog_preferences": {"theme": "classic", "language": "en"},
                }
            ],
        )[0]
        self.app.data.insert(
            "syndication_in",
            [
                {
                    "tenant_id": self.tenant_id,
                    "blog_id": self.blog_id,
                    "blog_token": BLOG_TOKEN,
                    "producer_id": ObjectId(),
                    "producer_blog_id": ObjectId(),
                    "producer_blog_title": "producer",
                    "auto_publish": True,
                }
            ],
        )

        for target in ("update_post_blog_data", "update_post_blog_embed"):
            patcher = patch("liveblog.posts.posts." + target)
            patcher.start()
            self.addCleanup(patcher.stop)
        # Patched in both modules so a push from the webhook itself is counted too.
        self.push_notification = MagicMock()
        for target in ("liveblog.posts.posts", "liveblog.syndication.syndication"):
            patcher = patch(target + ".push_notification", self.push_notification)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch("liveblog.syndication.syndication.send_post_to_consumer")
        self.send_post_to_consumer = patcher.start()
        self.addCleanup(patcher.stop)

        self.cleanup_user_context()

    def _send(self, method, text, **producer_post):
        body = {
            "items": [{"item_type": "text", "text": text, "group_type": "default"}],
            "post": {
                "_id": PRODUCER_POST_ID,
                "post_status": "open",
                "published_date": "2026-01-01T10:00:00+00:00",
                **producer_post,
            },
        }
        return getattr(self.client, method)(
            "/api/syndication/webhook",
            data=json.dumps(body),
            content_type="application/json",
            headers={"Authorization": BLOG_TOKEN},
        )

    def _posts_notifications(self, flag):
        return [
            call.kwargs
            for call in self.push_notification.call_args_list
            if call.args == ("posts",) and call.kwargs.get(flag)
        ]

    def _consumer_posts(self):
        archive = self.app.data.mongo.pymongo("archive").db["archive"]
        return list(archive.find({"blog": self.blog_id, "type": "composite"}))

    def _syndicate_consumer_blog_out(self):
        """Make the consumer blog a producer for a further consumer blog."""
        blogs = self.app.data.mongo.pymongo("blogs").db["blogs"]
        blogs.update_one({"_id": self.blog_id}, {"$set": {"syndication_enabled": True}})
        self.app.data.insert(
            "syndication_out",
            [
                {
                    "tenant_id": self.tenant_id,
                    "blog_id": self.blog_id,
                    "consumer_id": ObjectId(),
                    "consumer_blog_id": ObjectId(),
                    "token": "further-consumer-token",
                }
            ],
        )

    def test_created_post_is_announced_once_to_open_editors(self):
        response = self._send("post", "first")

        self.assertEqual(response.status_code, 201, response.data)
        consumer_posts = self._consumer_posts()
        self.assertEqual(len(consumer_posts), 1)
        self.assertEqual(consumer_posts[0]["post_status"], "open")
        # The editor's Ingest badge counts every created push.
        created = self._posts_notifications("created")
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["posts"][0]["_id"], consumer_posts[0]["_id"])
        self.assertIs(created[0]["posts"][0]["auto_publish"], True)

    def test_updated_post_is_announced_to_open_editors(self):
        self.assertEqual(self._send("post", "first").status_code, 201)
        self.push_notification.reset_mock()

        response = self._send("put", "second")

        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(self._posts_notifications("updated"))

    def test_delivered_post_is_forwarded_to_the_blog_own_consumers(self):
        self._syndicate_consumer_blog_out()

        response = self._send("post", "first")

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.send_post_to_consumer.delay.call_count, 1)

    def test_post_already_syndicated_twice_is_not_forwarded(self):
        self._syndicate_consumer_blog_out()

        response = self._send("post", "first", syndication_in=str(ObjectId()))

        self.assertEqual(response.status_code, 201, response.data)
        consumer_posts = self._consumer_posts()
        self.assertEqual(len(consumer_posts), 1)
        self.assertTrue(consumer_posts[0].get("repeat_syndication"))
        self.send_post_to_consumer.delay.assert_not_called()
