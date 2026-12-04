# -*- coding: utf-8; -*-
#
# This file is part of Superdesk.
#
# Copyright 2013, 2014 Sourcefabric z.u. and contributors.
#
# For the full copyright and license information, please see the
# AUTHORS and LICENSE files distributed with this source code, or
# at https://www.sourcefabric.org/superdesk/license

from app import get_app
from liveblog.tests.environment import (
    run_until_complete,
    setup_before_feature,
    setup_before_scenario,
)
from superdesk.tests.environment import after_scenario  # noqa: F401
from settings import CORE_APPS, INSTALLED_APPS, BEHAVE_TESTS_FIXTURES_PATH

CONFIG = {
    "CORE_APPS": CORE_APPS,
    "INSTALLED_APPS": INSTALLED_APPS,
    "ELASTICSEARCH_FORCE_REFRESH": True,
    "BEHAVE_TESTS_FIXTURES_PATH": BEHAVE_TESTS_FIXTURES_PATH,
    "NO_TAKES": True,
    "CELERY_ALWAYS_EAGER": True,
    "MAIL_SUPPRESS_SEND": True,
    "STRIPE_BILLING_REQUIRED": False,
}


def before_all(context):
    context.config.setup_logging()


def before_feature(context, feature):
    run_until_complete(setup_before_feature(context, CONFIG, app_factory=get_app))


def _get_skip_reason(scenario):
    """Return the skip reason from a @skip or @skip.<reason> tag, or None if absent."""
    for tag in scenario.tags:
        if tag == "skip":
            return "No reason provided"
        if tag.startswith("skip."):
            return tag[5:].replace("_", " ")
    return None


def before_scenario(context, scenario):
    reason = _get_skip_reason(scenario)
    if reason is not None:
        scenario.skip(reason)
        return

    run_until_complete(setup_before_scenario(context, scenario))
