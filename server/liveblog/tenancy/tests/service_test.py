"""
Unit tests for TenantAwareService.

Tests the automatic tenant filtering functionality that ensures data isolation
between tenants at the service layer.

Note: This file tests the TenantAwareService BASE CLASS using unit tests with mocking,
which is appropriate for testing abstract class contracts. Integration testing of
actual tenant isolation with real services and database is covered by:
- liveblog/tenancy/tests/registration_test.py
- liveblog/auth/tests/token_auth_test.py
- liveblog/auth/tests/registration_test.py
"""

import flask
from bson import ObjectId
from unittest.mock import patch, MagicMock

from superdesk.errors import SuperdeskApiError

from liveblog.tests.tenant_test_case import TenantAwareTestCase
from liveblog.tenancy.context import system_context
from liveblog.tenancy.service import TenantAwareArchiveService, TenantAwareService


class TenantAwareServiceTestCase(TenantAwareTestCase):
    """Test TenantAwareService filtering behavior."""

    def setUp(self):
        """Set up test fixtures."""
        self.tenant_id = ObjectId()
        self.user_with_tenant = {
            "_id": ObjectId(),
            "username": "testuser",
            "email": "test@example.com",
            "tenant_id": self.tenant_id,
        }

        # Create a test service instance
        self.service = TenantAwareService("test_resource", backend=MagicMock())

    def test_add_tenant_filter_with_tenant(self):
        """Test _add_tenant_filter adds tenant_id to lookup when user has tenant."""
        flask.g.user = self.user_with_tenant

        lookup = {"some_field": "value"}
        result = self.service._add_tenant_filter(lookup)

        self.assertIn("tenant_id", result)
        self.assertEqual(result["tenant_id"], self.tenant_id)
        self.assertEqual(result["some_field"], "value")

    def test_add_tenant_filter_without_tenant(self):
        """Test _add_tenant_filter raises error when no tenant in request context."""
        from superdesk.errors import SuperdeskApiError

        # In request context (tests), tenant is required
        if hasattr(flask.g, "user"):
            delattr(flask.g, "user")

        lookup = {"some_field": "value"}

        with self.assertRaises(SuperdeskApiError) as context:
            self.service._add_tenant_filter(lookup)

        self.assertEqual(context.exception.status_code, 403)

    def test_add_tenant_filter_converts_string_to_objectid(self):
        """Test _add_tenant_filter converts string tenant_id to ObjectId."""
        user_with_string_tenant = self.user_with_tenant.copy()
        user_with_string_tenant["tenant_id"] = str(self.tenant_id)
        flask.g.user = user_with_string_tenant

        lookup = {}
        result = self.service._add_tenant_filter(lookup)

        self.assertIn("tenant_id", result)
        self.assertIsInstance(result["tenant_id"], ObjectId)
        self.assertEqual(result["tenant_id"], self.tenant_id)

    @patch.object(TenantAwareService, "_add_tenant_filter")
    def test_find_applies_tenant_filter(self, mock_add_filter):
        """Test find() method applies tenant filter to where clause."""
        mock_add_filter.return_value = {"tenant_id": self.tenant_id}

        flask.g.user = self.user_with_tenant

        # Mock the parent find method
        with patch("superdesk.services.BaseService.find") as mock_parent_find:
            mock_parent_find.return_value = MagicMock()

            where = {"field": "value"}
            self.service.find(where)

            # Verify tenant filter was applied
            mock_add_filter.assert_called_once()
            mock_parent_find.assert_called_once()

    @patch.object(TenantAwareService, "_add_tenant_filter")
    def test_find_with_none_where(self, mock_add_filter):
        """Test find() creates empty where dict when None provided."""
        mock_add_filter.return_value = {"tenant_id": self.tenant_id}

        flask.g.user = self.user_with_tenant

        with patch("superdesk.services.BaseService.find") as mock_parent_find:
            mock_parent_find.return_value = MagicMock()

            self.service.find(None)

            # Should call with empty dict that gets filtered
            mock_add_filter.assert_called_once()
            call_args = mock_add_filter.call_args[0][0]
            self.assertIsInstance(call_args, dict)

    @patch.object(TenantAwareService, "_add_tenant_filter")
    def test_find_one_applies_tenant_filter(self, mock_add_filter):
        """Test find_one() method applies tenant filter to lookup."""
        mock_add_filter.return_value = {"_id": "doc_id", "tenant_id": self.tenant_id}

        flask.g.user = self.user_with_tenant

        mock_backend = MagicMock()
        mock_backend.find_one.return_value = {"_id": "doc_id"}

        # A plain MagicMock: patch() would build an AsyncMock for the Quart app,
        # whose calls return coroutines.
        with patch("flask.current_app", new_callable=MagicMock) as mock_app:
            mock_app.data._backend.return_value = mock_backend

            req = MagicMock()
            result = self.service.find_one(req, _id="doc_id")

            mock_add_filter.assert_called_once()
            mock_backend.find_one.assert_called_once_with(
                "test_resource", req=req, _id="doc_id", tenant_id=self.tenant_id
            )
            self.assertEqual(result, {"_id": "doc_id"})

    @patch.object(TenantAwareService, "_add_tenant_filter")
    def test_get_applies_tenant_filter(self, mock_add_filter):
        """Test get() method applies tenant filter to lookup."""
        mock_add_filter.return_value = {"tenant_id": self.tenant_id}

        flask.g.user = self.user_with_tenant

        with patch("superdesk.services.BaseService.get") as mock_parent_get:
            mock_parent_get.return_value = MagicMock()

            req = MagicMock()
            lookup = {"field": "value"}
            self.service.get(req, lookup)

            mock_add_filter.assert_called_once()
            mock_parent_get.assert_called_once()

    def test_on_create_adds_tenant_id_to_documents(self):
        """Test on_create stamps the caller's tenant_id on new documents."""
        flask.g.user = self.user_with_tenant

        docs = [
            {"title": "Doc 1"},
            {"title": "Doc 2"},
            # A client-supplied tenant_id is never trusted
            {"title": "Doc 3", "tenant_id": ObjectId()},
        ]

        with patch("superdesk.services.BaseService.on_create"):
            self.service.on_create(docs)

            for doc in docs:
                self.assertEqual(doc["tenant_id"], self.tenant_id)

    def test_on_create_converts_string_tenant_id_to_objectid(self):
        """Test on_create converts string tenant_id to ObjectId."""
        user_with_string_tenant = self.user_with_tenant.copy()
        user_with_string_tenant["tenant_id"] = str(self.tenant_id)
        flask.g.user = user_with_string_tenant

        docs = [{"title": "Doc 1"}]

        with patch("superdesk.services.BaseService.on_create"):
            self.service.on_create(docs)

            self.assertIsInstance(docs[0]["tenant_id"], ObjectId)
            self.assertEqual(docs[0]["tenant_id"], self.tenant_id)

    def test_on_create_without_tenant_raises_forbidden(self):
        """Test on_create raises SuperdeskApiError when no tenant in request context."""
        from superdesk.errors import SuperdeskApiError

        # In request context (tests), tenant is required
        if hasattr(flask.g, "user"):
            delattr(flask.g, "user")

        docs = [{"title": "Doc 1"}]

        with self.assertRaises(SuperdeskApiError) as context:
            self.service.on_create(docs)

        self.assertEqual(context.exception.status_code, 403)


