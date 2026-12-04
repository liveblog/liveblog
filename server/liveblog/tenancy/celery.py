"""
Liveblog's Celery task base classes and the bridge from sync code to coroutines.
"""
import asyncio
import contextvars
import logging
from concurrent.futures import ThreadPoolExecutor

import flask

# Not flask's: under quart_flask_patch, its has_request_context and has_app_context are always False.
from quart import has_app_context, has_request_context
from bson.objectid import ObjectId
from celery import Task
from werkzeug.exceptions import InternalServerError
from superdesk.celery_app import celery
from superdesk.celery_app.context_task import celery_wsgi_instance
from superdesk.celery_app.serializer import CELERY_SERIALIZER_NAME
from superdesk.errors import SuperdeskError
from liveblog.tenancy.context import (
    SYSTEM_MODE,
    get_current_tenant_id,
    set_current_tenant_id,
    reset_current_tenant_id,
    system_context,
)


logger = logging.getLogger(__name__)


def _event_loop():
    """This thread's event loop, created and set if there is none or it is closed."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = None
    if loop is None or loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop


def run_coroutine(coro):
    """
    Run a coroutine to completion from sync code and return its result.

    Without a running loop it uses this thread's loop, which core's task class
    shares (`asyncio.run` would leave the thread without one). Inside a running
    loop it runs on a new loop in a helper thread, with a copy of the context.

    Only for coroutines that keep nothing tied to an event loop: core's async
    resource services would bind their database client to the helper's loop,
    which is closed when the coroutine returns.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        loop_running = False
    else:
        loop_running = True
    # Outside the except block, so errors from the coroutine are not chained to
    # the RuntimeError above.
    if not loop_running:
        return _event_loop().run_until_complete(coro)

    context = contextvars.copy_context()
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        return executor.submit(context.run, _run_on_new_loop, coro).result()
    finally:
        # Not waited for: an exception raised in the caller while it waits, such as
        # Celery's soft time limit, must not be held back until the coroutine ends.
        executor.shutdown(wait=False)


def _run_on_new_loop(coro):
    # Celery's current app is per thread. Without it, a shared task such as core's
    # `send_email` resolves on Celery's fallback app: plain task class, default broker.
    celery.set_current()
    return asyncio.run(coro)


class SyncTask(Task):
    """
    Sync Celery task. Core's task classes have an async `apply_async` (worker) or
    return a coroutine from `__call__` (eager), which sync callers never await.
    """

    abstract = True
    serializer = CELERY_SERIALIZER_NAME
    app_errors = (SuperdeskError, InternalServerError)

    def __call__(self, *args, **kwargs):
        if has_app_context():
            return self._run_handling_errors(*args, **kwargs)
        # A worker process has no app context, and Quart pushes one only from a
        # coroutine. The body then runs on core's worker loop, as core's tasks do.
        return run_coroutine(self._run_in_app_context(*args, **kwargs))

    async def _run_in_app_context(self, *args, **kwargs):
        async with celery_wsgi_instance.get().app_context():
            return self._run_handling_errors(*args, **kwargs)

    def _run_handling_errors(self, *args, **kwargs):
        try:
            return super().__call__(*args, **kwargs)
        except self.app_errors as e:
            logger.exception(f"Error handling task: {e}")


# Carries the tenant to the worker. A custom message header cannot: Celery drops
# it under CELERY_TASK_PROTOCOL = 1 (see LBSD-3002).
TENANT_KWARG = "_tenant_id"


def _current_tenant_id(args):
    """Tenant of the calling code: the request user, the execution context or a document."""
    if has_request_context():
        user = flask.g.get("user")
        if user and user.get("tenant_id"):
            return user["tenant_id"]

    tenant_id = get_current_tenant_id()
    if tenant_id is not None and tenant_id != SYSTEM_MODE:
        return tenant_id

    if args and isinstance(args[0], dict):
        return args[0].get("tenant_id")

    return None


class TenantAwareTask(SyncTask):
    """
    Runs the task in the tenant of the code that dispatched or called it. An
    explicit `tenant_id` kwarg takes precedence.

    Usage:
        @celery.task(base=TenantAwareTask)
        def my_task(blog_id):
            blog = get_resource_service("blogs").find_one(req=None, _id=blog_id)
    """

    # Celery checks the arguments against the task signature, which would reject
    # TENANT_KWARG, so apply_async checks them itself before adding it.
    typing = False

    def apply_async(self, args=None, kwargs=None, **options):
        kwargs = dict(kwargs or {})
        # Retries and re-sent signatures already carry it.
        tenant_id = kwargs.pop(TENANT_KWARG, None)
        if not tenant_id:
            tenant_id = kwargs.pop("tenant_id", None) or _current_tenant_id(args)

        check_arguments = getattr(self, "__header__", None)
        if check_arguments:
            check_arguments(*(args or ()), **kwargs)

        if tenant_id:
            kwargs[TENANT_KWARG] = str(tenant_id)
        return super().apply_async(args, kwargs, **options)

    def __call__(self, *args, **kwargs):
        tenant_id = kwargs.pop(TENANT_KWARG, None) or _current_tenant_id(args)
        if not tenant_id:
            raise RuntimeError(
                f"TenantAwareTask '{self.name}' executed without tenant_id. "
                f"Ensure task is dispatched from authenticated request context."
            )

        if isinstance(tenant_id, str):
            tenant_id = ObjectId(tenant_id)

        token = set_current_tenant_id(tenant_id)
        try:
            return super().__call__(*args, **kwargs)
        finally:
            reset_current_tenant_id(token)


class SystemTask(SyncTask):
    """
    Base task for system operations that bypass tenant filtering.

    Usage:
        @celery.task(base=SystemTask)
        def rebuild_index():
            # Operates across all tenants
            pass
    """

    def __call__(self, *args, **kwargs):
        with system_context():
            return super().__call__(*args, **kwargs)


__all__ = ["SyncTask", "TenantAwareTask", "SystemTask", "run_coroutine"]
