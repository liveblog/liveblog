import contextlib
import datetime
import json
from unittest.mock import patch

import flask
from bson import ObjectId
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError
from superdesk.utc import utcnow

import liveblog.items as items_app
import liveblog.polls as polls_app
import liveblog.posts as posts_app
from liveblog.blogs import embeds
from liveblog.common import run_once
from liveblog.client_modules.client_modules import blog_posts_blueprint
from liveblog.blogs.blogs import BlogService
from liveblog.syndication.blogs import blogs_blueprint as syndication_blogs_blueprint
from liveblog.syndication.syndication import syndication_blueprint
from liveblog.partners.airtime import purge, service, tasks

from .provisioning_test import BODY, PREFIX, TOKEN, ProvisioningTestCase, _body, _db

import settings

AUTH = {"Authorization": "Bearer " + TOKEN}


class LifecycleTestCase(ProvisioningTestCase):
    @run_once
    def setup_lifecycle_apps(self):
        for lb_app in (posts_app, items_app, polls_app):
            lb_app.init_app(self.app)
        for blueprint in (
            blog_posts_blueprint,
            syndication_blueprint,
            syndication_blogs_blueprint,
        ):
            if blueprint.name not in self.app.blueprints:
                self.app.register_blueprint(blueprint)

    def setUp(self):
        super().setUp()
        self.setup_lifecycle_apps()
        self.app.init_indexes()
        patcher = patch.object(service, "publish_blog_embeds_on_s3")
        self.publish = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(flask.g.pop, "user", None)
        self.addCleanup(flask.g.pop, "tenant_cached", None)
        self.app.blog_cache.get.return_value = None

    def _post(self, action, station_id="station-1"):
        return self.client.post(
            f"{PREFIX}/stations/{station_id}/{action}", headers=AUTH
        )

    def _cancel(self, station_id="station-1"):
        return self.client.delete(f"{PREFIX}/stations/{station_id}", headers=AUTH)

    def _blog(self, blog_id):
        return _db("blogs").find_one({"_id": blog_id})

    def _published(self, blog):
        self.publish.apply_async.assert_called_once_with(
            args=[str(blog["_id"])], kwargs={"save": True}, countdown=2
        )
        self.publish.reset_mock()

    def _expire(self, blog):
        _db("blogs").update_one(
            {"_id": blog["_id"]},
            {
                "$set": {
                    "airtime.delete_after": utcnow() - datetime.timedelta(seconds=1)
                }
            },
        )

    def _as_user(self, user):
        flask.g.user = user
        flask.g.pop("tenant_cached", None)

    def _age_mark(self, tenant_id, field="airtime_delete_marked_at"):
        _db("tenants").update_one(
            {"_id": tenant_id},
            {"$set": {field: utcnow() - datetime.timedelta(hours=2)}},
        )


class SuspendResumeTest(LifecycleTestCase):
    def test_suspend_and_resume_leave_the_blog_status_alone(self):
        _, blog, _, _ = self._provisioned()
        self.publish.reset_mock()

        station = self._json(self._post("suspend"), 200)
        self.assertEqual(station["status"], "suspended")
        self.assertIsNone(station["delete_after"])
        self.assertEqual(self._blog(blog["_id"])["blog_status"], "open")
        self._published(blog)
        self.assertEqual(self._json(self._get(), 200)["status"], "suspended")

        station = self._json(self._post("resume"), 200)
        self.assertEqual(station["status"], "active")
        stored = self._blog(blog["_id"])
        self.assertEqual(stored["blog_status"], "open")
        self.assertEqual(stored["airtime"]["station_id"], "station-1")
        self._published(blog)

    def test_repeats_answer_the_same_and_apply_again(self):
        self._provisioned()
        for action in ("suspend", "resume"):
            with self.subTest(action=action):
                first = self._json(self._post(action), 200)
                self.publish.reset_mock()
                self.assertEqual(self._json(self._post(action), 200), first)
                self.publish.apply_async.assert_called_once()

    def test_cancelled_station_is_refused(self):
        self._provisioned()
        self._json(self._cancel(), 200)
        for action in ("suspend", "resume"):
            with self.subTest(action=action):
                body = self._json(self._post(action), 409)
                self.assertEqual(body["error"]["code"], "station_cancelled")

    def test_unknown_station(self):
        for response in (self._post("suspend"), self._post("resume"), self._cancel()):
            body = self._json(response, 404)
            self.assertEqual(body["error"]["code"], "station_not_found")

    def test_switching_off_keeps_syndication(self):
        self._provisioned()
        with patch(
            "liveblog.blogs.blogs.BlogService.stop_blog_syndication"
        ) as stop_syndication:
            self._json(self._post("suspend"), 200)
            self._json(self._cancel(), 200)
        stop_syndication.assert_not_called()


