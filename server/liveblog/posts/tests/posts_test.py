import datetime
import unittest

import liveblog.blogs as blogs
import liveblog.items as items
import liveblog.liveblog_users as liveblog_users_app
import liveblog.polls as polls
import liveblog.posts as posts
import liveblog.tenants as tenants
import liveblog.syndication as syndication
import superdesk.users as users_app
import liveblog.client_modules as client_modules_app
import liveblog.advertisements as advertisements

from bson import ObjectId
from unittest.mock import patch

from liveblog.tests.tenant_test_case import TenantAwareTestCase
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError
from liveblog.posts.posts import get_publisher, merge_flag_users, private_draft_filter
from liveblog.posts.tasks import (
    update_post_blog_data,
    update_post_blog_embed,
    update_scheduled_post_blog_data,
)
from liveblog.posts.utils import (
    check_content_diff,
    find_ref_items,
    validate_post_refs,
)
from liveblog.tenancy.context import system_context
from liveblog.common import run_once
from liveblog.blogs.blog import Blog
from liveblog.themes.template.filters import ampsupport


class PostsModuleTestCase(TenantAwareTestCase):
    test_config = {
        "LIVEBLOG_DEBUG": True,
        "EMBED_PROTOCOL": "http://",
        "CORS_ENABLED": False,
        "DEBUG": False,
    }

    @run_once
    def setup_test_case(self):
        init_apps = [
            tenants,
            blogs,
            posts,
            syndication,
            client_modules_app,
            users_app,
            advertisements,
            polls,
            items,
            liveblog_users_app,
        ]
        for lb_app in init_apps:
            lb_app.init_app(self.app)

        self.client = self.app.test_client()

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.app.config.update(self.test_config)
        self.setup_test_case()
        self.setup_tenant_and_user()
        self.posts_service = get_resource_service("posts")
        self.blog_posts_service = get_resource_service("blog_posts")

        # Use the tenant-aware user from parent class
        self.user_list = [
            {
                "_id": self.user["_id"],
                "tenant_id": self.tenant_id,
                "_etag": "hash",
                "_created": "now",
                "_updated": "nowish",
                "username": self.user["username"],
                "display_name": "admin",
                "sign_off": "off",
                "byline": "by",
                "email": "admin@example.com",
            }
        ]

        self.user_ids = [self.user["_id"]]
        self.user["privileges"] = {"publish_post": 1, "submit_post": 1}
        self.set_user_context(self.user)

        self.private_draft_filter = {
            "bool": {
                "should": [
                    {"term": {"post_status": "open"}},
                    {"term": {"post_status": "submitted"}},
                    {"term": {"post_status": "comment"}},
                    {"term": {"post_status": "ad"}},
                ]
            }
        }

        self.blogs_list = [
            {
                "_id": "blog_one",
                "tenant_id": self.tenant_id,
                "_created": "2018-03-27T12:04:58+00:00",
                "_etag": "b962afec2413ddf43fcf0273a1a422a2fec1e34d",
                "_type": "blogs",
                "_updated": "2018-04-03T05:54:32+00:00",
                "blog_preferences": {"language": "en", "theme": "classic"},
                "blog_status": "open",
                "category": "",
                "description": "title: end to end Five",
                "firstcreated": "2018-03-27T12:04:58+00:00",
                "last_created_post": {
                    "_id": "urn:newsml:localhost:2018-04-03T11:12:43.187311:ad5e39b1-2fb2-4676-bd2f-425dca184765",
                    "_updated": "2018-04-03T05:42:43+00:00",
                },
                "last_updated_post": {
                    "_id": "urn:newsml:localhost:2018-04-03T11:12:43.187311:ad5e39b1-2fb2-4676-bd2f-425dca184765",
                    "_updated": "2018-04-03T05:43:12+00:00",
                },
                "market_enabled": False,
                "members": [],
                "original_creator": self.user_ids[0],
                "picture": "urn:newsml:localhost:2018-03-27T17:34:58.093848:973b4459-5511-45fc-9bfe-4855159ea917",
                "picture_renditions": {
                    "baseImage": {
                        "height": 1075,
                        "href": "http://localhost:5000/api/upload/5aba336a4d003d44ee714c13/raw?_schema=http",
                        "media": "5aba336a4d003d44ee714c13",
                        "mimetype": "image/jpeg",
                        "width": 1920,
                    },
                    "original": {
                        "height": 168,
                        "href": "http://localhost:5000/api/upload/5aba336a4d003d44ee714c0d/raw?_schema=http",
                        "media": "5aba336a4d003d44ee714c0d",
                        "mimetype": "image/jpeg",
                        "width": 300,
                    },
                    "thumbnail": {
                        "height": 268,
                        "href": "http://localhost:5000/api/upload/5aba336a4d003d44ee714c11/raw?_schema=http",
                        "media": "5aba336a4d003d44ee714c11",
                        "mimetype": "image/jpeg",
                        "width": 480,
                    },
                    "viewImage": {
                        "height": 716,
                        "href": "http://localhost:5000/api/upload/5aba336a4d003d44ee714c0f/raw?_schema=http",
                        "media": "5aba336a4d003d44ee714c0f",
                        "mimetype": "image/jpeg",
                        "width": 1280,
                    },
                },
                "picture_url": "http://localhost:5000/api/upload/5aba336a4d003d44ee714c0f/raw?_schema=http",
                "posts_order_sequence": 1,
                "public_urls": {"output": {}, "theme": {}},
                "start_date": "2018-03-27T12:04:58+00:00",
                "syndication_enabled": "False",
                "theme_settings": {
                    "authorNameFormat": "display_name",
                    "authorNameLinksToEmail": False,
                    "blockSearchEngines": False,
                    "canComment": False,
                    "datetimeFormat": "lll",
                    "hasHighlights": False,
                    "infinitScroll": True,
                    "language": "en",
                    "livestream": False,
                    "livestreamAutoplay": False,
                    "loadNewPostsManually": True,
                    "permalinkDelimiter": "?",
                    "postOrder": "editorial",
                    "postsPerPage": 20,
                    "showAuthor": True,
                    "showAuthorAvatar": True,
                    "showDescription": True,
                    "showGallery": False,
                    "showImage": True,
                    "showSocialShare": True,
                    "showSyndicatedAuthor": False,
                    "showTitle": True,
                },
                "title": "title: end to end Five",
                "total_posts": 3,
                "versioncreated": "2018-03-27T12:04:58+00:00",
            }
        ]
        # Create blogs
        self.blogs_ids = self.app.data.insert("client_blogs", self.blogs_list)

        self.polls = [
            {
                "_created": "2024-02-07T07:18:11+00:00",
                "_etag": "654eeec87a0b297f220467d20d836a551398e28c",
                "_id": ObjectId("65c32eb35c29be1d62515d59"),
                "_links": {
                    "self": {"href": "polls/65c32eb35c29be1d62515d59", "title": "Poll"}
                },
                "_status": "OK",
                "_updated": "2024-02-07T07:18:11+00:00",
                "blog": self.blogs_ids[0],
                "firstcreated": "2024-02-07T07:18:11+00:00",
                "group_type": "default",
                "item_type": "poll",
                "meta": {},
                "original_creator": self.user_ids[0],
                "particular_type": "poll",
                "poll_body": {
                    "active_until": "2024-02-09T23:59:59+00:00",
                    "question": "Do you think Liveblog is the best ?",
                    "answers": [
                        {"option": "Yes", "votes": 0},
                        {"option": "No", "votes": 0},
                    ],
                },
                "text": "Sample poll",
                "versioncreated": "2024-02-07T07:18:11+00:00",
                "tenant_id": self.tenant_id,
            },
            {
                "_created": "2024-02-07T07:18:11+00:00",
                "_etag": "654eeec87a0b297f220467d20d836a551398e28c",
                "_id": ObjectId("65c32eb35c29be1d62515d60"),
                "_links": {
                    "self": {"href": "polls/65c32eb35c29be1d62515d60", "title": "Poll"}
                },
                "_status": "OK",
                "_updated": "2024-02-07T07:18:11+00:00",
                "blog": self.blogs_ids[0],
                "firstcreated": "2024-02-07T07:18:11+00:00",
                "group_type": "default",
                "item_type": "poll",
                "meta": {},
                "original_creator": self.user_ids[0],
                "particular_type": "poll",
                "poll_body": {
                    "active_until": "2024-02-10T23:59:59+00:00",
                    "question": "Do you think Liveblog is the best ?",
                    "answers": [
                        {"option": "Yes", "votes": 0},
                        {"option": "No", "votes": 0},
                    ],
                },
                "text": "Sample poll",
                "versioncreated": "2024-02-07T07:18:11+00:00",
                "tenant_id": self.tenant_id,
            },
        ]

        self.polls_ids = self.app.data.insert("polls", self.polls)

        self.items = [
            {
                "tenant_id": self.tenant_id,
                "_created": "2018-04-03T05:42:43+00:00",
                "_current_version": 1,
                "_id": "urn:newsml:localhost:2018-04-03T11:12:43.086751:9472f874-6fae-4050-be10-419845e33c06",
                "_etag": "e853a91469eab17a12ddb0ab5b6047b2f82f5faa",
                "_updated": "2018-04-03T05:42:43+00:00",
                "blog": self.blogs_ids[0],
                "event_id": "tag:localhost:2018:debb9d1f-f08c-490d-9191-d449b4fb4e5f",
                "family_id": "urn:newsml:localhost:2018-04-03T11:12:43.086751:9472f874-6fae-4050-be10-419845e33c06",
                "firstcreated": "2018-04-03T05:42:43+00:00",
                "flags": {
                    "marked_archived_only": False,
                    "marked_for_legal": False,
                    "marked_for_not_publication": False,
                    "marked_for_sms": False,
                },
                "format": "HTML",
                "genre": [{"name": "Article (news)", "qcode": "Article"}],
                "group_type": "default",
                "guid": "urn:newsml:localhost:2018-04-03T11:12:43.086751:9472f874-6fae-4050-be10-419845e33c06",
                "item_type": "text",
                "language": "en",
                "linked_in_packages": [
                    {
                        "package": "urn:newsml:localhost:2018-04-03T11:12:43.187311:ad5e39b1-2fb2-4676-bd2f-425dca184765"
                    }
                ],
                "meta": {},
                "operation": "create",
                "original_creator": self.user_ids[0],
                "particular_type": "item",
                "place": [],
                "priority": 3,
                "pubstatus": "usable",
                "schedule_settings": {"time_zone": None, "utc_embargo": None},
                "sign_off": "abc",
                "source": "Liveblog",
                "state": "draft",
                "text": "post #1<br>",
                "type": "text",
                "unique_id": 234,
                "unique_name": "#234",
                "urgency": 3,
                "version_creator": self.user_ids[0],
                "versioncreated": "2018-04-03T05:42:43+00:00",
            },
            {
                "tenant_id": self.tenant_id,
                "_created": "2018-04-13T06:48:23+00:00",
                "_current_version": 1,
                "_etag": "544b8670ad6e16154e4d71730ae01cd68cb6b539",
                "_id": "urn:newsml:localhost:2018-04-13T12:18:23.258732:2a4a8c45-aae6-4d7a-8193-04d7de5b133c",
                "_updated": "2018-04-13T06:48:23+00:00",
                "blog": self.blogs_ids[0],
                "event_id": "tag:localhost:2018:4c730de0-f91e-46e9-9961-b96cf2a845a4",
                "family_id": "urn:newsml:localhost:2018-04-13T12:18:23.258732:2a4a8c45-aae6-4d7a-8193-04d7de5b133c",
                "firstcreated": "2018-04-13T06:48:23+00:00",
                "flags": {
                    "marked_archived_only": False,
                    "marked_for_legal": False,
                    "marked_for_not_publication": False,
                    "marked_for_sms": False,
                },
                "format": "HTML",
                "genre": [{"name": "Article (news)", "qcode": "Article"}],
                "group_type": "default",
                "guid": "urn:newsml:localhost:2018-04-13T12:18:23.258732:2a4a8c45-aae6-4d7a-8193-04d7de5b133c",
                "item_type": "image",
                "language": "en",
                "linked_in_packages": [
                    {
                        "package": "urn:newsml:localhost:2018-04-03T11:12:43.187311:ad5e39b1-2fb2-4676-bd2f-425dca184765"
                    }
                ],
                "meta": {
                    "caption": "deep",
                    "credit": "by eta",
                    "media": {
                        "_id": "urn:newsml:localhost:2018-04-13T12:17:51.591460:7e647f67-72af-4384-9861-47fcd1318b6b",
                        "_url": "http://localhost:5000/api/upload-raw/5ad052984d003d28097d794a.jpg",
                        "renditions": {
                            "baseImage": {
                                "height": 1080,
                                "href": "http://localhost:5000/api/upload-raw/5ad052974d003d28097d7948.jpg",
                                "media": "5ad052974d003d28097d7948",
                                "mimetype": "image/jpeg",
                                "width": 1622,
                            },
                            "original": {
                                "height": 183,
                                "href": "http://localhost:5000/api/upload-raw/5ad052974d003d28097d7946.jpg",
                                "media": "5ad052974d003d28097d7946",
                                "mimetype": "image/jpeg",
                                "width": 275,
                            },
                            "thumbnail": {
                                "height": 319,
                                "href": "http://localhost:5000/api/upload-raw/5ad052984d003d28097d794a.jpg",
                                "media": "5ad052984d003d28097d794a",
                                "mimetype": "image/jpeg",
                                "width": 480,
                            },
                            "viewImage": {
                                "height": 720,
                                "href": "http://localhost:5000/api/upload-raw/5ad052984d003d28097d794c.jpg",
                                "media": "5ad052984d003d28097d794c",
                                "mimetype": "image/jpeg",
                                "width": 1081,
                            },
                        },
                    },
                },
                "operation": "create",
                "original_creator": self.user_ids[0],
                "particular_type": "item",
                "place": [],
                "priority": 3,
                "pubstatus": "usable",
                "schedule_settings": {"time_zone": None, "utc_embargo": None},
                "sign_off": "abc",
                "source": "Liveblog",
                "state": "draft",
                "text": '<figure>    <img src="http://localhost:5000/api/upload-raw/5ad052984d003d28097d794a.jpg" '
                + 'alt="" srcset="http://localhost:5000/api/upload-raw/5ad052974d003d28097d7948.jpg 1622w,'
                + "http://localhost:5000/api/upload-raw/5ad052974d003d28097d7946.jpg 275w,"
                + " http://localhost:5000/api/upload-raw/5ad052984d003d28097d794c.jpg 1081w,"
                + ' http://localhost:5000/api/upload-raw/5ad052984d003d28097d794a.jpg 480w"/>'
                + "    <figcaption></figcaption></figure>",
                "type": "text",
                "unique_id": 489,
                "unique_name": "#489",
                "urgency": 3,
                "version_creator": self.user_ids[0],
                "versioncreated": "2018-04-13T06:48:23+00:00",
            },
        ]

        self.items_ids = self.app.data.insert("items", self.items)

        self.post_comments = [
            {
                "_id": ObjectId("65c69c310f565268cb598807"),
                "post_id": "urn:newsml:localhost:2018-04-03T11:12:43.187311:ad5e39b1-2fb2-4676-bd2f-425dca184765",
                "author_name": "John Doe",
                "text": "Any random comment from myself",
                "is_published": False,
                "_updated": "2024-02-09T21:42:09.000Z",
                "_created": "2024-02-09T21:42:09.000Z",
                "item_type": "post_comment",
                "_etag": "680f7656e1ea09eae89bee39d370f9594d9c6e18",
                "tenant_id": self.tenant_id,
            }
        ]

        self.post_comments_ids = self.app.data.insert(
            "post_comments", self.post_comments
        )

        self.blog_posts = [
            {
                "tenant_id": self.tenant_id,
                "_created": "2018-04-03T05:42:43+00:00",
                "_current_version": 1,
                "_etag": "0ad2b3f00e13ebad62e74d8d9a500991ba09f1b7",
                "_links": {
                    "self": {
                        "href": "/posts/urn:newsml:localhost:2018-04-03T11:12:43.187311:ad5e39b1"
                        + "-2fb2-4676-bd2f-425dca184765",
                        "title": "Posts",
                    }
                },
                "_type": "archive",
                "_updated": "2018-04-03T05:42:43+00:00",
                "blog": self.blogs_ids[0],
                "content_updated_date": "2018-04-03T05:42:43+00:00",
                "deleted": False,
                "event_id": "tag:localhost:2018:9f525062-1de7-414e-98f3-2e1e07e24a34",
                "family_id": "urn:newsml:localhost:2018-04-03T11:12:43.187311:ad5e39b1-2fb2-4676-bd2f-425dca184765",
                "firstcreated": "2018-04-03T05:42:43+00:00",
                "flags": {
                    "marked_archived_only": False,
                    "marked_for_legal": False,
                    "marked_for_not_publication": False,
                    "marked_for_sms": False,
                },
                "format": "HTML",
                "genre": [{"name": "Article (news)", "qcode": "Article"}],
                "groups": [
                    {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
                    {
                        "id": "main",
                        "refs": [
                            {
                                "item": self.items[0],
                                "residRef": self.items_ids[0],
                                "type": "text",
                            },
                            {
                                "item": self.items[1],
                                "residRef": self.items_ids[1],
                                "type": "text",
                            },
                            {
                                "item": self.post_comments[0],
                                "residRef": self.post_comments_ids[0],
                                "location": "post_comments",
                                "type": "text",
                            },
                            {
                                "item": self.polls[0],
                                "residRef": self.polls_ids[0],
                                "location": "polls",
                                "type": "poll",
                            },
                        ],
                        "role": "grpRole:Main",
                    },
                ],
                "guid": "urn:newsml:localhost:2018-04-03T11:12:43.187311:ad5e39b1-2fb2-4676-bd2f-425dca184765",
                "language": "en",
                "lb_highlight": False,
                "operation": "create",
                "order": 0,
                "original_creator": self.user_ids[0],
                "particular_type": "post",
                "place": [],
                "post_items_type": "text",
                "post_status": "open",
                "priority": 3,
                "published_date": "2018-04-03T05:42:43+00:00",
                "publisher": {
                    "_created": "2018-03-07T06:12:44+00:00",
                    "_etag": "df24610ccfdacd030cd1c7919174ebcfb26c6864",
                    "_id": self.user_ids[0],
                    "_updated": "2018-04-03T05:35:44+00:00",
                    "byline": "by Edwin",
                    "display_name": "Edwin the admin",
                    "email": "abc@other.com",
                    "sign_off": "abc",
                    "username": "admin",
                },
                "pubstatus": "usable",
                "schedule_settings": {"time_zone": None, "utc_embargo": None},
                "sign_off": "abc",
                "source": "Liveblog",
                "state": "draft",
                "sticky": False,
                "type": "composite",
                "unique_id": 235,
                "unique_name": "#235",
                "urgency": 3,
                "version_creator": self.user_ids[0],
                "versioncreated": "2018-04-03T05:42:43+00:00",
            }
        ]

        self.blog_post_ids = self.app.data.insert("client_blog_posts", self.blog_posts)

        self.themes = [
            {
                "name": "classic",
                "seoTheme": True,
                "settings": {
                    "authorNameFormat": "display_name",
                    "authorNameLinksToEmail": False,
                    "blockSearchEngines": False,
                    "canComment": False,
                    "datetimeFormat": "lll",
                    "hasHighlights": False,
                    "infinitScroll": True,
                    "language": "en",
                    "livestream": False,
                    "livestreamAutoplay": False,
                    "loadNewPostsManually": True,
                    "permalinkDelimiter": "?",
                    "postOrder": "editorial",
                    "postsPerPage": 20,
                    "showAuthor": True,
                    "showAuthorAvatar": True,
                    "showDescription": True,
                    "showGallery": False,
                    "showImage": True,
                    "showSocialShare": True,
                    "showSyndicatedAuthor": False,
                    "showTitle": True,
                },
            }
        ]

        self.themes_ids = self.app.data.insert("themes", self.themes)

    def test_get_publisher_clean(self):
        with_session = self.user_list[0].copy()
        with_session["session"] = "nothing"
        self.set_user_context(with_session)
        publisher = get_publisher()
        # Publisher should match user_list[0] (without session, already has tenant_id)
        self.assertEqual(publisher, self.user_list[0])

    def test_get_publisher_none(self):
        # Clear user to test case where no user is set
        self.cleanup_user_context()
        publisher = get_publisher()
        self.assertEqual(publisher, None)

    def test_private_draft_filter_with_user(self):
        self.set_user_context(self.user_list[0])
        private_filter = self.private_draft_filter.copy()
        private_filter["bool"]["should"].append(
            {"term": {"original_creator": str(self.user_list[0]["_id"])}}
        )
        self.assertEqual(private_draft_filter(), self.private_draft_filter)

    def test_get_next_order_sequence(self):
        blog_id = str(self.blogs_ids[0])
        next_order = self.posts_service.get_next_order_sequence(blog_id)
        self.assertEqual(next_order, 1.00)

    def test_get_next_order_sequence_clean(self):
        blog_id = "none"
        next_order = self.posts_service.get_next_order_sequence(blog_id)
        self.assertEqual(next_order, 0.00)

    def test_check_post_permission(self):
        forbiddenError = False
        try:
            self.posts_service.check_post_permission(self.blog_posts[0])
        except SuperdeskApiError:
            forbiddenError = True
        self.assertEqual(forbiddenError, False)

    @patch("liveblog.posts.posts.current_user_has_privilege", return_value=False)
    def test_check_post_permission_denied(self, _):
        post = dict(self.blog_posts[0], post_status="open")
        with self.assertRaises(SuperdeskApiError) as ctx:
            self.posts_service.check_post_permission(post)
        self.assertEqual(ctx.exception.status_code, 403)

    @patch("liveblog.posts.tasks.is_seo_enabled", return_value=True)
    @patch("liveblog.posts.tasks.publish_blog_embeds_on_s3")
    def test_update_post_blog_embed(self, publish_embeds, _seo):
        update_post_blog_embed(self.blog_posts[0])

        # The blog has no public_url yet, so the task asks for it to be saved.
        publish_embeds.assert_called_once_with(
            self.blogs_list[0]["_id"], save=True, safe=True
        )

    @patch("liveblog.posts.tasks.get_resource_service")
    def test_update_post_blog_data(self, *mocks):
        fake_get_service = mocks[0]

        update_post_blog_data(self.blog_posts[0])

        fake_get_service().find.assert_called_with(
            {
                "$and": [
                    {"blog": self.blogs_list[0]["_id"]},
                    {"post_status": "open"},
                    {"deleted": False},
                ]
            }
        )
        total_posts = (
            fake_get_service()
            .find(
                {
                    "$and": [
                        {"blog": self.blogs_list[0]["_id"]},
                        {"post_status": "open"},
                        {"deleted": False},
                    ]
                }
            )
            .count()
        )
        blog = fake_get_service().find_one(req=None, _id=self.blogs_list[0]["_id"])
        fake_get_service().system_update.assert_called_with(
            self.blogs_list[0]["_id"],
            {
                "last_created_post": {
                    "_updated": self.blog_posts[0]["_updated"],
                    "_id": self.blog_posts[0]["_id"],
                },
                "total_posts": total_posts,
            },
            blog,
        )

    @patch("liveblog.posts.tasks.get_resource_service")
    def test_update_scheduled_post_blog_data_on_created(self, *mocks):
        fake_get_service = mocks[0]

        post = self.blog_posts[0]
        post["content_updated_date"] = datetime.datetime(2024, 7, 30, 10, 0)

        blog_id = self.blogs_list[0]["_id"]
        blog = {
            "_id": blog_id,
            "last_created_post": {
                "_id": "old_post_id",
                "_updated": datetime.datetime(2024, 7, 29, 10, 0),
            },
        }

        fake_get_service().find_one.return_value = blog

        update_scheduled_post_blog_data(post, action="created")

        fake_get_service().system_update.assert_called_with(
            blog_id,
            {
                "last_created_post": {
                    "_id": post["_id"],
                    "_updated": post["content_updated_date"],
                },
            },
            blog,
        )

    @patch("liveblog.posts.tasks.get_resource_service")
    def test_update_scheduled_post_blog_data_on_updated(self, *mocks):
        fake_get_service = mocks[0]

        post = self.blog_posts[0]
        post["content_updated_date"] = datetime.datetime(2024, 7, 30, 10, 0)

        blog_id = self.blogs_list[0]["_id"]
        blog = {
            "_id": blog_id,
            "last_updated_post": {
                "_id": "old_post_id",
                "_updated": datetime.datetime(2024, 7, 29, 10, 0),
            },
        }

        fake_get_service().find_one.return_value = blog

        update_scheduled_post_blog_data(post, action="updated")

        fake_get_service().system_update.assert_called_with(
            blog_id,
            {
                "last_updated_post": {
                    "_id": post["_id"],
                    "_updated": post["content_updated_date"],
                },
            },
            blog,
        )

    def test_related_items_map_fetches_resources_correctly(self):
        """
        `related_items_map` should fetch from related locations and from
        archive by default if location attribute is not present
        """
        related_items = self.blog_posts_service.related_items_map(self.blog_posts)

        assert len(related_items.keys()) == 4

        # default archieve item should be fetched
        assert self.items[0]["_id"] in related_items

        # item from `post_comment` should be also fetched
        assert str(self.post_comments[0]["_id"]) in related_items

    def test_check_content_diff_missing_groups(self):
        updates = {}
        original = self.blog_posts[0]
        assert not check_content_diff(updates, original)

    def test_check_content_diff_refs_length(self):
        updates = {"groups": [{}, {"refs": []}]}
        original = self.blog_posts[0]
        assert check_content_diff(updates, original)

    def test_check_content_diff_items(self):
        updates = {
            "groups": [
                {},
                {
                    "refs": [
                        {
                            "residRef": self.items_ids[1],
                            "type": "text",
                        },
                    ]
                },
            ]
        }
        original = {
            "groups": [
                {},
                {
                    "refs": [
                        {
                            "item": self.items[0],
                            "residRef": self.items_ids[0],
                            "type": "text",
                        },
                    ]
                },
            ]
        }
        assert check_content_diff(updates, original)
        assert not check_content_diff(original, original)

    def test_check_content_diff_original_ref_without_item(self):
        updates = {
            "groups": [{}, {"refs": [{"residRef": self.items_ids[0], "type": "text"}]}]
        }
        original = {"groups": [{}, {"refs": [{"residRef": "urn:test:missing-item"}]}]}
        assert check_content_diff(updates, original)

    def test_check_content_diff_polls(self):
        updates = {
            "groups": [
                {},
                {
                    "refs": [
                        {
                            "residRef": self.polls_ids[1],
                            "location": "polls",
                            "type": "poll",
                        },
                    ]
                },
            ]
        }
        original = {
            "groups": [
                {},
                {
                    "refs": [
                        {
                            "item": self.polls[0],
                            "residRef": self.polls_ids[0],
                            "location": "polls",
                            "type": "text",
                        },
                    ]
                },
            ]
        }
        assert check_content_diff(updates, original)
        assert not check_content_diff(original, original)

    def test_tenant_isolation_posts_not_visible_across_tenants(self):
        """Test that posts from one tenant are not visible to another tenant."""
        # Create a post in Tenant A (current tenant) using direct insert to archive
        post_tenant_a = {
            "_id": "urn:newsml:localhost:2026-02-04T10:00:00.000000:tenant-a-post",
            "tenant_id": self.tenant_id,
            "blog": self.blogs_ids[0],
            "post_status": "open",
            "particular_type": "post",
            "type": "composite",
            "deleted": False,
            "order": 1.0,
            "groups": [
                {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
                {"id": "main", "refs": [], "role": "grpRole:Main"},
            ],
        }
        post_a_ids = self.app.data.insert("archive", [post_tenant_a])
        post_a_id = post_a_ids[0]

        # Verify post was created with tenant_id
        post_a = self.posts_service.find_one(req=None, _id=post_a_id)
        self.assertEqual(post_a["tenant_id"], self.tenant_id)

        # Create Tenant B with a different user
        tenants_service = get_resource_service("tenants")
        tenant_b_id = tenants_service.post([{"name": "Tenant B"}])[0]

        user_b = {
            "_id": ObjectId(),
            "username": "user_b",
            "tenant_id": tenant_b_id,
            "privileges": {"publish_post": 1, "submit_post": 1},
        }

        # Create a blog for Tenant B using direct insert
        blog_b = {
            "_id": "blog_b",
            "title": "Blog B",
            "description": "Blog for Tenant B",
            "blog_status": "open",
            "tenant_id": tenant_b_id,
        }
        blog_b_ids = self.app.data.insert("blogs", [blog_b])

        # Switch to Tenant B user context
        self.set_user_context(user_b)

        # Create a post in Tenant B using direct insert to archive
        post_tenant_b = {
            "_id": "urn:newsml:localhost:2026-02-04T10:00:00.000000:tenant-b-post",
            "tenant_id": tenant_b_id,
            "blog": blog_b_ids[0],
            "post_status": "open",
            "particular_type": "post",
            "type": "composite",
            "deleted": False,
            "order": 1.0,
            "groups": [
                {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
                {"id": "main", "refs": [], "role": "grpRole:Main"},
            ],
        }
        post_b_ids = self.app.data.insert("archive", [post_tenant_b])
        post_b_id = post_b_ids[0]

        # Verify Tenant B's post has correct tenant_id
        post_b = self.posts_service.find_one(req=None, _id=post_b_id)
        self.assertEqual(post_b["tenant_id"], tenant_b_id)

        # Verify Tenant B cannot see Tenant A's post
        result = self.posts_service.find_one(req=None, _id=post_a_id)
        self.assertIsNone(result, "Tenant B should not see Tenant A's post")

        # Verify Tenant B can only see their own posts
        all_posts_b = list(self.posts_service.find({}))
        post_ids_b = [str(p["_id"]) for p in all_posts_b]
        self.assertIn(str(post_b_id), post_ids_b)
        self.assertNotIn(str(post_a_id), post_ids_b)

        # Switch back to Tenant A
        self.set_user_context(self.user)

        # Verify Tenant A can still see their post
        post_a_check = self.posts_service.find_one(req=None, _id=post_a_id)
        self.assertIsNotNone(post_a_check)
        self.assertEqual(post_a_check["tenant_id"], self.tenant_id)

        # Verify Tenant A cannot see Tenant B's post
        result = self.posts_service.find_one(req=None, _id=post_b_id)
        self.assertIsNone(result, "Tenant A should not see Tenant B's post")

    def test_tenant_filter_blocks_posts_without_tenant_id(self):
        """Test that posts without tenant_id or with wrong tenant_id are filtered out."""
        # Insert a post WITH the correct tenant_id - should be visible
        post_with_tenant = {
            "_id": "urn:newsml:localhost:2026-02-04T10:30:00.000000:with-tenant-post",
            "blog": self.blogs_ids[0],
            "post_status": "draft",
            "particular_type": "post",
            "type": "composite",
            "deleted": False,
            "order": 1.0,
            "tenant_id": self.tenant_id,  # Correct tenant
            "groups": [
                {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
                {"id": "main", "refs": [], "role": "grpRole:Main"},
            ],
        }
        post_with_tenant_ids = self.app.data.insert("archive", [post_with_tenant])

        # Should be able to retrieve it because it has the correct tenant_id
        visible_post = self.posts_service.find_one(
            req=None, _id=post_with_tenant_ids[0]
        )
        self.assertIsNotNone(visible_post, "Should see post with matching tenant_id")
        self.assertEqual(visible_post["tenant_id"], self.tenant_id)

        # Insert a post WITHOUT tenant_id - should NOT be visible
        post_without_tenant = {
            "_id": "urn:newsml:localhost:2026-02-04T10:31:00.000000:no-tenant-post",
            "blog": self.blogs_ids[0],
            "post_status": "draft",
            "particular_type": "post",
            "type": "composite",
            "deleted": False,
            "order": 2.0,
            "groups": [
                {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
                {"id": "main", "refs": [], "role": "grpRole:Main"},
            ],
        }
        post_without_tenant_ids = self.app.data.insert("archive", [post_without_tenant])

        # Should NOT be able to retrieve it
        invisible_post = self.posts_service.find_one(
            req=None, _id=post_without_tenant_ids[0]
        )
        self.assertIsNone(invisible_post, "Should not see post without tenant_id")

        # Insert a post with DIFFERENT tenant_id - should NOT be visible
        other_tenant_id = ObjectId()
        post_other_tenant = {
            "_id": "urn:newsml:localhost:2026-02-04T10:32:00.000000:other-tenant-post",
            "blog": self.blogs_ids[0],
            "post_status": "draft",
            "particular_type": "post",
            "type": "composite",
            "deleted": False,
            "order": 3.0,
            "tenant_id": other_tenant_id,  # Different tenant
            "groups": [
                {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
                {"id": "main", "refs": [], "role": "grpRole:Main"},
            ],
        }
        post_other_tenant_ids = self.app.data.insert("archive", [post_other_tenant])

        # Should NOT be able to retrieve the other tenant's post
        other_post = self.posts_service.find_one(req=None, _id=post_other_tenant_ids[0])
        self.assertIsNone(other_post, "Should not see post from different tenant")

    def test_tenant_filter_in_queries(self):
        """Test that queries automatically filter by tenant_id."""
        # Create multiple posts for Tenant A using direct insert
        posts_a = [
            {
                "_id": f"urn:newsml:localhost:2026-02-04T10:00:0{i}.000000:tenant-a-post-{i}",
                "tenant_id": self.tenant_id,
                "blog": self.blogs_ids[0],
                "post_status": "open",
                "particular_type": "post",
                "type": "composite",
                "deleted": False,
                "order": float(i),
                "groups": [
                    {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
                    {"id": "main", "refs": [], "role": "grpRole:Main"},
                ],
            }
            for i in range(3)
        ]
        post_a_ids = self.app.data.insert("client_blog_posts", posts_a)

        # Verify we can find all Tenant A posts
        all_posts_a = list(self.posts_service.find({}))
        self.assertGreaterEqual(len(all_posts_a), 3)

        # All posts should have the correct tenant_id
        for post in all_posts_a:
            self.assertEqual(post["tenant_id"], self.tenant_id)

        # Create Tenant B
        tenants_service = get_resource_service("tenants")
        tenant_b_id = tenants_service.post([{"name": "Tenant B"}])[0]

        user_b = {
            "_id": ObjectId(),
            "username": "user_b",
            "tenant_id": tenant_b_id,
            "privileges": {"publish_post": 1, "submit_post": 1},
        }

        blog_b = {
            "title": "Blog B",
            "description": "Blog for Tenant B",
            "tenant_id": tenant_b_id,
        }
        blog_b_ids = self.app.data.insert("client_blogs", [blog_b])

        # Switch to Tenant B
        self.set_user_context(user_b)

        # Create posts for Tenant B using direct insert
        posts_b = [
            {
                "_id": f"urn:newsml:localhost:2026-02-04T10:00:1{i}.000000:tenant-b-post-{i}",
                "tenant_id": tenant_b_id,
                "blog": blog_b_ids[0],
                "post_status": "open",
                "particular_type": "post",
                "type": "composite",
                "deleted": False,
                "order": float(i),
                "groups": [
                    {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
                    {"id": "main", "refs": [], "role": "grpRole:Main"},
                ],
            }
            for i in range(2)
        ]
        self.app.data.insert("client_blog_posts", posts_b)

        # Query all posts - should only see Tenant B's posts
        all_posts_b = list(self.posts_service.find({}))
        self.assertEqual(len(all_posts_b), 2)

        # All posts should belong to Tenant B
        for post in all_posts_b:
            self.assertEqual(post["tenant_id"], tenant_b_id)

        # None of Tenant A's posts should be visible
        for post_a_id in post_a_ids:
            self.assertNotIn(str(post_a_id), [str(p["_id"]) for p in all_posts_b])

    def test_blog_posts_service_tenant_isolation(self):
        """Test that BlogPostsService also respects tenant isolation."""
        # Create a post for Tenant A using direct insert
        post_a = {
            "_id": "urn:newsml:localhost:2026-02-04T11:00:00.000000:blog-posts-test-a",
            "tenant_id": self.tenant_id,
            "blog": self.blogs_ids[0],
            "post_status": "open",
            "particular_type": "post",
            "type": "composite",
            "deleted": False,
            "order": 1.0,
            "groups": [
                {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
                {"id": "main", "refs": [], "role": "grpRole:Main"},
            ],
        }
        post_a_ids = self.app.data.insert("archive", [post_a])

        # Verify we can retrieve it via posts service (BlogPostsService is complex)
        post_a_check = self.posts_service.find_one(req=None, _id=post_a_ids[0])
        self.assertIsNotNone(post_a_check)
        self.assertEqual(post_a_check["tenant_id"], self.tenant_id)

        # Create Tenant B
        tenants_service = get_resource_service("tenants")
        tenant_b_id = tenants_service.post([{"name": "Tenant B"}])[0]

        user_b = {
            "_id": ObjectId(),
            "username": "user_b",
            "tenant_id": tenant_b_id,
            "privileges": {"publish_post": 1, "submit_post": 1},
        }

        # Switch to Tenant B
        self.set_user_context(user_b)

        # Tenant B should not see Tenant A's post
        post_from_tenant_a = self.posts_service.find_one(req=None, _id=post_a_ids[0])
        self.assertIsNone(
            post_from_tenant_a,
            "Tenant B should not see Tenant A's posts",
        )

    def _insert_ref_items(self):
        other_tenant_id = ObjectId()
        own_id, other_id = self.app.data.insert(
            "archive",
            [
                {
                    "_id": "urn:test:ref-own-item",
                    "particular_type": "item",
                    "text": "own",
                    "tenant_id": self.tenant_id,
                },
                {
                    "_id": "urn:test:ref-other-item",
                    "particular_type": "item",
                    "text": "other",
                    "tenant_id": other_tenant_id,
                },
            ],
        )
        refs = [
            {"residRef": own_id},
            {"residRef": other_id, "location": "archive"},
            {"residRef": str(self.tenant_id), "location": "tenants"},
            {"residRef": str(self.user["_id"]), "location": "users"},
            {"residRef": {"$ne": None}},
        ]
        return own_id, other_id, other_tenant_id, refs

    def test_find_ref_items_is_scoped_to_the_given_tenant(self):
        own_id, other_id, other_tenant_id, refs = self._insert_ref_items()

        self.assertEqual(set(find_ref_items(refs, self.tenant_id)), {own_id})

        # Celery tasks and system mode run without tenant filtering in the services
        with system_context():
            self.assertEqual(set(find_ref_items(refs, self.tenant_id)), {own_id})
            self.assertEqual(set(find_ref_items(refs, other_tenant_id)), {other_id})

    def test_enrich_blog_posts_keeps_posts_with_unresolved_refs(self):
        own_id, _, _, _ = self._insert_ref_items()
        missing_ref = {"residRef": "urn:test:missing-item"}
        main_refs_by_post = {
            "urn:test:post-partly-resolved": [{"residRef": own_id}, missing_ref],
            "urn:test:post-only-unresolved": [missing_ref],
            "urn:test:post-empty-main": [],
        }
        self.app.data.insert(
            "archive",
            [
                {
                    "_id": post_id,
                    "tenant_id": self.tenant_id,
                    "blog": self.blogs_ids[0],
                    "post_status": "open",
                    "particular_type": "post",
                    "type": "composite",
                    "groups": [
                        {"id": "root", "refs": [{"idRef": "main"}]},
                        {"id": "main", "refs": refs},
                    ],
                }
                for post_id, refs in main_refs_by_post.items()
            ],
        )

        for service_name in ("blog_posts", "client_blog_posts"):
            service = get_resource_service(service_name)
            docs = [
                self.app.data.find_one("archive", req=None, _id=post_id)
                for post_id in main_refs_by_post
            ]

            with patch.dict(self.app.config, {"SUPERDESK_TESTING": False}):
                service._enrich_blog_posts(docs)

            returned_refs = {doc["_id"]: doc["groups"][1]["refs"] for doc in docs}
            self.assertEqual(len(docs), 3, service_name)
            self.assertEqual(
                [
                    ref["item"]["_id"]
                    for ref in returned_refs["urn:test:post-partly-resolved"]
                ],
                [own_id],
                service_name,
            )
            self.assertEqual(returned_refs["urn:test:post-only-unresolved"], [])
            self.assertEqual(returned_refs["urn:test:post-empty-main"], [])

            for post_id, refs in main_refs_by_post.items():
                stored = self.app.data.find_one("archive", req=None, _id=post_id)
                self.assertIsNotNone(stored, (service_name, post_id))
                self.assertEqual(stored["groups"][1]["refs"], refs)

    def test_blog_posts_drops_unresolved_refs_for_server_rendering(self):
        own_id, _, _, _ = self._insert_ref_items()
        missing_ref = {"residRef": "urn:test:missing-item"}
        main_refs_by_post = {
            "urn:test:post-partly-resolved": [{"residRef": own_id}, missing_ref],
            "urn:test:post-only-unresolved": [missing_ref],
        }
        self.app.data.insert(
            "archive",
            [
                {
                    "_id": post_id,
                    "tenant_id": self.tenant_id,
                    "blog": self.blogs_ids[0],
                    "post_status": "open",
                    "particular_type": "post",
                    "type": "composite",
                    "deleted": False,
                    "sticky": False,
                    "groups": [
                        {"id": "root", "refs": [{"idRef": "main"}]},
                        {"id": "main", "refs": refs},
                    ],
                }
                for post_id, refs in main_refs_by_post.items()
            ],
        )

        blog = self.app.data.find_one("client_blogs", req=None, _id=self.blogs_ids[0])
        returned = {
            post["_id"]: post
            for post in Blog(blog).posts(all_posts=True)
            if post["_id"] in main_refs_by_post
        }

        self.assertEqual(set(returned), set(main_refs_by_post))
        self.assertEqual(
            [
                ref["item"]["_id"]
                for ref in returned["urn:test:post-partly-resolved"]["groups"][1][
                    "refs"
                ]
            ],
            [own_id],
        )
        self.assertEqual(
            returned["urn:test:post-only-unresolved"]["groups"][1]["refs"], []
        )
        self.assertEqual(
            returned["urn:test:post-only-unresolved"]["groups"][0]["refs"],
            [{"idRef": "main"}],
        )
        for post in returned.values():
            self.assertTrue(ampsupport(post))

    def test_validate_post_refs_rejects_foreign_and_unknown_resources(self):
        own_id, other_id, _, refs = self._insert_ref_items()
        root = {"id": "root", "refs": [{"idRef": "main"}]}

        validate_post_refs(
            {"groups": [root, {"id": "main", "refs": [{"residRef": own_id}]}]},
            self.tenant_id,
        )
        for ref in refs[1:]:
            post = {
                "groups": [root, {"id": "main", "refs": [{"residRef": own_id}, ref]}]
            }
            with self.assertRaises(SuperdeskApiError) as ctx:
                validate_post_refs(post, self.tenant_id)
            self.assertEqual(ctx.exception.status_code, 400, ref)

    def test_package_service_ignores_disallowed_locations(self):
        own_id, _, _, _ = self._insert_ref_items()
        package_service = self.posts_service.packageService
        users_ref = {"residRef": str(self.user["_id"]), "location": "users"}

        with self.assertRaises(SuperdeskApiError):
            package_service.get_associated_item(users_ref)
        self.assertEqual(
            package_service.get_associated_item(users_ref, throw_if_not_found=False),
            (None, users_ref["residRef"], None),
        )

        item, item_id, endpoint = package_service.get_associated_item(
            {"residRef": own_id}
        )
        self.assertEqual((item["_id"], item_id, endpoint), (own_id, own_id, "items"))


class MergeFlagUsersTestCase(unittest.TestCase):
    def test_appends_new_user_last(self):
        first, second, third = ObjectId(), ObjectId(), ObjectId()
        self.assertEqual(
            merge_flag_users([first, second], third), [first, second, third]
        )

    def test_keeps_order_when_user_already_flagged(self):
        first, second = ObjectId(), ObjectId()
        self.assertEqual(merge_flag_users([first, second], first), [first, second])
