import asyncio
import contextvars
import signal
import threading
import time

from bson import ObjectId
from celery import chain, current_app
from quart import has_app_context
from superdesk.celery_app import celery
from superdesk.celery_app.context_task import celery_wsgi_instance

from liveblog.tests.base import TestCase
from liveblog.tenancy.celery import (
    TENANT_KWARG,
    SyncTask,
    SystemTask,
    TenantAwareTask,
    run_coroutine,
)
from liveblog.tenancy.context import (
    SYSTEM_MODE,
    _tenant_context,
    get_current_tenant_id,
    reset_current_tenant_id,
    set_current_tenant_id,
)


async def context_seen_by_coroutine():
    await asyncio.sleep(0)
    return has_app_context(), get_current_tenant_id()


def record_context():
    return {
        "app_context": has_app_context(),
        "tenant": get_current_tenant_id(),
        "coroutine": run_coroutine(context_seen_by_coroutine()),
    }


@celery.task(base=SyncTask)
def sync_record_context():
    return record_context()


@celery.task(base=TenantAwareTask)
def tenant_record_context():
    return record_context()


@celery.task(base=SystemTask)
def system_record_context():
    return record_context()


attempts = []


@celery.task(bind=True, base=TenantAwareTask, max_retries=1)
def retry_once(self):
    attempts.append((self.request.retries, get_current_tenant_id(), has_app_context()))
    if not self.request.retries:
        raise self.retry(countdown=0)
    return "retried"


links = []


@celery.task(base=SyncTask)
def chain_link(previous, label):
    links.append(label)
    return label


@celery.task(base=SyncTask)
def run_chain():
    chain(chain_link.s(None, "first"), chain_link.s("second")).apply_async()


class SyncTaskTestCase(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.assertIsNone(_tenant_context.get(), "tenant context leaked into test")
        self.tenant_id = ObjectId()

    def on_worker(self, task, *args, **kwargs):
        """Call the task the way a worker process does: no app context, no running loop."""
        outcome = {}

        def worker():
            celery_wsgi_instance.set(self.app)
            try:
                outcome["result"] = task(*args, **kwargs)
                outcome["tenant_after"] = _tenant_context.get()
                loop = asyncio.get_event_loop()
                outcome["loop_open"] = not loop.is_closed()
                loop.close()
            except BaseException as e:
                outcome["error"] = e

        thread = threading.Thread(target=contextvars.Context().run, args=(worker,))
        thread.start()
        thread.join(30)
        if "error" in outcome:
            raise outcome["error"]
        return outcome

    def test_run_coroutine_without_running_loop_keeps_the_thread_loop(self):
        loop = asyncio.get_event_loop()
        token = set_current_tenant_id(self.tenant_id)
        try:
            seen = run_coroutine(context_seen_by_coroutine())
        finally:
            reset_current_tenant_id(token)

        self.assertEqual(seen, (True, self.tenant_id))
        self.assertIs(asyncio.get_event_loop(), loop)
        self.assertFalse(loop.is_closed())

    async def test_run_coroutine_inside_running_loop(self):
        token = set_current_tenant_id(self.tenant_id)
        try:
            seen = run_coroutine(context_seen_by_coroutine())
        finally:
            reset_current_tenant_id(token)

        self.assertEqual(seen, (True, self.tenant_id))

    async def test_run_coroutine_inside_running_loop_keeps_the_celery_app(self):
        async def current_celery_app():
            return current_app._get_current_object()

        self.assertIs(run_coroutine(current_celery_app()), celery)

    async def test_run_coroutine_inside_running_loop_does_not_hold_back_an_interrupt(
        self,
    ):
        def interrupt(signum, frame):
            raise TimeoutError("time limit")

        previous = signal.signal(signal.SIGALRM, interrupt)
        signal.setitimer(signal.ITIMER_REAL, 0.1)
        started = time.monotonic()
        try:
            with self.assertRaisesRegex(TimeoutError, "time limit"):
                run_coroutine(asyncio.sleep(2))
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)

        self.assertLess(time.monotonic() - started, 1)

    def test_run_coroutine_raises_the_coroutine_error(self):
        async def fail():
            raise ValueError("from the coroutine")

        with self.assertRaisesRegex(ValueError, "from the coroutine"):
            run_coroutine(fail())

    async def test_direct_call_inside_running_loop_returns_the_result(self):
        self.assertEqual(
            sync_record_context(),
            {"app_context": True, "tenant": None, "coroutine": (True, None)},
        )

    async def test_eager_dispatch_inside_running_loop_runs_the_task(self):
        token = set_current_tenant_id(self.tenant_id)
        try:
            result = tenant_record_context.delay().get()
        finally:
            reset_current_tenant_id(token)

        self.assertEqual(result["tenant"], self.tenant_id)
        self.assertEqual(result["coroutine"], (True, self.tenant_id))

    async def test_eager_retry_runs_in_the_tenant_and_app_context(self):
        attempts.clear()
        token = set_current_tenant_id(self.tenant_id)
        try:
            result = retry_once.delay().get()
        finally:
            reset_current_tenant_id(token)

        self.assertEqual(result, "retried")
        self.assertEqual(
            attempts, [(0, self.tenant_id, True), (1, self.tenant_id, True)]
        )

    async def test_chain_from_a_task_body_runs_in_order(self):
        links.clear()
        run_chain.delay().get()

        self.assertEqual(links, ["first", "second"])

    def test_worker_pushes_an_app_context(self):
        outcome = self.on_worker(sync_record_context)

        self.assertEqual(
            outcome["result"],
            {"app_context": True, "tenant": None, "coroutine": (True, None)},
        )
        self.assertTrue(outcome["loop_open"])

    def test_tenant_aware_task_on_worker(self):
        outcome = self.on_worker(
            tenant_record_context, **{TENANT_KWARG: str(self.tenant_id)}
        )

        self.assertEqual(
            outcome["result"],
            {
                "app_context": True,
                "tenant": self.tenant_id,
                "coroutine": (True, self.tenant_id),
            },
        )
        self.assertIsNone(outcome["tenant_after"])

    def test_tenant_aware_task_on_worker_without_tenant_fails(self):
        with self.assertRaisesRegex(RuntimeError, "executed without tenant_id"):
            self.on_worker(tenant_record_context)

    def test_system_task_on_worker(self):
        outcome = self.on_worker(system_record_context)

        self.assertEqual(outcome["result"]["tenant"], SYSTEM_MODE)
        self.assertEqual(outcome["result"]["coroutine"], (True, SYSTEM_MODE))
        self.assertIsNone(outcome["tenant_after"])