class CancelRestoreTest(LifecycleTestCase):
    def test_cancel_keeps_the_blog_for_thirty_days(self):
        _, blog, _, _ = self._provisioned()
        self.publish.reset_mock()
        before = utcnow().replace(microsecond=0)

        station = self._json(self._cancel(), 200)

        self.assertEqual(station["status"], "cancelled")
        delete_after = datetime.datetime.strptime(
            station["delete_after"], "%Y-%m-%dT%H:%M:%SZ"
        ).replace(tzinfo=datetime.timezone.utc)
        self.assertGreaterEqual(delete_after, before + datetime.timedelta(days=30))
        self.assertLess(delete_after, before + datetime.timedelta(days=30, minutes=1))
        stored = self._blog(blog["_id"])
        self.assertEqual(stored["blog_status"], "open")
        self.assertIsNone(stored.get("delete_not_before"))
        self._published(blog)

    def test_cancel_is_idempotent_and_keeps_its_date(self):
        self._provisioned()
        first = self._json(self._cancel(), 200)
        self.assertEqual(self._json(self._cancel(), 200), first)

    def test_cancel_a_suspended_station(self):
        self._provisioned()
        self._json(self._post("suspend"), 200)
        self.assertEqual(self._json(self._cancel(), 200)["status"], "cancelled")

    def test_put_before_delete_after_restores_with_content(self):
        _, blog, _, user = self._provisioned()
        post_id = (
            _db("archive")
            .insert_one(
                {"_id": "post-1", "blog": blog["_id"], "tenant_id": blog["tenant_id"]}
            )
            .inserted_id
        )
        self._json(self._cancel(), 200)
        self.publish.reset_mock()

        station = self._json(self._put(), 200)

        self.assertEqual(station["status"], "active")
        self.assertIsNone(station["delete_after"])
        self.assertEqual(station["blog_id"], str(blog["_id"]))
        self.assertEqual(self._blog(blog["_id"])["blog_status"], "open")
        self.assertIsNotNone(_db("archive").find_one({"_id": post_id}))
        self._published(blog)

    def test_last_cancel_ends_the_account_sessions(self):
        _, blog, _, user = self._provisioned()
        self._json(self._put("station-2"), 201)
        self._session_headers(user["_id"])

        self._json(self._cancel(), 200)
        self.assertEqual(_db("auth").count_documents({"user": user["_id"]}), 1)

        self._json(self._cancel("station-2"), 200)
        self.assertEqual(_db("auth").count_documents({"user": user["_id"]}), 0)

    def test_station_past_delete_after_is_gone(self):
        _, blog, _, _ = self._provisioned()
        self._json(self._cancel(), 200)
        self._expire(blog)

        responses = {
            "get": self._get(),
            "suspend": self._post("suspend"),
            "resume": self._post("resume"),
            "cancel": self._cancel(),
            "login-link": self._post("login-link"),
        }
        for name, response in responses.items():
            with self.subTest(call=name):
                body = self._json(response, 404)
                self.assertEqual(body["error"]["code"], "station_not_found")

    def test_put_past_delete_after_detaches_and_provisions_fresh(self):
        _, blog, tenant, user = self._provisioned()
        self._json(self._cancel(), 200)
        self._expire(blog)

        with patch.object(purge, "_purge_claimed") as purge_now:
            station = self._json(self._put(), 201)
        purge_now.assert_not_called()

        self.assertNotEqual(station["blog_id"], str(blog["_id"]))
        self.assertEqual(station["status"], "active")
        old = self._blog(blog["_id"])
        self.assertNotIn("station_id", old["airtime"])
        self.assertEqual(old["airtime"]["detached_station_id"], "station-1")
        new = self._blog(ObjectId(station["blog_id"]))
        self.assertEqual(new["tenant_id"], tenant["_id"])
        self.assertEqual(self._json(self._get(), 200)["blog_id"], station["blog_id"])

        # The beat purge still finds the detached blog; the new station keeps
        # the account.
        self.assertEqual(purge.purge_due_stations(), 1)
        self.assertIsNone(self._blog(blog["_id"]))
        self.assertIsNotNone(_db("tenants").find_one({"_id": tenant["_id"]}))
        self.assertIsNotNone(_db("users").find_one({"_id": user["_id"]}))
        self.assertEqual(self._json(self._get(), 200)["status"], "active")

    def test_detached_last_station_is_purged_with_the_account(self):
        _, blog, tenant, user = self._provisioned()
        self._json(self._cancel(), 200)
        self._expire(blog)
        service._detach_gone_station(self._blog(blog["_id"]))

        self.assertEqual(purge.purge_due_stations(), 1)
        self.assertIsNone(self._blog(blog["_id"]))
        marked = _db("tenants").find_one({"_id": tenant["_id"]})
        self.assertIn("airtime_delete_marked_at", marked)
        self.assertIsNotNone(_db("users").find_one({"_id": user["_id"]}))

        self._age_mark(tenant["_id"])
        self.assertEqual(purge.purge_due_stations(), 0)
        self.assertIsNone(_db("tenants").find_one({"_id": tenant["_id"]}))
        self.assertIsNone(_db("users").find_one({"_id": user["_id"]}))

    def test_restore_refuses_a_detached_blog(self):
        _, blog, _, _ = self._provisioned()
        self._json(self._cancel(), 200)
        stale = self._blog(blog["_id"])
        self._expire(blog)
        service._detach_gone_station(self._blog(blog["_id"]))
        # A restore that read the clock before `delete_after` passed.
        _db("blogs").update_one(
            {"_id": blog["_id"]},
            {"$set": {"airtime.delete_after": utcnow() + datetime.timedelta(days=1)}},
        )
        with self.assertRaises(RuntimeError):
            service.restore_cancelled_station(stale)
        self.assertEqual(self._blog(blog["_id"])["airtime"]["status"], "cancelled")

    def test_a_running_purge_blocks_the_restore(self):
        _, blog, _, _ = self._provisioned()
        self._json(self._cancel(), 200)
        _db("blogs").update_one(
            {"_id": blog["_id"]}, {"$set": {"airtime.purge_started_at": utcnow()}}
        )
        with self.assertLogs("liveblog.partners.airtime.endpoints", "ERROR"):
            body = self._json(self._put(), 500)
        self.assertEqual(body["error"]["code"], "server_error")
        self.assertEqual(self._blog(blog["_id"])["airtime"]["status"], "cancelled")

    def test_restore_refuses_a_claimed_blog(self):
        _, blog, _, _ = self._provisioned()
        self._json(self._cancel(), 200)
        claimed = purge._claim(blog["_id"])
        self.assertIsNone(claimed)  # not due yet
        _db("blogs").update_one(
            {"_id": blog["_id"]}, {"$set": {"airtime.purge_started_at": utcnow()}}
        )
        with self.assertRaises(RuntimeError):
            service.restore_cancelled_station(self._blog(blog["_id"]))