class TenantIdWriteGuardTestCase(TenantAwareTestCase):
    """`update()` and `replace()` never move a document to another tenant."""

    services = (
        (TenantAwareService, "superdesk.services.BaseService"),
        (TenantAwareArchiveService, "liveblog.archive.service.ArchiveContentService"),
    )

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.tenant_id = ObjectId()
        self.other_tenant_id = ObjectId()
        flask.g.user = {"_id": ObjectId(), "tenant_id": self.tenant_id}
        self.original = {"_id": "doc", "title": "Doc", "tenant_id": self.tenant_id}

    def _each_service(self, method):
        for service_class, parent in self.services:
            with self.subTest(service=service_class.__name__):
                service = service_class("test_resource", backend=MagicMock())
                with patch("{}.{}".format(parent, method)) as parent_method:
                    yield service, parent_method

    def test_update_refuses_another_tenant_id(self):
        for service, parent_update in self._each_service("update"):
            for tenant_id in (self.other_tenant_id, str(self.other_tenant_id), None):
                with self.assertRaises(SuperdeskApiError) as ctx:
                    service.update("doc", {"tenant_id": tenant_id}, self.original)
                self.assertEqual(ctx.exception.status_code, 403)
            parent_update.assert_not_called()

    def test_update_allows_the_stored_tenant_id(self):
        for service, parent_update in self._each_service("update"):
            for tenant_id in (self.tenant_id, str(self.tenant_id)):
                updates = {"title": "New", "tenant_id": tenant_id}
                service.update("doc", updates, self.original)
                self.assertEqual(updates["tenant_id"], self.tenant_id)
                self.assertIsInstance(updates["tenant_id"], ObjectId)
            self.assertEqual(parent_update.call_count, 2)

    def test_update_without_tenant_id_is_untouched(self):
        for service, parent_update in self._each_service("update"):
            updates = {"title": "New"}
            service.update("doc", updates, self.original)
            self.assertEqual(updates, {"title": "New"})
            parent_update.assert_called_once_with("doc", updates, self.original)

    def test_update_is_not_restricted_for_system_requests(self):
        for service, parent_update in self._each_service("update"):
            updates = {"tenant_id": self.other_tenant_id}
            with system_context():
                service.update("doc", updates, self.original)
            with patch(
                "liveblog.tenancy.service.has_request_context", return_value=False
            ):
                service.update("doc", updates, self.original)
            self.assertEqual(updates["tenant_id"], self.other_tenant_id)
            self.assertEqual(parent_update.call_count, 2)

    def test_replace_keeps_the_stored_tenant_id(self):
        for service, parent_replace in self._each_service("replace"):
            document = {"title": "Replaced"}
            service.replace("doc", document, self.original)
            self.assertEqual(document["tenant_id"], self.tenant_id)

            document = {"title": "Replaced", "tenant_id": str(self.tenant_id)}
            service.replace("doc", document, self.original)
            self.assertEqual(document["tenant_id"], self.tenant_id)
            self.assertEqual(parent_replace.call_count, 2)

    def test_replace_refuses_another_tenant_id(self):
        for service, parent_replace in self._each_service("replace"):
            document = {"title": "Replaced", "tenant_id": self.other_tenant_id}
            with self.assertRaises(SuperdeskApiError) as ctx:
                service.replace("doc", document, self.original)
            self.assertEqual(ctx.exception.status_code, 403)
            parent_replace.assert_not_called()

    def test_replace_is_not_restricted_for_system_requests(self):
        for service, parent_replace in self._each_service("replace"):
            document = {"title": "Replaced", "tenant_id": self.other_tenant_id}
            with system_context():
                service.replace("doc", document, self.original)
            self.assertEqual(document["tenant_id"], self.other_tenant_id)
            parent_replace.assert_called_once()
