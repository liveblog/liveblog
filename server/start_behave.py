# -*- coding: utf-8 -*-
"""
Run behave (same arguments) with the expected-failures ratchet: exits 0 only when
every failing scenario is listed in EXPECTED_FAILURES_FILE and every listed one fails.

Scenarios are listed by name, not line, so that editing a feature file does not move
them off the list. A Scenario Outline row is listed as behave prints it
(`<name> -- @1.1 <examples name>`).
"""
import os
import sys

from behave.__main__ import run_behave
from behave.configuration import Configuration
from behave.model_core import Status
from behave.runner import Runner

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
EXPECTED_FAILURES_FILE = os.path.join(SERVER_DIR, "behave_expected_failures.txt")


class UsageError(Exception):
    pass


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
                raise UsageError(
                    f"{path}:{number}: scenario before the first `# <cause>: <reason>` line"
                )
            if line in expected:
                raise UsageError(f"{path}:{number}: duplicate scenario {line}")
            if ".feature:" not in line:
                raise UsageError(
                    f"{path}:{number}: expected features/<file>.feature:<scenario name>"
                )
            expected[line] = reason
    return expected


def scenario_id(feature, scenario):
    path = os.path.relpath(os.path.abspath(feature.filename), SERVER_DIR)
    return f"{path}:{scenario.name.strip()}"


def is_full_run(config):
    """True when no tag, name or path selection narrowed the run."""
    paths = [os.path.normpath(p) for p in config.paths]
    return not config.tags.ands and not config.name and paths in ([], ["features"])


def check(features, expected, full_run):
    """Return the problems that fail the run, given the features behave ran."""
    problems = []
    seen = {}
    for feature in features:
        if feature.hook_failed:
            problems.append(
                f"{feature.filename}: before_feature or after_feature hook failed"
            )
        for scenario in feature.walk_scenarios():
            seen.setdefault(scenario_id(feature, scenario), []).append(scenario.status)

    for key, statuses in seen.items():
        listed = key in expected
        if listed and len(statuses) > 1:
            problems.append(f"{key}: listed, but more than one scenario has this name")
            continue
        status = Status.failed if Status.failed in statuses else statuses[0]
        if status == Status.failed and not listed:
            problems.append(f"{key}: failed, not on the list")
        elif status == Status.passed and listed:
            problems.append(f"{key}: passed, remove it from the list")
        elif listed and full_run and status != Status.failed:
            problems.append(f"{key}: listed, but {status.name}")

    ran_files = {key.split(".feature:")[0] for key in seen}
    for key in expected:
        file_part = key.split(".feature:")[0]
        if key in seen:
            continue
        if file_part in ran_files or not os.path.exists(
            os.path.join(SERVER_DIR, file_part + ".feature")
        ):
            problems.append(f"{key}: listed, but no such scenario")
    return problems


def main(args=None):
    try:
        expected = load_expected_failures()
    except UsageError as e:
        print(f"behave ratchet: {e}")
        return 2

    config = Configuration(args)
    runners = []

    def make_runner(config):
        runner = Runner(config)
        runners.append(runner)
        return runner

    behave_failed = run_behave(config, runner_class=make_runner) != 0
    if not runners or runners[0].aborted:
        print("behave ratchet: the run was aborted or did not start")
        return 1
    runner = runners[0]

    problems = check(runner.features, expected, is_full_run(config))
    failed = [
        scenario_id(f, s)
        for f in runner.features
        for s in f.walk_scenarios()
        if s.status == Status.failed
    ]
    if behave_failed and not failed and not problems:
        problems.append("behave failed outside any scenario (see the output above)")

    listed_failed = sum(1 for key in failed if key in expected)
    print(f"\nbehave ratchet: {listed_failed} listed scenarios failed as expected")
    if problems:
        print("behave ratchet: FAILED")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print("behave ratchet: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
