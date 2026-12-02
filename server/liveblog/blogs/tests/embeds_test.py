from datetime import timedelta

from bson import ObjectId
from superdesk import get_resource_service
from superdesk.utc import utcnow

from liveblog.blogs.blogslist import bloglist_blueprint
from liveblog.blogs.embeds import embed_blueprint
from liveblog.tenancy.context import system_context
from liveblog.tests.base import TestCase


class EmbedViewsTestCase(TestCase):
    @classmethod
    async def asyncSetUpClass(cls):
        await super().asyncSetUpClass()
        cls.app.register_blueprint(embed_blueprint)
        cls.app.register_blueprint(bloglist_blueprint)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        with system_context():
            get_resource_service("themes").update_registered_theme_with_local_files()
        self.alpha = self.create_blog("Alpha")
        self.bravo = self.create_blog("Bravo")

    def create_blog(self, label, status="open", subscription_level="network"):
        tenant_id = ObjectId()
        self.app.data.insert(
            "tenants",
            [
                {
                    "_id": tenant_id,
                    "name": label,
                    "subscription_level": subscription_level,
                }
            ],
        )
        blog_id = ObjectId()
        self.app.data.insert(
            "blogs",
            [
                {
                    "_id": blog_id,
                    "tenant_id": tenant_id,
                    "title": f"Blog {label}",
                    "blog_preferences": {"theme": "default", "language": "en"},
                    "blog_status": status,
                    "start_date": utcnow() - timedelta(hours=1),
                    "members": [],
                    "public_urls": {"output": {}, "theme": {}},
                }
            ],
        )

        marker = label.upper()
        texts = {
            "regular": f"{marker}-REGULAR",
            "sticky": f"{marker}-STICKY",
            "objectid": f"{marker}-OBJECTID",
        }
        for minutes, (kind, text) in enumerate(texts.items(), start=1):
            item_id = f"urn:{label}-item-{kind}"
            item = {
                "_id": item_id,
                "guid": item_id,
                "particular_type": "item",
                "item_type": "text",
                "type": "text",
                "text": f"<p>{text}</p>",
                "blog": blog_id,
                "tenant_id": tenant_id,
            }
            if kind == "objectid":
                item["meta"] = {"source_id": ObjectId()}
            self.app.data.insert("archive", [item])

            post_id = f"urn:{label}-post-{kind}"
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
                        "sticky": kind == "sticky",
                        "lb_highlight": False,
                        "published_date": utcnow() - timedelta(minutes=minutes),
                        "order": float(minutes),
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
                ],
            )

        output_id = ObjectId()
        self.app.data.insert(
            "outputs",
            [
                {
                    "_id": output_id,
                    "name": f"Output {label}",
                    "blog": blog_id,
                    "tenant_id": tenant_id,
                    "tags": [],
                    "style": {"background-color": "#eeeeee"},
                    "settings": {"frequency": 4, "order": 1},
                    "deleted": False,
                }
            ],
        )
        return {
            "blog_id": str(blog_id),
            "output_id": str(output_id),
            "texts": list(texts.values()),
        }

    async def get(self, path):
        response = await self.app.test_client().get(path)
        return response.status_code, await response.get_data(as_text=True)

    def assertPosts(self, body, blog):
        for text in blog["texts"]:
            self.assertIn(text, body)

    async def test_embed_renders_the_posts_with_seo_themes(self):
        blog_id = self.alpha["blog_id"]
        for path in (
            f"/embed/{blog_id}",
            f"/embed/{blog_id}?theme=amp",
            f"/embed/{blog_id}/theme/amp",
        ):
            with self.subTest(path=path):
                status, body = await self.get(path)
                self.assertEqual(status, 200)
                self.assertPosts(body, self.alpha)

    async def test_embed_serialises_the_blog_with_its_object_ids(self):
        blog_id = self.alpha["blog_id"]
        status, body = await self.get(f"/embed/{blog_id}/theme/classic")
        self.assertEqual(status, 200)
        self.assertIn(f'"_id": "{blog_id}"', body)

    async def test_embed_of_an_output_channel(self):
        blog_id = self.alpha["blog_id"]
        output_id = self.alpha["output_id"]
        for path in (
            f"/embed/{blog_id}/{output_id}",
            f"/embed/{blog_id}/{output_id}/theme/default/",
            f"/embed/{blog_id}/{output_id}/theme/amp/",
        ):
            with self.subTest(path=path):
                status, body = await self.get(path)
                self.assertEqual(status, 200)
                self.assertPosts(body, self.alpha)
                self.assertIn("background-color: #eeeeee", body)

    async def test_embed_shows_only_the_posts_of_the_requested_blog(self):
        status, body = await self.get(f"/embed/{self.bravo['blog_id']}")
        self.assertEqual(status, 200)
        self.assertPosts(body, self.bravo)
        for text in self.alpha["texts"]:
            self.assertNotIn(text, body)

        status, body = await self.get(f"/embed/{self.alpha['blog_id']}")
        self.assertEqual(status, 200)
        self.assertPosts(body, self.alpha)
        for text in self.bravo["texts"]:
            self.assertNotIn(text, body)

    async def test_embed_of_a_closed_blog_without_archived_blogs(self):
        closed = self.create_blog("Charlie", status="closed", subscription_level="solo")
        status, body = await self.get(f"/embed/{closed['blog_id']}")
        self.assertEqual(status, 200)
        self.assertIn("This live blog has finished and is no longer available.", body)

    async def test_iframe_and_overview(self):
        blog_id = self.alpha["blog_id"]
        status, body = await self.get(f"/embed/iframe/{blog_id}")
        self.assertEqual(status, 200)
        self.assertIn("<title>Blog Alpha</title>", body)

        status, body = await self.get(f"/embed/{blog_id}/overview")
        self.assertEqual(status, 200)
        self.assertIn(f'src="/embed/{blog_id}?theme=default"', body)

    async def test_unknown_blog_is_not_found(self):
        for path in (
            f"/embed/{ObjectId()}",
            "/embed/unknown",
            f"/embed/iframe/{ObjectId()}",
        ):
            with self.subTest(path=path):
                status, body = await self.get(path)
                self.assertEqual(status, 404)
                self.assertEqual(body, "blog not found")

    async def test_blogslist_embed(self):
        status, body = await self.get("/blogslist_embed")
        self.assertEqual(status, 200)
        self.assertIn("<title>Blogs list</title>", body)
