"""
Expected-failures ratchet: every test listed in EXPECTED_FAILURES_FILE is marked
`xfail(strict=True)`, so it must fail until it is removed from the list.
"""
import gc
import os
import sys
import warnings

# Patches `flask` to Quart before any test module imports it, as app.py does.
import superdesk.flask  # noqa: F401
import pytest

EXPECTED_FAILURES_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "pytest_expected_failures.txt"
)


def load_expected_failures(path=EXPECTED_FAILURES_FILE):
    expected = {}
    reason = None
    with open(path) as f:
        for number, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                reason = line.lstrip("#").strip()
                continue
            if reason is None:
                raise pytest.UsageError(
                    f"{path}:{number}: node id before the first `# <cause>: <reason>` line"
                )
            if line in expected:
                raise pytest.UsageError(f"{path}:{number}: duplicate node id {line}")
            expected[line] = reason
    return expected


# Runs before `-k` and `-m` deselect anything, so that a listed test that is
# merely deselected is not reported as missing.
@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(session, config, items):
    expected = load_expected_failures()
    collected = {item.nodeid: item for item in items}
    collected_files = {nodeid.split("::")[0] for nodeid in collected}

    # Listed tests that no longer exist are reported only for files collected in
    # full, so that running single node ids still works.
    whole_files = not any("::" in arg for arg in config.args)
    missing = [
        nodeid
        for nodeid in expected
        if nodeid not in collected
        and (
            (whole_files and nodeid.split("::")[0] in collected_files)
            or not os.path.exists(os.path.join(config.rootpath, nodeid.split("::")[0]))
        )
    ]
    if missing:
        raise pytest.UsageError(
            f"{EXPECTED_FAILURES_FILE} lists tests that do not exist:\n"
            + "\n".join(sorted(missing))
        )

    for nodeid, reason in expected.items():
        item = collected.get(nodeid)
        if item is not None:
            item.add_marker(pytest.mark.xfail(reason=reason, strict=True))


def _dropped_coroutines():
    """Free garbage and return the "never awaited" warnings that doing so raised."""
    # pytest keeps the last failure in sys.last_* for post-mortem debugging
    # until the next test's call, which keeps its frames and their locals alive.
    for name in ("last_type", "last_value", "last_traceback", "last_exc"):
        if hasattr(sys, name):
            delattr(sys, name)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        gc.collect()
    return [str(w.message) for w in caught if "was never awaited" in str(w.message)]


# A never-awaited coroutine held in a reference cycle or by a failed test's frames
# warns only at a garbage collection, on whichever later test triggers one.
# Collecting after each test reports it on the test that dropped it.
@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item):
    try:
        result = yield
    finally:
        dropped = _dropped_coroutines()
    if dropped:
        pytest.fail("\n".join(dropped), pytrace=False)
    return result


_previous_test = {"nodeid": None, "failed": False}


def pytest_runtest_logreport(report):
    if report.nodeid != _previous_test["nodeid"]:
        _previous_test.update(nodeid=report.nodeid, failed=False)
    if report.failed or hasattr(report, "wasxfail"):
        _previous_test["failed"] = True


# A failed unittest test's frames are freed only after its teardown, so a
# coroutine found here was dropped by the previous test: an error only if it passed.
@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    dropped = _dropped_coroutines()
    if dropped and not _previous_test["failed"]:
        pytest.fail(
            f"dropped by the previous test ({_previous_test['nodeid']}):\n"
            + "\n".join(dropped),
            pytrace=False,
        )
    return (yield)
