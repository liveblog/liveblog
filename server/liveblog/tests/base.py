import settings
from superdesk.tests import TestCase as SuperdeskTestCase

# liveblog.posts.posts, liveblog.blogs and liveblog.syndication import each other,
# and the cycle resolves only when liveblog.blogs comes first. Core's test setup
# installs apps in set order, so a single test file fails on some hash seeds without this.
import liveblog.blogs  # noqa: F401


class TestCase(SuperdeskTestCase):
    """
    `use_default_apps` would add core's newsroom apps; without it core empties
    CORE_APPS unless the test config sets it.
    """

    use_default_apps = False
    app_config = {"CORE_APPS": settings.CORE_APPS}
