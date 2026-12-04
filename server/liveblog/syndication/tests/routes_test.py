import json
from unittest.mock import MagicMock, patch

from bson import ObjectId

from superdesk.utc import utcnow

from liveblog.syndication import producer as producer_module
from liveblog.syndication import syndication as syndication_module
from liveblog.syndication.blogs import blogs_blueprint
from liveblog.syndication.consumer import consumers_blueprint
from liveblog.syndication.producer import producers_blueprint
from liveblog.syndication.syndication import syndication_blueprint
from liveblog.tests.base import TestCase

TOKEN_A = "token-admin-a"
TOKEN_B = "token-admin-b"
TOKEN_MEMBER_A = "token-member-a"
CONSUMER_KEY_A = "consumer-key-a"
BLOG_TOKEN_A = "blog-token-a"
BAD_TOKEN = "not-a-token"


def remote_response(status_code, payload=None):
    content = json.dumps(payload).encode() if payload is not None else b""
    response = MagicMock(status_code=status_code, content=content)
    response.json.return_value = payload
    return response


class SyndicationRoutesTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        for blueprint in (
            producers_blueprint,
            consumers_blueprint,
            syndication_blueprint,
            blogs_blueprint,
        ):
            if blueprint.name not in self.app.blueprints:
                self.app.register_blueprint(blueprint)
        self.client = self.app.test_client()

        self.tenant_a = ObjectId()
        self.tenant_b = ObjectId()
        self.app.data.insert(
            "tenants",
            [
                {"_id": self.tenant_a, "name": "Alpha"},
                {"_id": self.tenant_b, "name": "Beta"},
            ],
        )
        user_a, user_b, member_a = ObjectId(), ObjectId(), ObjectId()
        self.app.data.insert(
            "users",
            [
                self.user_doc(user_a, "alpha", self.tenant_a),
                self.user_doc(user_b, "beta", self.tenant_b),
                self.user_doc(member_a, "member", self.tenant_a, user_type="user"),
            ],
        )
        now = utcnow()
        self.app.data.insert(
            "auth",
            [
                {"user": user_a, "token": TOKEN_A, "_created": now, "_updated": now},
                {"user": user_b, "token": TOKEN_B, "_created": now, "_updated": now},
                {
                    "user": member_a,
                    "token": TOKEN_MEMBER_A,
                    "_created": now,
                    "_updated": now,
                },
            ],
        )

        self.blog_a, self.blog_b = ObjectId(), ObjectId()
        self.producer_a, self.consumer_a = ObjectId(), ObjectId()
        self.producer_blog = ObjectId()
        self.consumer_blog = ObjectId()
        db = self.app.data.mongo.pymongo(resource="blogs").db
        db["blogs"].insert_many(
            [
                self.blog_doc(self.blog_a, "Blog Alpha", self.tenant_a),
                self.blog_doc(self.blog_b, "Blog Beta", self.tenant_b),
            ]
        )
        db["producers"].insert_one(
            {
                "_id": self.producer_a,
                "tenant_id": self.tenant_a,
                "name": "Producer Alpha",
                "api_url": "https://producer.example.test/api/",
                "consumer_api_key": "remote-key",
            }
        )
        db["consumers"].insert_one(
            {
                "_id": self.consumer_a,
                "tenant_id": self.tenant_a,
                "name": "Consumer Alpha",
                "api_key": CONSUMER_KEY_A,
                "webhook_url": "https://consumer.example.test/api/syndication/webhook/",
            }
        )
        db["syndication_in"].insert_one(
            {
                "tenant_id": self.tenant_a,
                "blog_id": self.blog_a,
                "blog_token": BLOG_TOKEN_A,
                "producer_id": self.producer_a,
                "producer_blog_id": self.producer_blog,
                "producer_blog_title": "Remote",
                "auto_publish": False,
                "auto_retrieve": True,
            }
        )

    def user_doc(self, _id, username, tenant_id, user_type="administrator"):
        return {
            "_id": _id,
            "username": username,
            "email": "{}@example.com".format(username),
            "user_type": user_type,
            "tenant_id": tenant_id,
            "is_active": True,
            "is_enabled": True,
            "needs_activation": False,
        }

    def blog_doc(self, _id, title, tenant_id):
        return {
            "_id": _id,
            "tenant_id": tenant_id,
            "title": title,
            "blog_status": "open",
            "syndication_enabled": True,
            "members": [],
        }

    async def request(self, method, url, token=None, body=None):
        headers = {"Authorization": token} if token else {}
        kwargs = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            return await self.client.open(url, method=method, **kwargs)

    async def json(self, response):
        return json.loads(await response.get_data())

    async def assert_refused(self, method, url, tokens=(None, BAD_TOKEN), body=None):
        for token in tokens:
            response = await self.request(method, url, token, body)
            self.assertEqual(response.status_code, 401, token)

    async def test_producer_blog_routes_check_the_token(self):
        base = "/api/producers/{}".format(self.producer_a)
        urls = [
            "{}/blogs".format(base),
            "{}/blogs/{}".format(base, self.producer_blog),
            "{}/blogs/{}/posts".format(base, self.producer_blog),
        ]
        payload = {"_items": [{"title": "Remote blog"}]}
        with patch.object(
            producer_module,
            "send_api_request",
            return_value=remote_response(200, payload),
        ) as send:
            for url in urls:
                await self.assert_refused("GET", url)
            self.assertEqual(send.call_count, 0)

            for url in urls:
                response = await self.request("GET", url, TOKEN_A)
                self.assertEqual(response.status_code, 200, url)
                self.assertEqual(await self.json(response), payload)
            self.assertEqual(send.call_count, 3)

    async def test_producer_routes_need_the_token_on_every_request(self):
        url = "/api/producers/{}/blogs".format(self.producer_a)
        with patch.object(
            producer_module, "send_api_request", return_value=remote_response(200, {})
        ):
            response = await self.request("GET", url, TOKEN_A)
            self.assertEqual(response.status_code, 200)

            response = await self.request("GET", url)
            self.assertEqual(response.status_code, 401)

            # Reading needs a valid token only, no role or privilege.
            response = await self.request("GET", url, TOKEN_MEMBER_A)
            self.assertEqual(response.status_code, 200)

    async def test_producer_blog_routes_of_another_tenant(self):
        url = "/api/producers/{}/blogs".format(self.producer_a)
        with patch.object(
            producer_module, "send_api_request", return_value=remote_response(200, {})
        ) as send:
            response = await self.request("GET", url, TOKEN_B)

        self.assertEqual(response.status_code, 500)
        self.assertIn("Unable to get producer", await self.json(response))
        send.assert_not_called()

    async def test_producer_syndicate_checks_the_token(self):
        url = "/api/producers/{}/syndicate/{}".format(
            self.producer_a, self.producer_blog
        )
        body = {"consumer_blog_id": str(self.consumer_blog)}
        created = remote_response(
            201,
            {
                "token": "remote-blog-token",
                "producer_blog_title": "Remote",
                "consumer_blog_id": str(self.consumer_blog),
                "_status": "OK",
            },
        )
        with patch.object(producer_module, "send_api_request", return_value=created):
            for method in ("POST", "PATCH", "DELETE"):
                await self.assert_refused(method, url, body=body)

            response = await self.request("POST", url, TOKEN_A, {})
            self.assertEqual(response.status_code, 422)

            response = await self.request("POST", url, TOKEN_A, body)
            self.assertEqual(response.status_code, 201)
            self.assertEqual((await self.json(response))["token"], "remote-blog-token")

            response = await self.request("POST", url, TOKEN_A, body)
            self.assertEqual(response.status_code, 409)

        syndication_in = (
            self.app.data.mongo.pymongo(resource="syndication_in")
            .db["syndication_in"]
            .find_one({"blog_token": "remote-blog-token"})
        )
        self.assertEqual(syndication_in["tenant_id"], self.tenant_a)

        with patch.object(
            producer_module, "send_api_request", return_value=remote_response(204)
        ), patch.object(syndication_module.unlink_syndicated_posts, "delay"):
            response = await self.request("DELETE", url, TOKEN_A, body)
        self.assertEqual(response.status_code, 204)

    async def test_producer_syndicate_of_another_tenant(self):
        url = "/api/producers/{}/syndicate/{}".format(
            self.producer_a, self.producer_blog
        )
        with patch.object(
            producer_module, "send_api_request", return_value=remote_response(201, {})
        ) as send:
            response = await self.request(
                "POST", url, TOKEN_B, {"consumer_blog_id": str(ObjectId())}
            )

        self.assertEqual(response.status_code, 500)
        send.assert_not_called()

    async def test_producer_check_connection(self):
        url = "/api/producers/{}/check_connection".format(self.producer_a)
        await self.assert_refused("GET", url)

        with patch(
            "liveblog.syndication.tasks.send_api_request",
            return_value=remote_response(200, {}),
        ):
            response = await self.request("GET", url, TOKEN_A)
            self.assertEqual(response.status_code, 200)

            response = await self.request("GET", url, TOKEN_B)
            self.assertEqual(response.status_code, 404)

    async def test_consumer_check_connection(self):
        url = "/api/consumers/{}/check_connection".format(self.consumer_a)
        await self.assert_refused("GET", url)

        response = await self.request("GET", url, TOKEN_A)
        self.assertEqual(response.status_code, 200)

        response = await self.request("GET", url, TOKEN_B)
        self.assertEqual(response.status_code, 404)

    async def test_blogs_syndicate_checks_the_consumer_api_key(self):
        url = "/api/syndication/blogs/{}/syndicate".format(self.blog_a)
        body = {"consumer_blog_id": str(self.consumer_blog)}
        with patch.object(
            syndication_module.send_posts_to_consumer, "delay", new_callable=MagicMock
        ) as send:
            for method in ("POST", "PATCH", "DELETE"):
                await self.assert_refused(
                    method, url, tokens=(None, BAD_TOKEN, TOKEN_A), body=body
                )

            response = await self.request("POST", url, CONSUMER_KEY_A, {})
            self.assertEqual(response.status_code, 422)

            response = await self.request("POST", url, CONSUMER_KEY_A, body)
            self.assertEqual(response.status_code, 201)
            self.assertEqual(
                (await self.json(response))["producer_blog_title"], "Blog Alpha"
            )

            response = await self.request(
                "PATCH", url, CONSUMER_KEY_A, dict(body, auto_retrieve=False)
            )
            self.assertEqual(response.status_code, 200)

            response = await self.request("DELETE", url, CONSUMER_KEY_A, body)
            self.assertEqual(response.status_code, 204)

        # Only the creation sends the posts: the PATCH updates without service hooks.
        self.assertEqual(send.call_count, 1)

    async def test_blogs_syndicate_stays_in_the_consumer_tenant(self):
        body = {"consumer_blog_id": str(self.consumer_blog)}
        out = self.app.data.mongo.pymongo(resource="syndication_out").db[
            "syndication_out"
        ]
        with patch.object(
            syndication_module.send_posts_to_consumer, "delay", new_callable=MagicMock
        ):
            response = await self.request(
                "POST",
                "/api/syndication/blogs/{}/syndicate".format(self.blog_b),
                CONSUMER_KEY_A,
                body,
            )
            self.assertEqual(response.status_code, 409)
            self.assertEqual(out.count_documents({}), 0)

            response = await self.request(
                "POST",
                "/api/syndication/blogs/{}/syndicate".format(self.blog_a),
                CONSUMER_KEY_A,
                body,
            )
            self.assertEqual(response.status_code, 201)

        stored = out.find_one({"blog_id": self.blog_a})
        self.assertEqual(stored["tenant_id"], self.tenant_a)

    async def test_webhook_checks_the_blog_token(self):
        url = "/api/syndication/webhook"
        producer_post = {"_id": "urn:remote-post", "post_status": "open", "groups": []}
        item = {"item_type": "text", "text": "<p>Remote</p>", "group_type": "default"}
        body = {"items": [item], "post": producer_post}

        for method in ("POST", "PUT", "DELETE"):
            await self.assert_refused(
                method, url, tokens=(None, BAD_TOKEN, TOKEN_A), body=body
            )

        response = await self.request("GET", url)
        self.assertEqual(response.status_code, 200)

        # The posts service invalidates the blog cache, which app.py sets up.
        blog_cache = patch.object(self.app, "blog_cache", MagicMock(), create=True)
        blog_cache.start()
        self.addCleanup(blog_cache.stop)

        response = await self.request("POST", url, BLOG_TOKEN_A, {})
        self.assertEqual(response.status_code, 400)

        response = await self.request("POST", url, BLOG_TOKEN_A, body)
        self.assertEqual(response.status_code, 201)
        post_id = (await self.json(response))["post_id"]

        archive = self.app.data.mongo.pymongo(resource="archive").db["archive"]
        post = archive.find_one({"_id": post_id})
        self.assertEqual(post["tenant_id"], self.tenant_a)
        self.assertEqual(str(post["blog"]), str(self.blog_a))

        response = await self.request("POST", url, BLOG_TOKEN_A, body)
        self.assertEqual(response.status_code, 409)

        response = await self.request("PUT", url, BLOG_TOKEN_A, body)
        self.assertEqual(response.status_code, 200)

        response = await self.request("DELETE", url, BLOG_TOKEN_A, body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual((await self.json(response))["post_id"], post_id)
