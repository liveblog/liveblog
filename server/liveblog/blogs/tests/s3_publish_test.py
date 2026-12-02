import asyncio
import contextvars
import threading
from datetime import timedelta
from unittest.mock import MagicMock, patch

from bson import ObjectId
from superdesk import get_resource_service
from superdesk.celery_app.context_task import celery_wsgi_instance
from superdesk.utc import utcnow

import app as liveblog_app
from liveblog.blogs.app_settings import BLOGLIST_ASSETS
from liveblog.blogs.embeds import embed_blueprint
from liveblog.blogs.storage import LiveblogAmazonMediaStorage
from liveblog.blogs.tasks import (
    delete_blog_embeds_on_s3,
    publish_blog_embed_on_s3,
    publish_bloglist_embed_on_s3,
)
from liveblog.blogs.utils import is_s3_storage_enabled
from liveblog.tenancy.context import system_context
from liveblog.tests.base import TestCase
from liveblog.tests.mocked_s3 import BUCKET, MEDIA_PREFIX, MockedS3Mixin
from liveblog.tests.tenant_test_case import TenantAwareTestCase


class S3PublishTestCase(MockedS3Mixin, TenantAwareTestCase):
    """`async def` tests run the sync code inside a running loop, as a request does."""

    @classmethod
    async def asyncSetUpClass(cls):
        await super().asyncSetUpClass()
        # Its template folder holds the embed and blog list page templates.
        cls.app.register_blueprint(embed_blueprint)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        # Registered before S3 is in use, so that the system themes' files are
        # not uploaded to the bucket.
        with system_context():
            get_resource_service("themes").update_registered_theme_with_local_files()
        self.setup_tenant_and_user()
        self.user["privileges"] = {"publish_post": 1, "submit_post": 1}
        self.storage = self.use_mocked_s3()

    def run_on_worker(self, task, *args):
        """Run `task` the way a Celery worker does: no app context, no running loop."""
        outcome = {}

        def worker():
            celery_wsgi_instance.set(self.app)
            try:
                outcome["result"] = task(*args)
            finally:
                asyncio.get_event_loop().close()

        thread = threading.Thread(target=contextvars.Context().run, args=(worker,))
        thread.start()
        thread.join(60)
        return outcome["result"]

    def insert_blog(self, **fields):
        blog = {
            "_id": ObjectId(),
            "tenant_id": self.tenant_id,
            "title": "S3 blog",
            "blog_preferences": {"theme": "default", "language": "en"},
            "blog_status": "open",
            "start_date": utcnow() - timedelta(hours=1),
            "members": [],
            "public_urls": {"output": {}, "theme": {}},
        }
        blog.update(fields)
        self.app.data.insert("blogs", [blog])
        return blog

    def insert_output(self, blog):
        output = {
            "_id": ObjectId(),
            "tenant_id": self.tenant_id,
            "blog": blog["_id"],
            "theme": "default",
        }
        self.app.data.insert("outputs", [output])
        return output

    def create_post(self, blog_id, text):
        item_id = get_resource_service("items").post(
            [{"text": text, "item_type": "text", "blog": blog_id}]
        )[0]
        return get_resource_service("posts").post(
            [
                {
                    "blog": blog_id,
                    "post_status": "open",
                    "groups": [
                        {
                            "id": "root",
                            "refs": [{"idRef": "main"}],
                            "role": "grpRole:NEP",
                        },
                        {
                            "id": "main",
                            "refs": [{"residRef": item_id}],
                            "role": "grpRole:Main",
                        },
                    ],
                }
            ]
        )[0]

    def test_s3_storage_is_enabled_for_liveblog_storage_only(self):
        self.assertTrue(is_s3_storage_enabled())
        with patch.object(self.app, "media", object()):
            self.assertFalse(is_s3_storage_enabled())

    async def test_blog_and_post_created_through_services_publish_the_embed(self):
        blogs = get_resource_service("blogs")
        # Liveblog's app factory sets `blog_cache`, core's (used by the tests) does not.
        self.enterContext(
            patch.object(self.app, "blog_cache", MagicMock(), create=True)
        )
        # It calls core's `add_activity`, a coroutine function, without awaiting it.
        self.enterContext(patch("liveblog.blogs.blogs.notify_members"))
        with patch.object(self.app.features, "is_limit_reached", return_value=False):
            blog_id = blogs.post(
                [
                    {
                        "title": "Created blog",
                        "blog_preferences": {"theme": "default", "language": "en"},
                    }
                ]
            )[0]

        key = f"blogs/{blog_id}/index.html"
        self.assertEqual(self.s3_keys(), [key])
        html, content_type = self.s3_object(key)
        self.assertEqual(content_type, "text/html")
        self.assertIn("Created blog", html)
        self.assertNotIn("S3-POST-TEXT", html)
        blog = self.app.data.mongo.find_one_raw("blogs", _id=ObjectId(blog_id))
        self.assertEqual(blog["public_url"], f"{MEDIA_PREFIX}/{key}")

        self.create_post(blog_id, "<p>S3-POST-TEXT</p>")

        self.assertEqual(self.s3_keys(), [key])
        html, content_type = self.s3_object(key)
        self.assertEqual(content_type, "text/html")
        self.assertIn("S3-POST-TEXT", html)

    def test_publish_returns_the_public_url_of_the_key(self):
        blog = self.insert_blog()

        public_url, public_urls = publish_blog_embed_on_s3(blog["_id"])

        key = f"blogs/{blog['_id']}/index.html"
        self.assertEqual(public_url, f"{MEDIA_PREFIX}/{key}")
        self.assertEqual(public_urls["theme"], {"default": public_url})
        self.assertTrue(self.storage.exists(key))

    async def test_delete_removes_the_blog_embeds(self):
        blog = self.insert_blog()
        output = self.insert_output(blog)
        publish_blog_embed_on_s3(blog["_id"])
        publish_blog_embed_on_s3(blog["_id"], output=output)
        blog_key = f"blogs/{blog['_id']}/index.html"
        output_key = f"blogs/{blog['_id']}/default/{output['_id']}/index.html"
        self.assertEqual(self.s3_keys(), sorted([blog_key, output_key]))
        other_blog = self.insert_blog()
        publish_blog_embed_on_s3(other_blog["_id"])

        blog = get_resource_service("client_blogs").find_one(req=None, _id=blog["_id"])
        delete_blog_embeds_on_s3(blog)

        self.assertEqual(self.s3_keys(), [f"blogs/{other_blog['_id']}/index.html"])

    def test_delete_of_an_output_removes_its_embed_only(self):
        blog = self.insert_blog()
        output = self.insert_output(blog)
        publish_blog_embed_on_s3(blog["_id"])
        publish_blog_embed_on_s3(blog["_id"], output=output)

        blog = get_resource_service("client_blogs").find_one(req=None, _id=blog["_id"])
        delete_blog_embeds_on_s3(blog, output=output)

        self.assertEqual(self.s3_keys(), [f"blogs/{blog['_id']}/index.html"])

    def test_publish_and_delete_on_worker(self):
        blog = self.insert_blog()
        key = f"blogs/{blog['_id']}/index.html"

        public_url, public_urls = self.run_on_worker(
            publish_blog_embed_on_s3, str(blog["_id"])
        )

        self.assertEqual(public_url, f"{MEDIA_PREFIX}/{key}")
        self.assertEqual(self.s3_keys(), [key])

        blog = get_resource_service("client_blogs").find_one(req=None, _id=blog["_id"])
        self.run_on_worker(delete_blog_embeds_on_s3, blog)

        self.assertEqual(self.s3_keys(), [])

    def test_bloglist_publish_writes_the_page_and_its_assets(self):
        publish_bloglist_embed_on_s3()
        publish_bloglist_embed_on_s3()

        keys = self.s3_keys()
        self.assertIn("blogslist_assets/index.html", keys)
        html, content_type = self.s3_object("blogslist_assets/index.html")
        self.assertEqual(content_type, "text/html")

        version_keys = [key for key in keys if key.endswith("/bower.json")]
        self.assertEqual(len(version_keys), 2)
        folders = [key[: -len("blogslist_assets/bower.json")] for key in version_keys]
        latest = sorted(folders)[-1]
        self.assertIn(f"{MEDIA_PREFIX}/{latest}blogslist_assets/", html)
        names = BLOGLIST_ASSETS["scripts"] + BLOGLIST_ASSETS["styles"]
        for name in names:
            self.assertIn(f"{latest}blogslist_assets/{name}", keys)
        self.assertEqual(
            self.s3_object(f"{latest}blogslist_assets/main.js")[1],
            "application/javascript",
        )
        self.assertEqual(
            self.s3_object(f"{latest}blogslist_assets/styles/embed.css")[1],
            "text/css",
        )
        blogslist = get_resource_service("blogslist").find_one(req=None, key="bloglist")
        self.assertEqual(
            blogslist["value"], f"{MEDIA_PREFIX}/blogslist_assets/index.html"
        )

    def test_bloglist_page_is_written_after_its_assets(self):
        written = []
        put_to_key = self.app.media.put_to_key

        def record(key, content, content_type):
            written.append(key)
            return put_to_key(key, content, content_type)

        with patch.object(self.app.media, "put_to_key", side_effect=record):
            publish_bloglist_embed_on_s3()

        self.assertEqual(written[-1], "blogslist_assets/index.html")
        self.assertEqual(sorted(written), self.s3_keys())

    def test_put_to_key_applies_the_configured_acl(self):
        self.app.config["AMAZON_OBJECT_ACL"] = "public-read"
        self.app.media.put_to_key("some/key.txt", b"content", "text/plain")

        acl = self.app.media.client.get_object_acl(Bucket=BUCKET, Key="some/key.txt")
        self.assertIn(
            "http://acs.amazonaws.com/groups/global/AllUsers",
            [grant["Grantee"].get("URI") for grant in acl["Grants"]],
        )


class MediaStorageClassTestCase(TestCase):
    def test_liveblog_s3_storage_when_a_bucket_is_configured(self):
        self.assertIs(
            liveblog_app.get_media_storage_class({"AMAZON_CONTAINER_NAME": "bucket"}),
            LiveblogAmazonMediaStorage,
        )

    def test_core_default_storage_without_a_bucket(self):
        self.assertIsNone(
            liveblog_app.get_media_storage_class({"AMAZON_CONTAINER_NAME": ""})
        )
        self.assertFalse(is_s3_storage_enabled())