class EditorGuardTest(LifecycleTestCase):
    def setUp(self):
        super().setUp()
        _, self.blog, self.tenant, self.user = self._provisioned()
        self.headers = self._session_headers(self.user["_id"])
        self.blog_url = f"/api/blogs/{self.blog['_id']}"

    def _patch_blog(self, updates):
        etag = self._blog(self.blog["_id"])["_etag"]
        return self.client.patch(
            self.blog_url,
            data=json.dumps(updates),
            headers=dict(self.headers, **{"If-Match": etag}),
        )

    def _service_writes(self):
        blog_id = self.blog["_id"]
        return {
            "post": lambda: get_resource_service("posts").post(
                [{"blog": blog_id, "groups": [], "post_status": "open"}]
            ),
            "item": lambda: get_resource_service("items").post(
                [{"blog": blog_id, "text": "x", "item_type": "text"}]
            ),
            "poll": lambda: get_resource_service("polls").post(
                [{"blog": blog_id, "poll_body": {"question": "q", "answers": []}}]
            ),
            "output": lambda: get_resource_service("outputs").post(
                [{"blog": blog_id, "name": "out"}]
            ),
            "blog settings": lambda: get_resource_service("blogs").patch(
                blog_id, {"title": "Changed"}
            ),
            "reopen": lambda: get_resource_service("blogs").patch(
                blog_id, {"blog_status": "open"}
            ),
        }

    def test_editor_writes_are_refused_while_suspended(self):
        self._json(self._post("suspend"), 200)
        with self.app.test_request_context():
            self._as_user(self.user)
            for name, write in self._service_writes().items():
                with self.subTest(write=name):
                    with self.assertRaises(SuperdeskApiError) as error:
                        write()
                    self.assertEqual(error.exception.status_code, 403)
        # Refused before the post takes an order number from the blog.
        self.assertEqual(
            self._blog(self.blog["_id"]).get("posts_order_sequence"),
            self.blog.get("posts_order_sequence"),
        )

        # Refused when Eve reads the blog for the PATCH.
        response = self._patch_blog({"title": "Through REST"})
        self.assertEqual(response.status_code, 403, response.data)
        self.assertIn(b"switched off by its provider", response.data)
        self.assertEqual(self._blog(self.blog["_id"])["title"], "Radio Example FM")

    def test_existing_documents_cannot_change_while_suspended(self):
        item_id = (
            _db("archive")
            .insert_one(
                {
                    "_id": "item-1",
                    "blog": self.blog["_id"],
                    "tenant_id": self.tenant["_id"],
                }
            )
            .inserted_id
        )
        self._json(self._post("suspend"), 200)
        with self.app.test_request_context():
            self._as_user(self.user)
            item = _db("archive").find_one({"_id": item_id})
            items = get_resource_service("items")
            posts = get_resource_service("posts")
            for name, write in {
                "post update": lambda: posts.on_update({"order": 5.0}, item),
                "update": lambda: items.on_update({"text": "y"}, item),
                "delete": lambda: items.on_delete(item),
                "replace": lambda: items.replace(item_id, dict(item), item),
            }.items():
                with self.subTest(write=name), self.assertRaises(SuperdeskApiError):
                    write()

    def test_editor_writes_work_again_after_resume(self):
        self._json(self._post("suspend"), 200)
        self._json(self._post("resume"), 200)
        response = self._patch_blog({"title": "Back"})
        self.assertEqual(response.status_code, 200, response.data)

    def test_station_blog_cannot_be_deleted_by_the_editor(self):
        # Eve answers an error raised in `on_update` as a 400 carrying it.
        response = self._patch_blog({"blog_status": "deleted"})
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn(b"cannot be deleted", response.data)
        with self.app.test_request_context():
            self._as_user(self.user)
            with self.assertRaises(SuperdeskApiError):
                get_resource_service("blogs").delete_action({"_id": self.blog["_id"]})
            with self.assertRaises(SuperdeskApiError):
                document = dict(self._blog(self.blog["_id"]), blog_status="deleted")
                get_resource_service("blogs").replace(
                    self.blog["_id"], document, self._blog(self.blog["_id"])
                )
        stored = self._blog(self.blog["_id"])
        self.assertEqual(stored["blog_status"], "open")
        self.assertIsNone(stored.get("delete_not_before"))

    def test_other_blogs_are_not_affected(self):
        self._json(self._post("suspend"), 200)
        plain_id = (
            _db("blogs")
            .insert_one(
                {
                    "title": "Plain",
                    "blog_status": "open",
                    "tenant_id": self.tenant["_id"],
                }
            )
            .inserted_id
        )
        with self.app.test_request_context():
            self._as_user(self.user)
            get_resource_service("outputs").post([{"blog": plain_id, "name": "out"}])

    def test_reader_comments_are_refused_whatever_the_request_left_behind(self):
        _db("blogs").update_one(
            {"_id": self.blog["_id"]}, {"$set": {"users_can_comment": "enabled"}}
        )

        def comment():
            return self.client.post(
                "/api/client_items",
                data=json.dumps(
                    {
                        "client_blog": str(self.blog["_id"]),
                        "text": "Hi",
                        "commenter": "R",
                    }
                ),
                headers={"Content-Type": "application/json"},
            )

        self._json(comment(), 201)
        self._json(self._post("suspend"), 200)
        # As left on a shared app context by an editor of a regular tenant.
        other_tenant = {"_id": ObjectId(), "subscription_level": "solo"}
        flask.g.user = {"_id": ObjectId(), "tenant_id": other_tenant["_id"]}
        flask.g.tenant_cached = other_tenant

        response = comment()

        self.assertEqual(response.status_code, 403, response.data)
        self.assertIn(b"switched off by its provider", response.data)
        self.assertEqual(_db("archive").count_documents({"item_type": "comment"}), 1)


