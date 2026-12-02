"""
TenantAwareTask hands the dispatch tenant to the worker through the task kwargs.

The message is captured at `apply_async` and replayed through `__call__` outside the
request, the way a worker runs it, because eager execution never builds a message.
"""
import flask
from bson import ObjectId
from unittest.mock import patch
from quart import has_request_context

from celery.app.task import Task
from superdesk.celery_app import celery
from liveblog.tests.base import TestCase

from liveblog.tenancy.celery import TENANT_KWARG, TenantAwareTask
from liveblog.tenancy.context import (
    _tenant_context,
    get_current_tenant_id,
    reset_current_tenant_id,
    set_current_tenant_id,
    system_context,
)


@celery.task(base=TenantAwareTask)
def record_tenant(item_id):
    return item_id, get_current_tenant_id()


class TenantAwareTaskTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.assertIsNone(_tenant_context.get(), "tenant context leaked into test")
        self.tenant_a, self.tenant_b = ObjectId(), ObjectId()

    def dispatch(self, *args, **kwargs):
        with patch.object(Task, "apply_async") as send:
            record_tenant.apply_async(args=list(args), kwargs=kwargs)
        sent_args, sent_kwargs = send.call_args.args
        return sent_args, sent_kwargs

    def run_on_worker(self, args, kwargs):
        self.assertFalse(has_request_context())
        result = record_tenant(*args, **kwargs)
        self.assertIsNone(_tenant_context.get())
        return result

    async def test_request_user_tenant_reaches_worker(self):
        async with self.app.test_request_context("/"):
            flask.g.user = {"_id": ObjectId(), "tenant_id": self.tenant_a}
            args, kwargs = self.dispatch("item-1")

        self.assertEqual(kwargs, {TENANT_KWARG: str(self.tenant_a)})
        self.assertEqual(self.run_on_worker(args, kwargs), ("item-1", self.tenant_a))

    def test_context_tenant_reaches_worker(self):
        token = set_current_tenant_id(self.tenant_b)
        try:
            args, kwargs = self.dispatch("item-1")
        finally:
            reset_current_tenant_id(token)

        self.assertEqual(self.run_on_worker(args, kwargs), ("item-1", self.tenant_b))

    def test_document_tenant_reaches_worker(self):
        args, kwargs = self.dispatch({"_id": "doc", "tenant_id": self.tenant_a})

        self.assertEqual(kwargs, {TENANT_KWARG: str(self.tenant_a)})
        self.assertEqual(self.run_on_worker(args, kwargs)[1], self.tenant_a)

    async def test_explicit_tenant_wins(self):
        async with self.app.test_request_context("/"):
            flask.g.user = {"_id": ObjectId(), "tenant_id": self.tenant_a}
            _, kwargs = self.dispatch("item-1", tenant_id=self.tenant_b)

        self.assertEqual(kwargs, {TENANT_KWARG: str(self.tenant_b)})

    def test_resent_message_keeps_its_tenant(self):
        token = set_current_tenant_id(self.tenant_b)
        try:
            _, kwargs = self.dispatch("item-1", **{TENANT_KWARG: str(self.tenant_a)})
        finally:
            reset_current_tenant_id(token)

        self.assertEqual(kwargs, {TENANT_KWARG: str(self.tenant_a)})

    def test_system_mode_does_not_count_as_tenant(self):
        with system_context():
            args, kwargs = self.dispatch("item-1")

        self.assertEqual(kwargs, {})
        with self.assertRaises(RuntimeError):
            self.run_on_worker(args, kwargs)

    async def test_synchronous_call_uses_request_tenant(self):
        async with self.app.test_request_context("/"):
            flask.g.user = {"_id": ObjectId(), "tenant_id": self.tenant_a}
            self.assertEqual(record_tenant("item-1"), ("item-1", self.tenant_a))

    def test_arguments_are_still_checked(self):
        with self.assertRaises(TypeError):
            self.dispatch("item-1", "unexpected")
