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
from liveblog.blogs.utils import can_delete_blog
from liveblog.common import run_once
from liveblog.syndication.blogs import blogs_blueprint
from liveblog.tenancy.context import get_current_tenant_id
from liveblog.tests.tenant_test_case import TenantAwareTestCase
from superdesk import get_resource_service

API_KEY = "consumer-api-key"
WEBHOOK_URL = "http://localhost:5999/hook/"


def _post_doc(blog_id, tenant_id):
    return {
        "blog": blog_id,
        "type": "composite",
        "particular_type": "post",
        "post_status": "open",
        "deleted": False,
        "order": 1,
        "tenant_id": tenant_id,
        "groups": [
            {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
            {"id": "main", "refs": [], "role": "grpRole:Main"},
        ],
    }


class SyndicationBlogsBlueprintTest(TenantAwareTestCase):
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
        if "syndication_blogs" not in self.app.blueprints:
            self.app.register_blueprint(blogs_blueprint)

    def setUp(self):
        super().setUp()
        self.setup_test_case()
        self.setup_tenant_and_user()
        self.user["privileges"] = {"publish_post": 1, "submit_post": 1}
        self.client = self.app.test_client()
        self.app.blog_cache = MagicMock()

        get_resource_service("consumers").post(
            [
                {
                    "name": "consumer",
                    "webhook_url": WEBHOOK_URL,
                    "api_key": API_KEY,
                    "webhook_enabled": True,
                }
            ]
        )
        self.blog_id = self._insert_blog("producer", self.tenant_id)

        self.other_tenant_id = get_resource_service("tenants").post(
            [{"name": "Other Tenant"}]
        )[0]
        self.other_blog_id = self._insert_blog("other", self.other_tenant_id)

        self.consumer_blog_id = str(ObjectId())
        self.out_collection = self.app.data.mongo.pymongo("syndication_out").db[
            "syndication_out"
        ]

        send_patcher = patch("liveblog.syndication.consumer.send_api_request")
        self.send_api_request = send_patcher.start()
        self.send_api_request.return_value = MagicMock(status_code=200)
        self.addCleanup(send_patcher.stop)

    def _insert_blog(self, title, tenant_id):
        blog_id = self.app.data.insert(
            "blogs",
            [
                {
                    "title": title,
                    "blog_status": "open",
                    "syndication_enabled": True,
                    "tenant_id": tenant_id,
                    "members": [],
                    "original_creator": str(self.user["_id"]),
                    "blog_preferences": {"theme": "classic", "language": "en"},
                }
            ],
        )[0]
        self.app.data.insert("archive", [_post_doc(blog_id, tenant_id)])
        return blog_id

    def _consumer_request(self, method, path, body=None):
        # flask.g survives across test-client requests in this test's request context,
        # so the tenant user would otherwise leak into the consumer call.
        self.cleanup_user_context()
        kwargs = {"headers": {"Authorization": API_KEY}}
        if body is not None:
            kwargs.update(data=json.dumps(body), content_type="application/json")
        response = getattr(self.client, method)(path, **kwargs)
        self.assertIsNone(get_current_tenant_id())
        self.set_user_context(self.user)
        return response

    def _syndicate(self, method, blog_id=None, **body):
        body.setdefault("consumer_blog_id", self.consumer_blog_id)
        path = "/api/syndication/blogs/{}/syndicate".format(blog_id or self.blog_id)
        return self._consumer_request(method, path, body)

    def _webhook_calls(self):
        return [
            (
                call.args[0],
                call.kwargs.get("method"),
                call.kwargs["data"]["post"]["blog"],
            )
            for call in self.send_api_request.call_args_list
        ]

    def test_syndicate_stores_producer_blog_tenant(self):
        response = self._syndicate("post")

        self.assertEqual(response.status_code, 201)
        docs = list(self.out_collection.find())
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["tenant_id"], self.tenant_id)
        self.assertEqual(self._webhook_calls(), [(WEBHOOK_URL, "POST", self.blog_id)])

    def test_syndication_is_visible_to_producer_tenant(self):
        self.assertEqual(self._syndicate("post").status_code, 201)
        self.send_api_request.reset_mock()

        out_service = get_resource_service("syndication_out")
        self.assertEqual(out_service.get_blog_syndication(self.blog_id).count(), 1)
        blog = self.app.data.find_one("blogs", req=None, _id=self.blog_id)
        self.assertFalse(can_delete_blog(blog))

        new_post = _post_doc(self.blog_id, self.tenant_id)
        with patch("liveblog.posts.posts.update_post_blog_data"), patch(
            "liveblog.posts.posts.update_post_blog_embed"
        ):
            get_resource_service("posts").post([new_post])

        self.assertEqual(self._webhook_calls(), [(WEBHOOK_URL, "POST", self.blog_id)])

    def test_syndicate_rejects_blog_of_another_tenant(self):
        response = self._syndicate("post", blog_id=self.other_blog_id)

        self.assertEqual(response.status_code, 409)
        self.assertIn("No blog available", json.loads(response.data)["_error"])
        self.assertEqual(self.out_collection.count_documents({}), 0)
        self.send_api_request.assert_not_called()

        response = self._syndicate(
            "patch", blog_id=self.other_blog_id, auto_retrieve=False
        )
        self.assertEqual(response.status_code, 404)
        response = self._syndicate("delete", blog_id=self.other_blog_id)
        self.assertEqual(response.status_code, 204)

    def test_update_changes_syndication(self):
        self.assertEqual(self._syndicate("post").status_code, 201)

        response = self._syndicate("patch", auto_retrieve=False)

        self.assertEqual(response.status_code, 200)
        doc = self.out_collection.find_one()
        self.assertFalse(doc["auto_retrieve"])
        self.assertEqual(doc["tenant_id"], self.tenant_id)

    def test_delete_removes_syndication(self):
        self.assertEqual(self._syndicate("post").status_code, 201)

        response = self._syndicate("delete")

        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.out_collection.count_documents({}), 0)

    def _get_json(self, path):
        response = self._consumer_request("get", "/api/syndication/blogs" + path)
        return response.status_code, json.loads(response.data)

    def _post_id(self, blog_id):
        archive = self.app.data.mongo.pymongo("archive").db["archive"]
        return archive.find_one({"blog": blog_id})["_id"]

    def test_blog_list_is_scoped_to_consumer_tenant(self):
        status, data = self._get_json("")

        self.assertEqual(status, 200)
        self.assertEqual([item["_id"] for item in data["_items"]], [str(self.blog_id)])

    def test_blog_item_is_scoped_to_consumer_tenant(self):
        self.assertEqual(self._get_json("/{}".format(self.blog_id))[0], 200)
        self.assertEqual(self._get_json("/{}".format(self.other_blog_id))[0], 404)

    def test_blog_posts_are_scoped_to_consumer_tenant(self):
        status, data = self._get_json("/{}/posts".format(self.blog_id))
        self.assertEqual(status, 200)
        self.assertEqual(len(data["_items"]), 1)

        status, data = self._get_json("/{}/posts".format(self.other_blog_id))
        self.assertEqual(status, 200)
        self.assertEqual(data["_items"], [])

    def test_blog_post_item_is_scoped_to_consumer_tenant(self):
        own_path = "/{}/posts/{}".format(self.blog_id, self._post_id(self.blog_id))
        other_path = "/{}/posts/{}".format(
            self.other_blog_id, self._post_id(self.other_blog_id)
        )

        # The item lookup ignores the blog in the URL, so also pair the consumer's
        # own blog with the other tenant's post.
        mixed_path = "/{}/posts/{}".format(
            self.blog_id, self._post_id(self.other_blog_id)
        )

        self.assertEqual(self._get_json(own_path)[0], 200)
        self.assertEqual(self._get_json(other_path)[0], 404)
        self.assertEqual(self._get_json(mixed_path)[0], 404)