class PublicReadsWhileOffTest(LifecycleTestCase):
    def setUp(self):
        super().setUp()
        _, self.blog, _, _ = self._provisioned()
        self.blog_id = str(self.blog["_id"])
        _db("archive").insert_one(
            {
                "_id": "post-1",
                "blog": self.blog["_id"],
                "tenant_id": self.blog["tenant_id"],
                "particular_type": "post",
                "post_status": "open",
                "type": "composite",
                "groups": [],
            }
        )

    def _reads(self):
        return {
            "client_blogs": self.client.get(f"/api/client_blogs/{self.blog_id}"),
            "client_posts": self.client.get("/api/client_posts/post-1"),
            "blog posts": self.client.get(f"/api/client_blogs/{self.blog_id}/posts"),
            "v2 posts": self.client.get(f"/api/v2/client_blogs/{self.blog_id}/posts"),
            "embed iframe": self.client.get(f"/embed/iframe/{self.blog_id}"),
            "embed overview": self.client.get(f"/embed/{self.blog_id}/overview"),
        }

    def test_switched_off_station_is_not_found(self):
        for action in ("suspend", "cancel"):
            if action == "cancel":
                self._json(self._cancel(), 200)
            else:
                self._json(self._post(action), 200)
            for name, response in self._reads().items():
                with self.subTest(action=action, read=name):
                    self.assertEqual(response.status_code, 404, response.data)

    def test_active_station_is_readable(self):
        response = self.client.get(f"/api/client_blogs/{self.blog_id}")
        self.assertEqual(response.status_code, 200, response.data)

    def _rendered_templates(self):
        """Names of the templates rendered, and the embed page's scope."""
        rendered = []

        def render(name, **scope):
            rendered.append((name, scope))
            return name

        with self.app.test_request_context(), patch.dict(
            self.app.config, {"EMBED_PROTOCOL": "https://"}
        ), patch.object(
            embeds,
            "collect_theme_assets",
            return_value=({"scripts": ["theme.js"], "styles": []}, "<p>live</p>"),
        ), patch.object(
            embeds, "render_template", side_effect=render
        ):
            embeds.embed(self.blog_id)
        return [name for name, _ in rendered], rendered[-1][1]

    def test_embed_renders_the_unavailable_page(self):
        _db("blogs").update_one(
            {"_id": self.blog["_id"]}, {"$set": {"blog_preferences.theme": "default"}}
        )
        names, scope = self._rendered_templates()
        self.assertEqual(names, ["embed.html"])
        self.assertEqual(scope["assets"]["scripts"], ["theme.js"])

        self._json(self._post("suspend"), 200)
        # Open again behind the API's back: the station status alone decides.
        _db("blogs").update_one(
            {"_id": self.blog["_id"]}, {"$set": {"blog_status": "open"}}
        )
        names, scope = self._rendered_templates()
        self.assertEqual(names, ["blog-unavailable.html", "embed.html"])
        self.assertEqual(scope["template"], "blog-unavailable.html")
        self.assertEqual(scope["assets"]["scripts"], [])


