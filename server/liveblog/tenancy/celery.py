"""
Tenant-aware Celery task base classes.
"""
import flask
from bson.objectid import ObjectId
from superdesk.celery_app import AppContextTask
from liveblog.tenancy.context import (
    SYSTEM_MODE,
    get_current_tenant_id,
    set_current_tenant_id,
    reset_current_tenant_id,
    system_context,
)


# Carries the tenant to the worker. A custom message header cannot: Celery drops
# it under CELERY_TASK_PROTOCOL = 1 (see LBSD-3002).
TENANT_KWARG = "_tenant_id"


def _current_tenant_id(args):
    """Tenant of the calling code: the request user, the execution context or a document."""
    if flask.has_request_context():
        user = flask.g.get("user")
        if user and user.get("tenant_id"):
            return user["tenant_id"]

    tenant_id = get_current_tenant_id()
    if tenant_id is not None and tenant_id != SYSTEM_MODE:
        return tenant_id

    if args and isinstance(args[0], dict):
        return args[0].get("tenant_id")

    return None


class TenantAwareTask(AppContextTask):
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


class SystemTask(AppContextTask):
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


__all__ = ["TenantAwareTask", "SystemTask"]
