"""
The embed publish task renders the embed page through the async `embed()` and
hands the HTML to the media storage, in eager mode inside a request and on a
worker process.
"""
import asyncio
import contextvars
import threading
from datetime import timedelta
from unittest.mock import patch

import flask
from bson import ObjectId
from superdesk import get_resource_service
from superdesk.celery_app.context_task import celery_wsgi_instance
from superdesk.utc import utcnow

from liveblog.blogs.embeds import embed_blueprint
from liveblog.blogs.tasks import publish_blog_embed_on_s3
from liveblog.tenancy.context import system_context
from liveblog.tests.base import TestCase


class EmbedPublishTestCase(TestCase):
    @classmethod
    async def asyncSetUpClass(cls):
        await super().asyncSetUpClass()
        # Its template folder holds the embed page templates.
        cls.app.register_blueprint(embed_blueprint)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        with system_context():
            get_resource_service("themes").update_registered_theme_with_local_files()

        self.tenant_id = ObjectId()
        self.blog_id = ObjectId()
        self.app.data.insert("tenants", [{"_id": self.tenant_id, "name": "A"}])
        self.app.data.insert(
            "blogs",
            [
                {
                    "_id": self.blog_id,
                    "tenant_id": self.tenant_id,
                    "title": "Published blog",
                    "blog_preferences": {"theme": "default", "language": "en"},
                    "blog_status": "open",
                    "start_date": utcnow() - timedelta(hours=1),
                    "members": [],
                    "public_urls": {"output": {}, "theme": {}},
                }
            ],
        )
        self.app.data.insert(
            "archive",
            [
                {
                    "_id": "urn:publish-item",
                    "guid": "urn:publish-item",
                    "particular_type": "item",
                    "item_type": "text",
                    "type": "text",
                    "text": "<p>PUBLISHED-POST-TEXT</p>",
                    "blog": self.blog_id,
                    "tenant_id": self.tenant_id,
                },
                {
                    "_id": "urn:publish-post",
                    "guid": "urn:publish-post",
                    "particular_type": "post",
                    "type": "composite",
                    "blog": self.blog_id,
                    "tenant_id": self.tenant_id,
                    "post_status": "open",
                    "deleted": False,
                    "sticky": False,
                    "lb_highlight": False,
                    "published_date": utcnow() - timedelta(minutes=1),
                    "order": 1.0,
                    "groups": [
                        {
                            "id": "root",
                            "refs": [{"idRef": "main"}],
                            "role": "grpRole:NEP",
                        },
                        {
                            "id": "main",
                            "refs": [{"residRef": "urn:publish-item"}],
                            "role": "grpRole:Main",
                        },
                    ],
                },
            ],
        )

        # No S3 here: the storage call is where the published HTML is checked.
        for target in (
            patch("liveblog.blogs.tasks.check_media_storage"),
            patch("superdesk.upload.url_for_media", return_value="//cdn/index.html"),
            patch.object(self.app.media, "put", return_value="file-id"),
        ):
            mock = target.start()
            self.addCleanup(target.stop)
        self.media_put = mock

    def published_html(self):
        (stream,), kwargs = self.media_put.call_args
        self.assertEqual(kwargs["filename"], f"blogs/{self.blog_id}/index.html")
        return stream.getvalue().decode("utf-8")

    def assertPublished(self, result):
        public_url, public_urls = result
        self.assertEqual(public_url, "//cdn/index.html")
        self.assertEqual(public_urls["theme"], {"default": "//cdn/index.html"})
        self.assertIn("PUBLISHED-POST-TEXT", self.published_html())
        blog = self.app.data.mongo.find_one_raw("blogs", _id=self.blog_id)
        self.assertEqual(blog["public_url"], "//cdn/index.html")

    async def test_eager_publish_in_request(self):
        async with self.app.test_request_context("/"):
            flask.g.user = {"_id": ObjectId(), "tenant_id": self.tenant_id}
            result = publish_blog_embed_on_s3.delay(self.blog_id).get()

        self.assertPublished(result)

    def test_publish_on_worker(self):
        outcome = {}

        def worker():
            celery_wsgi_instance.set(self.app)
            try:
                outcome["result"] = publish_blog_embed_on_s3(str(self.blog_id))
            finally:
                asyncio.get_event_loop().close()

        thread = threading.Thread(target=contextvars.Context().run, args=(worker,))
        thread.start()
        thread.join(60)

        self.assertPublished(outcome["result"])