class PurgeTest(LifecycleTestCase):
    def setUp(self):
        super().setUp()
        media_delete = patch.object(self.app.media, "delete")
        self.media_delete = media_delete.start()
        self.addCleanup(media_delete.stop)
        embed_delete = patch.object(purge, "delete_blog_embeds_on_s3")
        self.embed_delete = embed_delete.start()
        self.addCleanup(embed_delete.stop)

    def _raw(self, name):
        return self.app.data.mongo.pymongo().db[name]

    def _picture(self, picture_id, media):
        renditions = {
            "original": {"media": media, "href": "x"},
            "viewImage": {"media": media + "-view", "href": "x"},
        }
        _db("archive").insert_one(
            {"_id": picture_id, "type": "picture", "renditions": renditions}
        )
        for name in renditions:
            _db("media_references").insert_one(
                {"item_id": picture_id, "media_id": renditions[name]["media"]}
            )
        return renditions

    def _fill(self, blog, tenant, user, tag):
        blog_id, tenant_id = blog["_id"], tenant["_id"]
        renditions = self._picture(f"pic-{tag}", f"media-{tag}")
        shared = {"_id": "pic-shared", "renditions": {}}
        items = [
            {
                "_id": f"item-{tag}",
                "blog": blog_id,
                "tenant_id": tenant_id,
                "item_type": "image",
                "meta": {"media": {"_id": f"pic-{tag}", "renditions": renditions}},
            },
            {
                "_id": f"shared-item-{tag}",
                "blog": blog_id,
                "tenant_id": tenant_id,
                "item_type": "image",
                "meta": {"media": shared},
            },
            {"_id": f"post-{tag}", "blog": blog_id, "tenant_id": tenant_id},
            # Syndicated in: carries the producer's user and avatar files.
            {
                "_id": f"syndicated-{tag}",
                "blog": blog_id,
                "tenant_id": tenant_id,
                "syndicated_creator": {
                    "avatar": "foreign-avatar-pic",
                    "avatar_renditions": {"thumbnail": {"media": "foreign-avatar"}},
                },
            },
            # Reader comments keep the blog id as a string.
            {"_id": f"comment-{tag}", "blog": str(blog_id), "tenant_id": tenant_id},
        ]
        _db("archive").insert_many(items)
        _db("archive_versions").insert_one({"_id_document": f"post-{tag}"})
        _db("archive_history").insert_one({"item_id": f"post-{tag}"})
        for collection, field in purge.BLOG_DEPENDENTS:
            self._raw(collection).insert_one({field: blog_id, "tenant_id": tenant_id})
        # Its producer is gone: unsyndicating fails and must not stop the purge.
        self._raw("syndication_in").update_one(
            {"blog_id": blog_id},
            {"$set": {"producer_id": ObjectId(), "producer_blog_id": "remote"}},
        )
        _db("auth").insert_one({"user": user["_id"], "token": f"t-{tag}"})
        self._raw("audit").insert_many(
            [
                {"audit_id": f"post-{tag}", "extra": {"text": "post body"}},
                {"audit_id": "x", "extra": {"blog": blog_id, "text": "post body"}},
                {"audit_id": "y", "user": user["_id"], "extra": {}},
                {"audit_id": "z", "extra": {"tenant_id": tenant_id}},
                # Core keeps the document's own `_id`, an ObjectId for blogs.
                {"audit_id": blog_id, "resource": "blogs"},
                {"audit_id": user["_id"], "resource": "users"},
            ]
        )

    def _cancel_past_due(self, station_id, blog):
        self._json(self._cancel(station_id), 200)
        self._expire(blog)

    def _leftovers(self, value):
        """Paths, in any collection and at any depth, holding `value`."""
        wanted = {value, str(value)}
        found = {}

        def walk(entry, path, name):
            if isinstance(entry, dict):
                for key, sub in entry.items():
                    walk(sub, f"{path}.{key}" if path else key, name)
            elif isinstance(entry, list):
                for sub in entry:
                    walk(sub, path, name)
            elif entry in wanted:
                key = f"{name}.{path}"
                found[key] = found.get(key, 0) + 1

        db = self.app.data.mongo.pymongo().db
        for name in db.list_collection_names():
            for doc in db[name].find():
                walk(doc, "", name)
        return found

    def test_last_station_removes_blog_content_media_and_account(self):
        _, blog, tenant, user = self._provisioned()
        self._picture("pic-shared", "media-shared")
        other_station, other_blog, _, _ = self._provisioned(
            "other", _body(account_id="9", user={"email": "lb-9@airtime.example"})
        )
        _db("archive").insert_one(
            {
                "_id": "other-item",
                "blog": other_blog["_id"],
                "meta": {"media": {"_id": "pic-shared"}},
            }
        )
        self._fill(blog, tenant, user, "a")
        self._cancel_past_due("station-1", blog)
        for name in ("theme_settings", "collections", "advertisements", "freetypes"):
            self._raw(name).insert_one({"tenant_id": tenant["_id"]})
        _db("themes").insert_one({"name": "custom", "tenant_id": tenant["_id"]})

        self.assertEqual(tasks.purge_cancelled_stations(), None)
        self.assertIsNotNone(_db("tenants").find_one({"_id": tenant["_id"]}))
        self._age_mark(tenant["_id"])
        tasks.purge_cancelled_stations()

        self.embed_delete.assert_called_once()
        self.assertEqual(self.embed_delete.call_args[0][0]["_id"], blog["_id"])
        deleted = sorted(call[0][0] for call in self.media_delete.call_args_list)
        self.assertEqual(deleted, ["media-a", "media-a-view"])
        self.assertIsNotNone(_db("archive").find_one({"_id": "pic-shared"}))
        self.assertIsNone(_db("archive").find_one({"_id": "pic-a"}))

        self.assertEqual(self._leftovers(blog["_id"]), {})
        self.assertEqual(self._leftovers(tenant["_id"]), {})
        self.assertEqual(self._leftovers(user["_id"]), {})
        for item_id in ("item-a", "post-a", "pic-a"):
            self.assertEqual(self._leftovers(item_id), {}, item_id)

        # The other account is untouched.
        self.assertEqual(self._json(self._get("other"), 200), other_station)
        self.assertIsNotNone(_db("archive").find_one({"_id": "other-item"}))
        body = self._json(self._get(), 404)
        self.assertEqual(body["error"]["code"], "station_not_found")

    def test_account_with_other_stations_keeps_tenant_and_user(self):
        _, blog, tenant, user = self._provisioned()
        _, second, _, _ = self._provisioned("station-2", BODY)
        self._fill(blog, tenant, user, "a")
        self._cancel_past_due("station-1", blog)

        self.assertEqual(purge.purge_due_stations(), 1)

        self.assertIsNone(self._blog(blog["_id"]))
        self.assertEqual(self._leftovers(blog["_id"]), {})
        self.assertIsNotNone(_db("tenants").find_one({"_id": tenant["_id"]}))
        self.assertIsNotNone(_db("users").find_one({"_id": user["_id"]}))
        self.assertIsNotNone(self._blog(second["_id"]))

    def test_restored_and_not_yet_due_stations_are_kept(self):
        _, restored, _, _ = self._provisioned()
        _, pending, _, _ = self._provisioned("station-2", BODY)
        self._json(self._cancel(), 200)
        self._json(self._put(), 200)
        self._json(self._cancel("station-2"), 200)

        self.assertEqual(purge.purge_due_stations(), 0)
        self.assertEqual(self._blog(restored["_id"])["airtime"]["status"], "active")
        self.assertEqual(self._blog(pending["_id"])["airtime"]["status"], "cancelled")

    def test_purge_does_not_take_a_blog_restored_after_listing(self):
        _, blog, _, _ = self._provisioned()
        self._cancel_past_due("station-1", blog)
        _db("blogs").update_one(
            {"_id": blog["_id"]}, {"$set": {"airtime.status": "active"}}
        )
        self.assertIsNone(purge._claim(blog["_id"]))
        self.assertFalse(purge._purge_claimed(purge._claim(blog["_id"])))
        self.assertIsNotNone(self._blog(blog["_id"]))

    def test_a_stale_claim_is_taken_over(self):
        _, blog, _, _ = self._provisioned()
        self._cancel_past_due("station-1", blog)
        _db("blogs").update_one(
            {"_id": blog["_id"]},
            {
                "$set": {
                    "airtime.purge_started_at": utcnow() - datetime.timedelta(hours=2)
                }
            },
        )
        self.assertEqual(purge.purge_due_stations(), 1)
        self.assertIsNone(self._blog(blog["_id"]))

    def test_beat_runs_the_registered_task(self):
        entry = settings.CELERY_BEAT_SCHEDULE["airtime:purge_cancelled_stations"]
        self.assertEqual(entry["task"], tasks.purge_cancelled_stations.name)


