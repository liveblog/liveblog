"""
Tenant filtering and stamping when there is no request context (Celery workers,
CLI commands), driven by the tenant execution context.
"""
import flask
from bson import ObjectId
from unittest.mock import MagicMock, patch
from quart import has_app_context, has_request_context

from superdesk import get_resource_service
from liveblog.tests.base import TestCase
from superdesk.utc import utcnow

import liveblog.advertisements as advertisements_app
import liveblog.blogs as blogs_app
import liveblog.client_modules as client_modules_app
import liveblog.items as items_app
import liveblog.posts as posts_app
import liveblog.tenants as tenants_app
from liveblog.archive.service import ArchiveContentService
from liveblog.blogs.tasks import post_auto_output_creation
from liveblog.posts.tasks import notify_scheduled_post, update_post_blog_embed
from liveblog.tenancy.celery import TENANT_KWARG
from liveblog.tenancy.context import (
    _tenant_context,
    set_current_tenant_id,
    reset_current_tenant_id,
    system_context,
)
from liveblog.tenancy.service import TenantAwareArchiveService


class WorkerContextTestCase(TestCase):
    """App context only, like a Celery worker or a CLI command."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        # The tenant ContextVar outlives a test; a value left behind would
        # silently change filtering for every later test in the process.
        self.assertIsNone(_tenant_context.get(), "tenant context leaked into test")
        token = _tenant_context.set(None)
        self.addCleanup(_tenant_context.reset, token)

        for lb_app in (
            tenants_app,
            blogs_app,
            posts_app,
            items_app,
            advertisements_app,
            client_modules_app,
        ):
            lb_app.init_app(self.app)

        self.tenant_a, self.tenant_b = ObjectId(), ObjectId()
        self.app.data.insert(
            "tenants",
            [
                {"_id": self.tenant_a, "name": "A"},
                {"_id": self.tenant_b, "name": "B"},
            ],
        )
        self.app.data.insert(
            "advertisements",
            [
                {"name": "ad-a", "tenant_id": self.tenant_a, "deleted": False},
                {"name": "ad-b", "tenant_id": self.tenant_b, "deleted": False},
            ],
        )
        self.blog_id = ObjectId()
        self.app.data.insert(
            "archive",
            [
                {
                    "headline": "post-a",
                    "blog": self.blog_id,
                    "tenant_id": self.tenant_a,
                },
                {
                    "headline": "post-b",
                    "blog": self.blog_id,
                    "tenant_id": self.tenant_b,
                },
            ],
        )
        self.ads = get_resource_service("advertisements")
        self.posts = get_resource_service("posts")

    def run_as_tenant(self, tenant_id, fn, *args, **kwargs):
        token = set_current_tenant_id(tenant_id)
        try:
            return fn(*args, **kwargs)
        finally:
            reset_current_tenant_id(token)

    def ad_names(self, **lookup):
        return sorted(d["name"] for d in self.ads.find(lookup))

    def post_headlines(self, **lookup):
        return sorted(d["headline"] for d in self.posts.find(lookup))

    def stamp_archive_docs(self, docs):
        with patch.object(ArchiveContentService, "on_create"):
            TenantAwareArchiveService.on_create(self.posts, docs)
        return docs

    def test_runs_without_request_context(self):
        self.assertFalse(has_request_context())
        self.assertTrue(has_app_context())

    def test_worker_reads_are_filtered_by_context_tenant(self):
        self.assertEqual(self.run_as_tenant(self.tenant_a, self.ad_names), ["ad-a"])
        ads_from_mongo = self.run_as_tenant(
            self.tenant_a, self.ads.get_from_mongo, req=None, lookup={}
        )
        self.assertEqual([d["name"] for d in ads_from_mongo], ["ad-a"])
        self.assertIsNone(
            self.run_as_tenant(self.tenant_a, self.ads.find_one, req=None, name="ad-b")
        )

    def test_worker_archive_reads_are_filtered_by_context_tenant(self):
        self.assertEqual(
            self.run_as_tenant(self.tenant_a, self.post_headlines), ["post-a"]
        )
        posts_from_mongo = self.run_as_tenant(
            self.tenant_a, self.posts.get_from_mongo, req=None, lookup={}
        )
        self.assertEqual([d["headline"] for d in posts_from_mongo], ["post-a"])
        self.assertIsNone(
            self.run_as_tenant(
                self.tenant_a, self.posts.find_one, req=None, headline="post-b"
            )
        )

    def test_worker_create_stamps_context_tenant(self):
        ids = self.run_as_tenant(
            self.tenant_a, self.ads.post, [{"name": "new", "tenant_id": self.tenant_b}]
        )
        doc = self.app.data.find_one("advertisements", req=None, _id=ids[0])
        self.assertEqual(doc["tenant_id"], self.tenant_a)

    def test_worker_archive_create_stamps_context_tenant(self):
        docs = self.run_as_tenant(
            self.tenant_a, self.stamp_archive_docs, [{"tenant_id": self.tenant_b}]
        )
        self.assertEqual(docs[0]["tenant_id"], self.tenant_a)

    def test_context_tenant_as_string_is_converted(self):
        self.assertEqual(
            self.run_as_tenant(str(self.tenant_a), self.ad_names), ["ad-a"]
        )

    def test_no_context_is_unrestricted_and_unstamped(self):
        self.assertEqual(self.ad_names(), ["ad-a", "ad-b"])
        self.assertEqual(self.post_headlines(), ["post-a", "post-b"])
        self.assertEqual(self.stamp_archive_docs([{}]), [{}])
        ids = self.ads.post([{"name": "cli"}])
        doc = self.app.data.find_one("advertisements", req=None, _id=ids[0])
        self.assertNotIn("tenant_id", doc)

    def test_system_mode_is_unrestricted_and_unstamped(self):
        with system_context():
            self.assertEqual(self.ad_names(), ["ad-a", "ad-b"])
            self.assertEqual(self.post_headlines(), ["post-a", "post-b"])
            self.assertEqual(self.stamp_archive_docs([{}]), [{}])
            ids = self.ads.post([{"name": "system"}])
        doc = self.app.data.find_one("advertisements", req=None, _id=ids[0])
        self.assertNotIn("tenant_id", doc)

    async def test_system_mode_in_request_is_unrestricted(self):
        async with self.app.test_request_context("/"):
            flask.g.user = {"_id": ObjectId(), "tenant_id": self.tenant_a}
            with system_context():
                self.assertEqual(self.ad_names(), ["ad-a", "ad-b"])
                self.assertEqual(self.post_headlines(), ["post-a", "post-b"])
                self.assertEqual(self.stamp_archive_docs([{}]), [{}])

    async def test_request_context_filters_by_user_tenant(self):
        async with self.app.test_request_context("/"):
            flask.g.user = {"_id": ObjectId(), "tenant_id": self.tenant_a}
            self.assertEqual(self.ad_names(), ["ad-a"])
            self.assertEqual(self.post_headlines(), ["post-a"])
            self.assertIsNone(self.ads.find_one(req=None, name="ad-b"))
            ids = self.ads.post([{"name": "in-request", "tenant_id": self.tenant_b}])
            self.assertEqual(
                self.stamp_archive_docs([{"tenant_id": self.tenant_b}]),
                [{"tenant_id": self.tenant_a}],
            )
        doc = self.app.data.find_one("advertisements", req=None, _id=ids[0])
        self.assertEqual(doc["tenant_id"], self.tenant_a)

    async def test_request_context_prefers_context_tenant(self):
        async with self.app.test_request_context("/"):
            flask.g.user = {"_id": ObjectId(), "tenant_id": self.tenant_a}
            self.assertEqual(self.run_as_tenant(self.tenant_b, self.ad_names), ["ad-b"])

    @patch("liveblog.advertisements.outputs.publish_blog_embed_on_s3")
    def test_auto_output_task_stamps_dispatch_tenant(self, _publish):
        output_data = [{"name": "auto-output", "blog": self.blog_id}]
        post_auto_output_creation.apply(
            args=[output_data], kwargs={TENANT_KWARG: str(self.tenant_a)}
        ).get()
        self.assertIsNone(_tenant_context.get())
        output = self.app.data.find_one("outputs", req=None, name="auto-output")
        self.assertEqual(output["tenant_id"], self.tenant_a)

    @patch("liveblog.posts.tasks.push_notification")
    @patch("liveblog.posts.tasks.app", new_callable=MagicMock)
    @patch("liveblog.posts.tasks.update_post_blog_embed")
    def test_scheduled_post_embed_update_carries_the_tenant(
        self, embed_task, _app, _push
    ):
        post_id = self.app.data.insert(
            "archive",
            [
                {
                    "headline": "scheduled",
                    "particular_type": "post",
                    "blog": self.blog_id,
                    "tenant_id": self.tenant_a,
                    "published_date": utcnow(),
                }
            ],
        )[0]
        published_date = self.app.data.mongo.find_one_raw("archive", _id=post_id)[
            "published_date"
        ]

        # What the request hands to the task: a reduced copy without tenant_id.
        notify_scheduled_post({"_id": post_id, "blog": self.blog_id}, published_date)

        (dispatched,), _ = embed_task.delay.call_args
        self.assertEqual(dispatched["tenant_id"], self.tenant_a)
        self.assertEqual(dispatched["blog"], self.blog_id)

    @patch("liveblog.blogs.tasks.publish_blog_embed_on_s3", return_value=("url", {}))
    @patch("liveblog.posts.tasks.is_seo_enabled", return_value=True)
    def republished_outputs(self, outputs, _seo, publish):
        self.app.data.insert(
            "blogs",
            [{"_id": self.blog_id, "title": "blog", "tenant_id": self.tenant_a}],
        )
        self.app.data.insert(
            "outputs", [dict(output, blog=self.blog_id) for output in outputs]
        )
        update_post_blog_embed.apply(
            args=[{"blog": self.blog_id, "tenant_id": self.tenant_a}]
        ).get()
        return sorted(
            c.kwargs["output"]["name"]
            for c in publish.call_args_list
            if c.kwargs.get("output")
        )

    def test_embed_task_skips_outputs_of_other_tenants(self):
        published = self.republished_outputs(
            [
                {"name": "out-a", "tenant_id": self.tenant_a},
                {"name": "out-b", "tenant_id": self.tenant_b},
            ]
        )
        self.assertEqual(published, ["out-a"])

    def test_embed_task_skips_untenanted_outputs(self):
        # Outputs without tenant_id must be backfilled from their blog to be
        # republished by workers.
        published = self.republished_outputs(
            [{"name": "out-a", "tenant_id": self.tenant_a}, {"name": "out-untenanted"}]
        )
        self.assertEqual(published, ["out-a"])
