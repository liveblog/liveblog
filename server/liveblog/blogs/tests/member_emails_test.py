from unittest.mock import patch

import flask
from bson import ObjectId

from liveblog.blogs.blogs import notify_members, send_email_to_added_members
from liveblog.blogs.request_membership import notify_the_owner, send_email_to_owner
from liveblog.tests.base import TestCase


class MemberEmailsTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.tenant_id = ObjectId()
        self.owner_id = ObjectId()
        self.silent_id = ObjectId()
        self.blog = {
            "_id": ObjectId(),
            "tenant_id": self.tenant_id,
            "title": "Election night",
            "original_creator": self.owner_id,
        }
        self.app.data.insert("tenants", [{"_id": self.tenant_id, "name": "A"}])
        self.app.data.insert("blogs", [dict(self.blog)])
        self.app.data.insert(
            "users",
            [
                {
                    "_id": self.owner_id,
                    "tenant_id": self.tenant_id,
                    "username": "owner",
                    "email": "owner@example.com",
                    "user_preferences": {"email:notification": {"enabled": True}},
                },
                {
                    "_id": self.silent_id,
                    "tenant_id": self.tenant_id,
                    "username": "silent",
                    "email": "silent@example.com",
                },
            ],
        )
        self.requester = {
            "_id": ObjectId(),
            "tenant_id": self.tenant_id,
            "username": "requester",
            "user_type": "administrator",
            "display_name": "Rita Requester",
        }

    async def test_invitation_email_is_sent_to_added_members(self):
        async with self.app.test_request_context("/"):
            flask.g.user = self.requester
            with patch.dict(
                self.app.config, {"SUPERDESK_TESTING": False}
            ), self.app.mail.record_messages() as outbox:
                await send_email_to_added_members(
                    self.blog,
                    [self.owner_id, {"user": str(self.silent_id)}],
                    "http://lb/#/liveblog/edit/1",
                )

        self.assertEqual([m["To"] for m in outbox], ["owner@example.com"])
        self.assertIn("Election night", outbox[0].body)
        self.assertIn("http://lb/#/liveblog/edit/1", outbox[0].body)

    async def test_membership_request_email_is_sent_to_the_owner(self):
        request_id = ObjectId()
        async with self.app.test_request_context("/"):
            flask.g.user = self.requester
            with self.app.mail.record_messages() as outbox:
                await send_email_to_owner(
                    {"_id": request_id, "blog": self.blog["_id"]},
                    self.owner_id,
                    "http://lb",
                )

        self.assertEqual([m["To"] for m in outbox], ["owner@example.com"])
        self.assertIn("Rita Requester", outbox[0].body)
        self.assertIn(f"http://lb/#/liveblog/settings/{request_id}", outbox[0].body)

    async def test_no_request_email_when_the_owner_turned_notifications_off(self):
        async with self.app.test_request_context("/"):
            flask.g.user = self.requester
            with self.app.mail.record_messages() as outbox:
                await send_email_to_owner(
                    {"_id": ObjectId(), "blog": self.blog["_id"]},
                    self.silent_id,
                    "http://lb",
                )

        self.assertEqual(outbox, [])

    def activities(self, name):
        return list(
            self.app.data.mongo.pymongo("activity").db["activity"].find({"name": name})
        )

    async def test_added_members_get_an_activity(self):
        async with self.app.test_request_context("/"):
            flask.g.user = self.requester
            await notify_members(
                self.blog, "http://lb/#/liveblog/edit/1", [self.owner_id]
            )

        (activity,) = self.activities("liveblog:add")
        self.assertEqual(
            [r["user_id"] for r in activity["recipients"]], [self.owner_id]
        )
        self.assertEqual(activity["item"], str(self.blog["_id"]))

    async def test_membership_request_gives_the_owner_an_activity(self):
        async with self.app.test_request_context("/"):
            flask.g.user = self.requester
            await notify_the_owner(
                {"_id": ObjectId(), "blog": self.blog["_id"]}, "http://lb"
            )

        (activity,) = self.activities("liveblog:request")
        self.assertEqual(
            [r["user_id"] for r in activity["recipients"]], [self.owner_id]
        )