class _FailOnce:
    """Raise on the first call, behave like `real` afterwards."""

    def __init__(self, real=None):
        self.real = real
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("side effect failed")
        if self.real is not None:
            return self.real(*args, **kwargs)


class ConvergenceTest(LifecycleTestCase):
    def _status(self):
        return _db("blogs").find_one({"airtime.station_id": "station-1"})["airtime"][
            "status"
        ]

    def _transitions(self):
        return [
            ("suspend", lambda: self._post("suspend"), "suspended"),
            ("resume", lambda: self._post("resume"), "active"),
            ("cancel", self._cancel, "cancelled"),
            ("restore", self._put, "active"),
        ]

    def _run_failing(self, failure):
        self._provisioned()
        for name, call, status in self._transitions():
            with self.subTest(transition=name):
                with failure() as failed, self.assertLogs(
                    "liveblog.partners.airtime.endpoints", "ERROR"
                ):
                    self._json(call(), 500)
                self.assertEqual(failed.calls, 1)
                self.assertEqual(self._status(), status)

                self.publish.reset_mock()
                self.assertEqual(self._json(call(), 200)["status"], status)
                self.publish.apply_async.assert_called()
                indexed = self.app.data.elastic.find_one(
                    "blogs", req=None, _id=self._station_blog_id()
                )
                self.assertEqual(indexed["airtime"]["status"], status)

    def _station_blog_id(self):
        return _db("blogs").find_one({"airtime.station_id": "station-1"})["_id"]

    def test_failed_publish_is_finished_by_the_retry(self):
        @contextlib.contextmanager
        def failure():
            failing = _FailOnce()
            self.publish.apply_async.side_effect = failing
            try:
                yield failing
            finally:
                self.publish.apply_async.side_effect = None

        self._run_failing(failure)

    def test_failed_reindex_is_finished_by_the_retry(self):
        @contextlib.contextmanager
        def failure():
            failing = _FailOnce(BlogService.system_update)
            with patch.object(
                BlogService, "system_update", autospec=True, side_effect=failing
            ):
                yield failing

        self._run_failing(failure)

    def test_elastic_sees_the_raw_written_status(self):
        _, blog, _, _ = self._provisioned()
        self._json(self._post("suspend"), 200)
        indexed = self.app.data.elastic.find_one("blogs", req=None, _id=blog["_id"])
        self.assertEqual(indexed["airtime"]["status"], "suspended")

    def _during_the_suspend_publish(self, call):
        nested = []

        def call_first(*args, **kwargs):
            if not nested:
                nested.append(None)
                nested[0] = call("station-1")

        self.publish.apply_async.side_effect = call_first
        station = self._json(self._post("suspend"), 200)
        self.publish.apply_async.side_effect = None
        return nested[0], station

    def test_cancel_during_suspend_ends_cancelled(self):
        self._provisioned()
        cancelled, station = self._during_the_suspend_publish(service.cancel_station)

        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(station["status"], "cancelled")
        self.assertEqual(station["delete_after"], cancelled["delete_after"])
        self.assertIsNotNone(station["delete_after"])
        # A late suspend changes nothing.
        self.assertEqual(
            self._json(self._post("suspend"), 409)["error"]["code"], "station_cancelled"
        )
        self.assertEqual(
            self._json(self._get(), 200)["delete_after"], station["delete_after"]
        )

    def test_resume_during_suspend_ends_active(self):
        self._provisioned()
        resumed, station = self._during_the_suspend_publish(service.resume_station)

        self.assertEqual(resumed["status"], "active")
        self.assertEqual(station["status"], "active")
        self.assertEqual(self._status(), "active")

    def test_concurrent_change_answers_a_retry(self):
        self._provisioned()
        real_find = service.find_station_blog

        def find_then_cancel(station_id):
            blog = real_find(station_id)
            # Another call cancels between this read and the write.
            _db("blogs").update_one(
                {"_id": blog["_id"]}, {"$set": {"airtime.status": "cancelled"}}
            )
            return blog

        with patch.object(
            service, "find_station_blog", side_effect=find_then_cancel
        ), self.assertLogs("liveblog.partners.airtime.endpoints", "ERROR"):
            self._json(self._post("suspend"), 500)
        self.assertEqual(self._status(), "cancelled")

    def _archive_as_user(self, blog, user):
        with self.app.test_request_context():
            self._as_user(user)
            get_resource_service("blogs").patch(blog["_id"], {"blog_status": "closed"})

    def test_archived_blog_stays_archived_on_resume(self):
        _, blog, _, user = self._provisioned()
        self._archive_as_user(blog, user)
        self._json(self._post("suspend"), 200)
        self._json(self._post("resume"), 200)
        self.assertEqual(self._blog(blog["_id"])["blog_status"], "closed")

    def test_archived_blog_stays_archived_on_restore(self):
        _, blog, _, user = self._provisioned()
        self._archive_as_user(blog, user)
        self._json(self._post("suspend"), 200)
        self._json(self._cancel(), 200)
        self._json(self._put(), 200)
        self.assertEqual(self._blog(blog["_id"])["blog_status"], "closed")


