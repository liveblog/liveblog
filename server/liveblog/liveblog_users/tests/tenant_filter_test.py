from base64 import b64encode

import flask
from bson import ObjectId
from eve.utils import ParsedRequest

from superdesk import get_resource_service
from superdesk.utc import utcnow
from superdesk.utils import get_hash

from liveblog.tenancy.backend import TenantEveBackend
from liveblog.tenancy.context import system_context
from liveblog.tests.base import TestCase

PASSWORD = "secret123"


class LiveBlogUsersTenantFilterTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = self.app.test_client()

        self.tenant_a_id = ObjectId()
        self.tenant_b_id = ObjectId()
        self.app.data.insert(
            "tenants",
            [
                {"_id": self.tenant_a_id, "name": "Alpha"},
                {"_id": self.tenant_b_id, "name": "Beta"},
            ],
        )

        self.alice_id = ObjectId()
        self.bob_id = ObjectId()
        password = get_hash(PASSWORD, 4)
        self.app.data.insert(
            "users",
            [
                self.user_doc(self.alice_id, "alice", self.tenant_a_id, password),
                self.user_doc(self.bob_id, "bob", self.tenant_b_id, password),
            ],
        )
        now = utcnow()
        self.app.data.insert(
            "auth",
            [
                {
                    "user": self.alice_id,
                    "token": "alice-token",
                    "_created": now,
                    "_updated": now,
                },
                {
                    "user": self.bob_id,
                    "token": "bob-token",
                    "_created": now,
                    "_updated": now,
                },
            ],
        )

    def user_doc(self, _id, username, tenant_id, password):
        return {
            "_id": _id,
            "username": username,
            "email": "{}@example.com".format(username),
            "password": password,
            "user_type": "administrator",
            "tenant_id": tenant_id,
            "is_active": True,
            "is_enabled": True,
            "needs_activation": False,
        }

    def auth_header(self, token):
        encoded = b64encode("{}:".format(token).encode()).decode()
        return {"Authorization": "basic {}".format(encoded)}

    async def get_json(self, url, token):
        response = await self.client.get(url, headers=self.auth_header(token))
        return response.status_code, await response.get_json()

    def as_user(self, user_id):
        flask.g.user = get_resource_service("users").find_one(req=None, _id=user_id)

    def test_liveblog_users_reads_through_the_tenant_backend(self):
        self.assertIsInstance(
            get_resource_service("liveblog_users").backend, TenantEveBackend
        )
        self.assertNotIsInstance(
            get_resource_service("users").backend, TenantEveBackend
        )

    async def test_list_shows_only_users_of_own_tenant(self):
        status, body = await self.get_json("/api/liveblog_users", "bob-token")
        self.assertEqual(status, 200)
        self.assertEqual([item["_id"] for item in body["_items"]], [str(self.bob_id)])

        status, body = await self.get_json("/api/liveblog_users", "alice-token")
        self.assertEqual(status, 200)
        self.assertEqual([item["_id"] for item in body["_items"]], [str(self.alice_id)])

    async def test_users_of_another_tenant_are_not_found_by_id_or_username(self):
        for url in (
            "/api/liveblog_users/{}".format(self.alice_id),
            "/api/liveblog_users/alice",
        ):
            status, _ = await self.get_json(url, "bob-token")
            self.assertEqual(status, 404, url)

        status, body = await self.get_json(
            "/api/liveblog_users/{}".format(self.alice_id), "alice-token"
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["tenant_id"], str(self.tenant_a_id))

    async def test_users_of_another_tenant_cannot_be_patched(self):
        alice = get_resource_service("users").find_one(req=None, _id=self.alice_id)
        headers = self.auth_header("bob-token")
        headers["If-Match"] = alice["_etag"]
        response = await self.client.patch(
            "/api/liveblog_users/{}".format(self.alice_id),
            headers=headers,
            json={"first_name": "Changed"},
        )
        self.assertEqual(response.status_code, 404)

        stored = get_resource_service("users").find_one(req=None, _id=self.alice_id)
        self.assertNotEqual(stored.get("first_name"), "Changed")

    async def test_service_reads_are_scoped_on_both_paths(self):
        service = get_resource_service("liveblog_users")
        async with self.app.test_request_context("/api"):
            self.as_user(self.bob_id)

            self.assertIsNone(service.find_one(req=None, _id=self.alice_id))
            self.assertIsNone(await service.find_one_async(req=None, _id=self.alice_id))
            self.assertIsNotNone(
                await service.find_one_async(req=None, _id=self.bob_id)
            )

            sync_ids = [
                doc["_id"] for doc in service.get_from_mongo(req=None, lookup={})
            ]
            self.assertEqual(sync_ids, [self.bob_id])

            cursor = await service.get_async(req=None, lookup={})
            self.assertEqual(
                [doc["_id"] for doc in await cursor.to_list()], [self.bob_id]
            )

            cursor = await service.get_from_mongo_async(req=None, lookup={})
            self.assertEqual(
                [doc["_id"] for doc in await cursor.to_list()], [self.bob_id]
            )

    async def test_backend_reads_are_scoped_on_both_paths(self):
        backend = get_resource_service("liveblog_users").backend
        async with self.app.test_request_context("/api"):
            self.as_user(self.bob_id)

            self.assertIsNone(
                backend.find_one("liveblog_users", req=None, _id=self.alice_id)
            )
            self.assertIsNone(
                await backend.find_one_async(
                    "liveblog_users", req=None, _id=self.alice_id
                )
            )
            ids = [doc["_id"] for doc in backend.find("liveblog_users", {})]
            self.assertEqual(ids, [self.bob_id])
            cursor = await backend.find_async("liveblog_users", {})
            self.assertEqual(
                [doc["_id"] for doc in await cursor.to_list()], [self.bob_id]
            )
            cursor = backend.get("liveblog_users", req=ParsedRequest(), lookup={})
            self.assertEqual([doc["_id"] for doc in cursor], [self.bob_id])
            cursor = await backend.get_async(
                "liveblog_users", req=ParsedRequest(), lookup={}
            )
            self.assertEqual(
                [doc["_id"] for doc in await cursor.to_list()], [self.bob_id]
            )

    async def test_requests_authenticate_by_authorization_header_only(self):
        response = await self.client.get(
            "/api/liveblog_users", headers=self.auth_header("bob-token")
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Set-Cookie", response.headers)

        # The same client, so anything the first response stored is sent back.
        response = await self.client.get("/api/liveblog_users")
        self.assertEqual(response.status_code, 401)

    async def test_a_token_in_the_session_cookie_does_not_authenticate(self):
        async with self.client.session_transaction() as session:
            session["session_token"] = "bob-token"

        response = await self.client.get("/api/liveblog_users")
        self.assertEqual(response.status_code, 401)

    async def test_system_context_reads_users_of_every_tenant(self):
        service = get_resource_service("liveblog_users")
        async with self.app.test_request_context("/api"):
            self.as_user(self.bob_id)
            with system_context():
                self.assertIsNotNone(service.find_one(req=None, _id=self.alice_id))
                self.assertIsNotNone(
                    await service.find_one_async(req=None, _id=self.alice_id)
                )
                cursor = await service.get_from_mongo_async(req=None, lookup={})
                ids = {doc["_id"] for doc in await cursor.to_list()}
                self.assertEqual(ids, {self.alice_id, self.bob_id})

    async def test_users_of_every_tenant_can_log_in(self):
        for username, user_id in (("alice", self.alice_id), ("bob", self.bob_id)):
            response = await self.client.post(
                "/api/auth_db", json={"username": username, "password": PASSWORD}
            )
            self.assertEqual(response.status_code, 201, username)
            session = await response.get_json()

            status, body = await self.get_json(
                "/api/liveblog_users/{}".format(user_id), session["token"]
            )
            self.assertEqual(status, 200, username)
