import flask
import liveblog.blogs as blog_app
import liveblog.advertisements as advert_app
import liveblog.client_modules as client_modules
import liveblog.tenants as tenants_app
import liveblog.theme_settings as theme_settings_app
import liveblog.themes as themes_app

from unittest.mock import MagicMock, patch
from celery.app.task import Task
from superdesk import get_resource_service
from superdesk.errors import SuperdeskApiError
from liveblog.tenancy.context import system_context
from liveblog.tests.tenant_test_case import TenantAwareTestCase
from liveblog.instance_settings.features_service import FeaturesService
from liveblog.common import run_once
from liveblog.blogs.tasks import post_auto_output_creation


def db_service_mock():
    """Mock database service with a method to simulate database config retrieval."""
    db_service = MagicMock()
    db_service.get_existing_config = MagicMock()
    return db_service


class BlogsTestCase(TenantAwareTestCase):
    @run_once
    def setup_test_case(self):
        test_config = {
            "LIVEBLOG_DEBUG": True,
            "DEBUG": False,
            "CELERY_ALWAYS_EAGER": True,
        }
        self.app.config.update(test_config)

        for lb_app in [
            tenants_app,
            themes_app,
            theme_settings_app,
            blog_app,
            advert_app,
            client_modules,
        ]:
            lb_app.init_app(self.app)

    def setUp(self):
        super().setUp()
        self.setup_test_case()
        self.setup_tenant_and_user()
        self.app.features = FeaturesService(self.app, db_service_mock())

        # Create a "default" system theme with outputChannel options
        themes_service = get_resource_service("themes")
        with system_context():
            themes_service.post(
                [
                    {
                        "name": "default",
                        "tenant_id": None,
                        "options": [
                            {"name": "outputChannel", "default": False},
                            {"name": "outputChannelName", "default": "Default output"},
                            {"name": "outputChannelTheme", "default": "amp"},
                        ],
                    }
                ]
            )

        self.blog_with_output = {
            "title": "Test blog",
            "description": "",
            "members": [],
            "posts_order_sequence": 0.0,
            "blog_status": "open",
            "syndication_enabled": False,
            "market_enabled": False,
            "category": "",
            "total_posts": 0,
            "original_creator": "5b1a6935fd16ad1ce83822da",
            "blog_preferences": {"language": "en", "theme": "default"},
            "tenant_id": self.tenant_id,
            "_etag": "853b12bef642b42b67f8e2273b19f4cba5c88ac3",
            "_id": "5b35df76fd16ad23840abb70",
            "_links": {
                "self": {"title": "Blog", "href": "blogs/5b35df76fd16ad23840abb70"}
            },
            "_status": "OK",
        }

        self.blog_without_output = {
            "title": "Test blog",
            "description": "",
            "members": [],
            "posts_order_sequence": 0.0,
            "blog_status": "open",
            "syndication_enabled": False,
            "market_enabled": False,
            "category": "",
            "total_posts": 0,
            "original_creator": "5b1a6935fd16ad1ce83822da",
            "blog_preferences": {"language": "en", "theme": "default"},
            "tenant_id": self.tenant_id,
            "_etag": "853b12bef642b42b67f8e2273b19f4cba5c88ac3",
            "_id": "5b35df76fd16ad23840abb70",
            "_links": {
                "self": {"title": "Blog", "href": "blogs/5b35df76fd16ad23840abb70"}
            },
            "_status": "OK",
        }

    def test_if_not_check_max_active(self):
        self.app.features.current_sub_level = MagicMock(return_value="network")
        increment = 0
        self.assertEqual(
            get_resource_service("blogs")._check_max_active(increment), None
        )

    def test_if_check_max_active(self):
        plan = "basic"
        self.app.features._settings = {plan: {"limits": {"blogs": 5}}}
        self.app.features.current_sub_level = MagicMock(return_value=plan)

        with self.assertRaises(SuperdeskApiError):
            get_resource_service("blogs")._check_max_active(10)

    def test_auto_create_output(self):
        self.app.features.current_sub_level = MagicMock(return_value="network")

        # Create theme_settings with outputChannel=True for this tenant
        theme_settings_service = get_resource_service("theme_settings")
        theme_settings_service.post(
            [
                {
                    "tenant_id": self.tenant_id,
                    "theme_name": "default",
                    "settings": {
                        "outputChannel": True,
                        "outputChannelName": "Test channel",
                        "outputChannelTheme": "amp",
                    },
                }
            ]
        )

        get_resource_service("blogs")._auto_create_output(self.blog_with_output)
        self.assertIsNotNone(
            get_resource_service("outputs").find(
                {"blog": self.blog_with_output["_id"]}
            )[0]
        )

    def test_auto_created_output_keeps_blog_tenant_on_worker(self):
        self.app.features.current_sub_level = MagicMock(return_value="network")
        get_resource_service("theme_settings").post(
            [
                {
                    "tenant_id": self.tenant_id,
                    "theme_name": "default",
                    "settings": {"outputChannel": True},
                }
            ]
        )

        # Capture the message and replay it outside the request, as a worker does.
        # The patch stays on so the replay does not dispatch further tasks.
        with patch.object(Task, "apply_async") as send:
            get_resource_service("blogs")._auto_create_output(self.blog_with_output)
            args, kwargs = send.call_args.args

            user = flask.g.user
            self.ctx.pop()
            try:
                with self.app.app_context():
                    self.assertFalse(flask.has_request_context())
                    post_auto_output_creation(*args, **kwargs)
            finally:
                self.ctx.push()
                flask.g.user = user

        output = get_resource_service("outputs").find(
            {"blog": self.blog_with_output["_id"]}
        )[0]
        self.assertEqual(output["tenant_id"], self.tenant_id)

    def test_not_auto_create_output(self):
        self.app.features.current_sub_level = MagicMock(return_value="network")

        # Create theme_settings with outputChannel=False for this tenant
        theme_settings_service = get_resource_service("theme_settings")
        theme_settings_service.post(
            [
                {
                    "tenant_id": self.tenant_id,
                    "theme_name": "default",
                    "settings": {
                        "outputChannel": False,
                        "outputChannelName": "Test channel",
                        "outputChannelTheme": "amp",
                    },
                }
            ]
        )

        get_resource_service("blogs")._auto_create_output(self.blog_without_output)
        with self.assertRaises(IndexError):
            get_resource_service("outputs").find(
                {"blog": self.blog_without_output["_id"]}
            )[0]
