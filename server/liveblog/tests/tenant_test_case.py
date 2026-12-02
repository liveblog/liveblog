"""
Base test case for tenant-aware services.

Provides utilities for setting user context and managing tenant isolation
in tests.
"""

import flask
from bson import ObjectId
from liveblog.tests.base import TestCase
from superdesk import get_resource_service


class TenantAwareTestCase(TestCase):
    """
    Base test case for testing tenant-aware services.

    Set up tenants and users in `asyncSetUp`: a sync `setUp` runs before the
    request context tenant filtering needs is pushed.

    Usage:
        class MyServiceTestCase(TenantAwareTestCase):
            async def asyncSetUp(self):
                await super().asyncSetUp()
                tenants.init_app(self.app)
                self.setup_tenant_and_user()

            def test_something(self):
                # flask.g.user is set, self.tenant_id and self.user are available
                service = get_resource_service('my_resource')
                service.post([{'title': 'Test'}])
    """

    async def asyncSetUp(self):
        """
        Push a request context so that flask.g.user is read and tenant filtering is active.

        Runs after a sync `setUp`, so a subclass `setUp` still has no context.
        """
        await super().asyncSetUp()
        request_ctx = self.app.test_request_context("/")
        await request_ctx.push()
        self.addAsyncCleanup(request_ctx.pop)

    def tearDown(self):
        self.cleanup_user_context()
        super().tearDown()

    def setup_tenant_and_user(self, tenant_name="Test Tenant", username="testuser"):
        """
        Create default tenant and user for tests.

        Creates a test tenant and user, then sets flask.g.user automatically.
        Call this method after your test has initialized all required modules.

        Args:
            tenant_name (str): Name for the test tenant
            username (str): Username for the test user

        Returns:
            tuple: (tenant_id, user) for convenience

        Example:
            async def asyncSetUp(self):
                await super().asyncSetUp()
                # Initialize required modules first
                tenants.init_app(self.app)
                # Then set up tenant context
                self.setup_tenant_and_user()
        """
        tenants_service = get_resource_service("tenants")
        self.tenant_id = tenants_service.post([{"name": tenant_name}])[0]

        self.user = {
            "_id": ObjectId(),
            "username": username,
            "tenant_id": self.tenant_id,
        }

        self.set_user_context(self.user)
        return self.tenant_id, self.user

    def cleanup_user_context(self):
        """Clean up user context after test."""
        if hasattr(flask.g, "user"):
            delattr(flask.g, "user")

    def set_user_context(self, user):
        """
        Set the current user context for tenant-aware operations.

        This method explicitly sets flask.g.user, making it clear that the test
        is operating within a specific user's context. This is required for any
        operations on tenant-aware services.

        Args:
            user (dict): User document with at least _id and tenant_id fields

        Example:
            def test_cross_user_isolation(self):
                # Test as first user
                self.set_user_context(self.user)
                service.post([{'title': 'User 1 item'}])

                # Test as second user in same tenant
                user2 = {'_id': ObjectId(), 'tenant_id': self.tenant_id, 'username': 'user2'}
                self.set_user_context(user2)
                items = service.get(req=None, lookup={})
                # Both users see items from same tenant
        """
        flask.g.user = user


__all__ = ["TenantAwareTestCase"]