class SyndicationAndEditorOpenTest(LifecycleTestCase):
    def setUp(self):
        super().setUp()
        _, self.blog, self.tenant, self.user = self._provisioned()
        self.blog_id = str(self.blog["_id"])

    def _user_archives_with_a_dead_producer(self):
        _db("syndication_in").insert_one(
            {
                "blog_id": self.blog["_id"],
                "producer_id": ObjectId(),
                "producer_blog_id": "remote",
                "blog_token": "in-token",
                "tenant_id": self.tenant["_id"],
            }
        )

    def test_dead_producer_does_not_break_archive_suspend_cancel_or_purge(self):
        self._user_archives_with_a_dead_producer()
        with self.app.test_request_context():
            self._as_user(self.user)
            get_resource_service("blogs").patch(
                self.blog["_id"], {"blog_status": "closed"}
            )
        flask.g.pop("user", None)
        self._json(self._post("suspend"), 200)
        self._json(self._cancel(), 200)
        self._expire(self.blog)
        with patch.object(purge, "delete_blog_embeds_on_s3"):
            self.assertEqual(purge.purge_due_stations(), 1)
        self.assertEqual(_db("syndication_in").count_documents({}), 0)

    def test_switched_off_blog_refuses_syndicated_posts(self):
        self._user_archives_with_a_dead_producer()
        self._json(self._post("suspend"), 200)
        self.assertEqual(self._blog(self.blog["_id"])["blog_status"], "open")
        for method in ("post", "put", "delete"):
            with self.subTest(method=method):
                response = getattr(self.client, method)(
                    "/api/syndication/webhook",
                    data=json.dumps({"items": [], "post": {"_id": "p-1"}}),
                    headers={
                        "Authorization": "in-token",
                        "Content-Type": "application/json",
                    },
                )
                self.assertEqual(response.status_code, 409, response.data)
        # Kept: switching off deletes nothing.
        self.assertEqual(_db("syndication_in").count_documents({}), 1)

    def test_editor_cannot_open_a_switched_off_blog(self):
        headers = self._session_headers(self.user["_id"])
        url = f"/api/blogs/{self.blog_id}"
        self.assertEqual(self.client.get(url, headers=headers).status_code, 200)

        self._json(self._post("suspend"), 200)
        response = self.client.get(url, headers=headers)
        self.assertEqual(response.status_code, 403, response.data)

        with self.app.test_request_context():
            self._as_user(self.user)
            blogs = get_resource_service("blogs")
            # Internal reads still see it.
            self.assertIsNotNone(blogs.find_one(req=None, _id=self.blog["_id"]))

    def test_consumer_reads_and_subscribe_are_refused(self):
        _db("blogs").update_one(
            {"_id": self.blog["_id"]}, {"$set": {"syndication_enabled": True}}
        )
        _db("consumers").insert_one({"name": "Consumer", "api_key": "consumer-key"})
        headers = {"Authorization": "consumer-key", "Content-Type": "application/json"}
        _db("archive").insert_one(
            {"_id": "item-9", "blog": self.blog["_id"], "tenant_id": self.tenant["_id"]}
        )
        _db("polls").insert_one(
            {"blog": self.blog["_id"], "tenant_id": self.tenant["_id"], "poll_body": {}}
        )
        poll_id = str(_db("polls").find_one({})["_id"])

        def reads():
            return {
                "client_items": self.client.get("/api/client_items/item-9"),
                "client_polls": self.client.get(f"/api/client_polls/{poll_id}"),
                "syndication posts": self.client.get(
                    f"/api/syndication/blogs/{self.blog_id}/posts", headers=headers
                ),
            }

        for name, response in reads().items():
            with self.subTest(state="active", read=name):
                self.assertEqual(response.status_code, 200, response.data)

        self._json(self._post("suspend"), 200)
        for name, response in reads().items():
            with self.subTest(state="suspended", read=name):
                self.assertEqual(response.status_code, 404, response.data)
        subscribe = self.client.post(
            f"/api/syndication/blogs/{self.blog_id}/syndicate",
            data=json.dumps({"consumer_blog_id": str(ObjectId())}),
            headers=headers,
        )
        self.assertEqual(subscribe.status_code, 409, subscribe.data)
        self.assertEqual(_db("syndication_out").count_documents({}), 0)


class AccountRecoveryTest(LifecycleTestCase):
    def setUp(self):
        super().setUp()
        embed_delete = patch.object(purge, "delete_blog_embeds_on_s3")
        embed_delete.start()
        self.addCleanup(embed_delete.stop)

    def test_station_blog_has_a_description(self):
        _, blog, _, _ = self._provisioned()
        self.assertEqual(blog["description"], "")

    def test_post_cache_is_invalidated_after_the_status_write(self):
        _, blog, _, _ = self._provisioned()
        seen = []
        self.app.blog_cache.invalidate.side_effect = lambda key: seen.append(
            self._blog(blog["_id"])["airtime"]["status"]
        )
        self._json(self._post("suspend"), 200)
        self.assertEqual(seen, ["suspended"])

    def test_account_that_lost_its_user_is_a_server_error(self):
        _, _, tenant, user = self._provisioned()
        _db("users").delete_one({"_id": user["_id"]})
        with self.assertLogs("liveblog.partners.airtime.endpoints", "ERROR"):
            self._json(self._put("station-2"), 500)
            self._json(self._post("login-link"), 500)
        self.assertEqual(_db("users").count_documents({"tenant_id": tenant["_id"]}), 0)


