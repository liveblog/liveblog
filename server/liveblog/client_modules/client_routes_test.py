import json
from datetime import timedelta

from bson import ObjectId
from flask_caching import Cache
from superdesk.utc import utcnow

from liveblog.client_modules.client_modules import (
    blog_posts_blueprint,
    voting_blueprint,
)
from liveblog.common import BlogCache
from liveblog.tests.base import TestCase


class ClientRoutesTestCase(TestCase):
    @classmethod
    async def asyncSetUpClass(cls):
        await super().asyncSetUpClass()
        for blueprint in (blog_posts_blueprint, voting_blueprint):
            if blueprint.name not in cls.app.blueprints:
                cls.app.register_blueprint(blueprint)
        cls.app.cache = Cache(cls.app, config={"CACHE_TYPE": "SimpleCache"})
        cls.app.blog_cache = BlogCache(cache=cls.app.cache)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.app.cache.clear()
        self.client = self.app.test_client()
        self.alpha = self.create_tenant("Alpha")
        self.bravo = self.create_tenant("Bravo")

    def create_tenant(self, name):
        tenant_id = ObjectId()
        self.app.data.insert("tenants", [{"_id": tenant_id, "name": name}])
        user_id = self.app.data.insert(
            "users",
            [
                {
                    "username": "author-" + name,
                    "email": "author-{}@example.com".format(name),
                    "display_name": "Author " + name,
                    "tenant_id": tenant_id,
                }
            ],
        )[0]
        blog_id = ObjectId()
        self.app.data.insert(
            "blogs",
            [
                {
                    "_id": blog_id,
                    "tenant_id": tenant_id,
                    "title": "Blog " + name,
                    "blog_preferences": {"theme": "default", "language": "en"},
                    "users_can_comment": "enabled",
                    "start_date": utcnow() - timedelta(hours=1),
                    "members": [],
                }
            ],
        )
        poll_id = self.app.data.insert(
            "polls",
            [
                {
                    "blog": blog_id,
                    "tenant_id": tenant_id,
                    "poll_body": {
                        "question": "Question " + name,
                        "answers": [
                            {"option": "Yes", "votes": 0},
                            {"option": "No", "votes": 0},
                        ],
                    },
                }
            ],
        )[0]
        item_id = "urn:{}-item".format(name)
        self.app.data.insert(
            "archive",
            [
                {
                    "_id": item_id,
                    "guid": item_id,
                    "particular_type": "item",
                    "item_type": "text",
                    "type": "text",
                    "text": "TEXT-" + name,
                    "blog": blog_id,
                    "tenant_id": tenant_id,
                    "original_creator": user_id,
                }
            ],
        )
        post_id = "urn:{}-post".format(name)
        self.app.data.insert(
            "archive",
            [
                {
                    "_id": post_id,
                    "guid": post_id,
                    "particular_type": "post",
                    "type": "composite",
                    "blog": blog_id,
                    "tenant_id": tenant_id,
                    "post_status": "open",
                    "deleted": False,
                    "sticky": False,
                    "lb_highlight": False,
                    "published_date": utcnow() - timedelta(minutes=1),
                    "original_creator": user_id,
                    "publisher": {"_id": user_id, "display_name": "Author " + name},
                    "groups": [
                        {"id": "root", "refs": [{"idRef": "main"}]},
                        {"id": "main", "refs": [{"residRef": item_id}]},
                    ],
                }
            ],
        )
        return {"tenant": tenant_id, "blog": blog_id, "poll": poll_id}

    async def request(self, method, url, **kwargs):
        # A fresh app context per request, so the test's `flask.g` is not reused.
        async with self.app.app_context():
            response = await self.client.open(url, method=method, **kwargs)
            response.body = await response.get_data()
        return response

    def votes(self, poll_id):
        poll = self.app.data.mongo.find_one_raw("polls", _id=poll_id)
        return {a["option"]: a["votes"] for a in poll["poll_body"]["answers"]}

    async def vote(self, poll_id, option):
        return await self.request(
            "POST",
            "/api/client_poll_vote/{}".format(poll_id),
            json={"option_selected": option},
        )

    async def test_vote_counts_on_the_poll_of_its_own_tenant(self):
        response = await self.vote(self.alpha["poll"], "Yes")
        self.assertEqual(response.status_code, 201, response.body)
        self.assertEqual(json.loads(response.body)["_status"], "OK")

        response = await self.vote(self.bravo["poll"], "No")
        self.assertEqual(response.status_code, 201, response.body)

        self.assertEqual(self.votes(self.alpha["poll"]), {"Yes": 1, "No": 0})
        self.assertEqual(self.votes(self.bravo["poll"]), {"Yes": 0, "No": 1})

    async def test_vote_without_option_gets_400(self):
        response = await self.request(
            "POST", "/api/client_poll_vote/{}".format(self.alpha["poll"]), json={}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.votes(self.alpha["poll"]), {"Yes": 0, "No": 0})

    async def test_posts_are_read_in_the_tenant_of_their_blog(self):
        for tenant in (self.alpha, self.bravo):
            response = await self.request(
                "GET", "/api/v2/client_blogs/{}/posts".format(tenant["blog"])
            )
            self.assertEqual(response.status_code, 200, response.body)
            data = json.loads(response.body)
            self.assertEqual(len(data["_items"]), 1)
            self.assertEqual(data["_items"][0]["blog"], str(tenant["blog"]))

    async def test_posts_with_invalid_paging_get_403(self):
        url = "/api/v2/client_blogs/{}/posts".format(self.alpha["blog"])
        for query in ("page=0", "limit=1000", "ordering=random", "sticky=maybe"):
            response = await self.request("GET", url + "?" + query)
            self.assertEqual(response.status_code, 403, query)

    async def amp_comment(self, form):
        return await self.request("POST", "/api/client_item_comments/", form=form)

    async def test_amp_comment_is_created_in_the_blog_tenant(self):
        response = await self.amp_comment(
            {
                "text": "AMP comment",
                "commenter": "Reader",
                "client_blog": str(self.bravo["blog"]),
                "__amp_source_origin": "https://amp.example",
            }
        )
        self.assertEqual(response.status_code, 201, response.body)
        self.assertEqual(
            response.headers["AMP-Access-Control-Allow-Source-Origin"],
            "https://amp.example",
        )

        archive = self.app.data.mongo.pymongo("archive").db["archive"]
        item = archive.find_one({"item_type": "comment", "text": "AMP comment"})
        self.assertEqual(item["tenant_id"], self.bravo["tenant"])
        post = archive.find_one(
            {"post_status": "comment", "groups.refs.residRef": item["_id"]}
        )
        self.assertEqual(post["tenant_id"], self.bravo["tenant"])

    async def test_amp_comment_for_unknown_blog_gets_404(self):
        response = await self.amp_comment(
            {
                "text": "AMP comment",
                "commenter": "Reader",
                "client_blog": str(ObjectId()),
            }
        )
        self.assertEqual(response.status_code, 404)

    async def test_amp_comment_without_text_gets_400(self):
        response = await self.amp_comment(
            {"commenter": "Reader", "client_blog": str(self.alpha["blog"])}
        )
        self.assertEqual(response.status_code, 400)