class AccountDeletionTest(LifecycleTestCase):
    def setUp(self):
        super().setUp()
        embed_delete = patch.object(purge, "delete_blog_embeds_on_s3")
        embed_delete.start()
        self.addCleanup(embed_delete.stop)
        _, self.blog, self.tenant, self.user = self._provisioned()
        self._json(self._cancel(), 200)
        self._expire(self.blog)
        self.assertEqual(purge.purge_due_stations(), 1)

    def _tenant(self):
        return _db("tenants").find_one({"_id": self.tenant["_id"]})

    def _put_retry(self, station_id="station-2"):
        with self.assertLogs("liveblog.partners.airtime.endpoints", "ERROR"):
            body = self._json(self._put(station_id), 500)
        self.assertEqual(body["error"]["code"], "server_error")

    def test_last_station_purge_only_marks_the_account(self):
        self.assertIsNone(self._blog(self.blog["_id"]))
        self.assertIn("airtime_delete_marked_at", self._tenant())
        self.assertIsNotNone(_db("users").find_one({"_id": self.user["_id"]}))
        # Not before the grace period has passed.
        self.assertEqual(purge.purge_due_stations(), 0)
        self.assertIsNotNone(self._tenant())

    def test_put_between_mark_and_claim_keeps_the_account(self):
        station = self._json(self._put("station-2"), 201)
        blog = self._blog(ObjectId(station["blog_id"]))
        self.assertEqual(blog["tenant_id"], self.tenant["_id"])
        self.assertNotIn("airtime_delete_marked_at", self._tenant())

        self.assertEqual(purge.purge_due_stations(), 0)
        self.assertIsNotNone(self._tenant())
        self._json(self._post("login-link", "station-2"), 200)
        self.assertEqual(
            self._json(self._post("suspend", "station-2"), 200)["status"], "suspended"
        )

    def test_claim_finding_a_blog_unmarks_the_account(self):
        # A PUT that passed keep_account before the mark was set.
        self._json(self._put("station-2"), 201)
        self._age_mark(self.tenant["_id"])
        with self.assertLogs("liveblog.partners.airtime.purge", "WARNING"):
            purge.purge_due_stations()
        tenant = self._tenant()
        self.assertNotIn("airtime_delete_marked_at", tenant)
        self.assertNotIn("airtime_deleting_at", tenant)
        self.assertIsNotNone(_db("users").find_one({"_id": self.user["_id"]}))
        self._json(self._post("login-link", "station-2"), 200)

    def test_put_after_claim_answers_retry_then_gets_a_fresh_account(self):
        self._age_mark(self.tenant["_id"])
        claimed = purge._claim_account(self.tenant["_id"], utcnow())
        self.assertIsNotNone(claimed)

        self._put_retry()
        self.assertIsNone(service.find_station_blog("station-2"))
        body = self._json(self._post("suspend"), 404)
        self.assertEqual(body["error"]["code"], "station_not_found")

        purge._delete_account(self.tenant["_id"], claimed["airtime_delete_marked_at"])
        self.assertIsNone(self._tenant())
        self.assertEqual(self._leftovers_of(self.user["_id"]), 0)

        station = self._json(self._put("station-2"), 201)
        blog = self._blog(ObjectId(station["blog_id"]))
        self.assertNotEqual(blog["tenant_id"], self.tenant["_id"])
        user = _db("users").find_one({"tenant_id": blog["tenant_id"]})
        self.assertEqual(user["email"], self.user["email"])
        self._json(self._post("login-link", "station-2"), 200)

    def test_put_of_an_existing_station_of_a_claimed_account_creates_no_user(self):
        _, blog, tenant, user = self._provisioned(
            "station-9", _body(account_id="9", user={"email": "lb-9@airtime.example"})
        )
        _db("users").delete_one({"_id": user["_id"]})
        _db("tenants").update_one(
            {"_id": tenant["_id"]},
            {
                "$set": {
                    "airtime_delete_marked_at": utcnow(),
                    "airtime_deleting_at": utcnow(),
                }
            },
        )
        with self.assertLogs("liveblog.partners.airtime.endpoints", "ERROR"):
            self._json(
                self._put(
                    "station-9",
                    _body(account_id="9", user={"email": "lb-9@airtime.example"}),
                ),
                500,
            )
        self.assertEqual(_db("users").count_documents({"tenant_id": tenant["_id"]}), 0)

    def test_users_left_by_elastic_keep_the_claim(self):
        self._age_mark(self.tenant["_id"])
        real_delete = purge._delete

        def skip_users(resource, lookup):
            if resource != "users":
                return real_delete(resource, lookup)

        with patch.object(purge, "_delete", skip_users), self.assertLogs(
            "liveblog.partners.airtime.purge", "ERROR"
        ):
            purge.purge_due_stations()
        self.assertIn("airtime_deleting_at", self._tenant())

    def test_crash_after_claim_is_finished_by_a_later_run(self):
        self._age_mark(self.tenant["_id"])
        real_delete = purge._delete

        def crash_after_users(resource, lookup):
            if resource == "archive":
                raise RuntimeError("worker died")
            return real_delete(resource, lookup)

        with patch.object(purge, "_delete", crash_after_users), self.assertLogs(
            "liveblog.partners.airtime.purge", "ERROR"
        ):
            purge.purge_due_stations()
        self.assertIn("airtime_deleting_at", self._tenant())
        self.assertIsNone(_db("users").find_one({"_id": self.user["_id"]}))
        self._put_retry()
        self.assertEqual(
            _db("users").count_documents({"tenant_id": self.tenant["_id"]}), 0
        )

        # A claim that has not timed out belongs to a running deletion.
        purge.purge_due_stations()
        self.assertIsNotNone(self._tenant())

        self._age_mark(self.tenant["_id"], "airtime_deleting_at")
        purge.purge_due_stations()
        self.assertIsNone(self._tenant())
        self.assertEqual(self._leftovers_of(self.tenant["_id"]), 0)
        self._json(self._put("station-2"), 201)

    def _leftovers_of(self, value):
        db = self.app.data.mongo.pymongo().db
        return sum(
            db[name].count_documents(
                {"$or": [{"tenant_id": value}, {"user": value}, {"_id": value}]}
            )
            for name in db.list_collection_names()
        )
