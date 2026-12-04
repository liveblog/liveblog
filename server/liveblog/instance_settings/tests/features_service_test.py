import pytest
from unittest.mock import MagicMock, patch
from superdesk.tests import AsyncQuartTestCase
from ..features_service import FeaturesService


SUBSCRIPTION_LEVEL = "basic"
SUBSCRIPTION_LEVEL_NETWORK = "network"


@pytest.fixture
def db_service():
    """Mock database service with a method to simulate database config retrieval."""
    db_service = MagicMock()
    db_service.get_existing_config = MagicMock()
    return db_service


@pytest.fixture
def app():
    """Mock app context."""
    return MagicMock()


@pytest.fixture
def service(app, db_service):
    """Instance of the FeaturesService with mocked dependencies."""
    return FeaturesService(app, db_service)


def test_load_settings_with_no_settings_found(db_service, service):
    """Test load_settings when no settings are present in the database."""

    db_service.get_existing_config.return_value = {}
    assert (
        service.load_settings() == {}
    ), "Should return an empty dictionary if no settings are found"
    db_service.get_existing_config.assert_called_once()


def test_load_settings_with_settings_found(db_service, service):
    """Test load_settings when settings are present."""

    expected_settings = {"settings": {"features": {"feature_x": True}}}
    db_service.get_existing_config.return_value = expected_settings
    assert (
        service.load_settings() == expected_settings["settings"]
    ), "Should return the settings from the database"


def test_get_settings_when_not_loaded(db_service, service):
    """Test get_settings to load settings if not already loaded."""

    expected_settings = {"settings": {"features": {"feature_x": True}}}
    db_service.get_existing_config.return_value = expected_settings
    assert service.get_settings() == expected_settings["settings"]
    db_service.get_existing_config.assert_called_once()


def test_get_settings_when_already_loaded(service):
    """Test get_settings when settings are already loaded."""

    service._settings = {"features": {"feature_x": True}}
    assert service.get_settings() == {"features": {"feature_x": True}}


def test_current_sub_level_uses_tenant_subscription_level(service):
    """Tenant subscription_level takes precedence over the global setting."""

    with patch("liveblog.tenancy.get_tenant") as get_tenant:
        get_tenant.return_value = {"subscription_level": "team"}

        assert service.current_sub_level() == "team"


class CurrentSubLevelRequestContextTest(AsyncQuartTestCase):
    async def test_current_sub_level_hydrates_request_context_before_fallback(self):
        service = FeaturesService(MagicMock(), MagicMock())
        async with self.app.test_request_context(
            "/", headers={"Authorization": "Bearer token-1"}
        ):
            with patch("liveblog.tenancy.get_tenant") as get_tenant, patch(
                "liveblog.auth.token_auth.get_authenticated_user_from_context"
            ) as get_user, patch(
                "liveblog.auth.token_auth.get_request_auth_token"
            ) as get_token, patch(
                "liveblog.auth.token_auth.hydrate_request_context_from_token"
            ) as hydrate:
                get_tenant.side_effect = [None, {"subscription_level": "team"}]
                get_user.return_value = None
                get_token.return_value = "token-1"

                assert service.current_sub_level() == "team"
                hydrate.assert_called_once_with("token-1", touch_session=False)


def test_is_enabled_with_network_subscription_level(service):
    """Test is_enabled returns True when the subscription level is network."""

    service.current_sub_level = MagicMock(return_value=SUBSCRIPTION_LEVEL_NETWORK)
    assert service.is_enabled("feature_x") is True


def test_is_enabled_with_feature_off(service):
    """Test is_enabled returns False when the feature is disabled."""

    service._settings = {"basic": {"features": {"feature_x": False}}}
    service.current_sub_level = MagicMock(return_value=SUBSCRIPTION_LEVEL)
    assert service.is_enabled("feature_x") is False


def test_is_enabled_with_feature_on(service):
    """Test is_enabled returns True when the feature is enabled."""

    service._settings = {"basic": {"features": {"feature_x": True}}}
    service.current_sub_level = MagicMock(return_value=SUBSCRIPTION_LEVEL)
    assert service.is_enabled("feature_x") is True


def test_get_settings_for_with_existing_key(service):
    "Should return limits for the 'basic' subscription level."

    service.get_settings = MagicMock(
        return_value={
            "basic": {"limits": {"feature_x": 10}, "features": {"feature_y": True}}
        }
    )
    service.current_sub_level = MagicMock(return_value="basic")
    limits = service._get_settings_for("limits")
    assert limits == {"feature_x": 10}


def test_get_settings_for_with_nonexistent_key(service):
    "Should return an empty dictionary for a nonexistent key."

    service.get_settings = MagicMock(
        return_value={"basic": {"features": {"feature_y": True}}}
    )
    service.current_sub_level = MagicMock(return_value="basic")
    limits = service._get_settings_for("limits")
    assert limits == {}


def test_is_limit_reached_under_network_subscription(service):
    """Test that limits are ignored under network subscription."""
    service.is_network_subscription = MagicMock(return_value=True)

    assert service.is_limit_reached("feature_x", 100) is False


def test_is_limit_reached_below_limit(service):
    "Should return False when usage is below the limit."

    service.is_network_subscription = MagicMock(return_value=False)
    service._get_settings_for = MagicMock(return_value={"feature_x": 10})

    assert service.is_limit_reached("feature_x", 5) is False


def test_is_limit_reached_above_limit(service):
    "Should return True when usage exceeds the limit."

    service.is_network_subscription = MagicMock(return_value=False)
    service._get_settings_for = MagicMock(return_value={"feature_x": 10})
    assert service.is_limit_reached("feature_x", 15) is True


def test_is_limit_reached_no_limit_set(service):
    "Should return True when no limit is set."

    service.is_network_subscription = MagicMock(return_value=False)
    service._get_settings_for = MagicMock(return_value={})

    assert service.is_limit_reached("feature_x", 5) is True


def test_get_feature_limit_with_limit_set(service):
    "Should return limit if set."
    service.is_network_subscription = MagicMock(return_value=False)
    service._get_settings_for = MagicMock(return_value={"feature_x": 10})

    assert service.get_feature_limit("feature_x") == 10


def test_get_feature_limit_with_no_limit_set(service):
    "Should return 0 if limit is not set."
    service.is_network_subscription = MagicMock(return_value=False)
    service._get_settings_for = MagicMock(return_value={})

    assert service.get_feature_limit("feature_x") == 0


def test_is_bandwidth_limit_enabled_with_limit_set(service):
    "Should return True if bandwidth limit is set."
    service.is_network_subscription = MagicMock(return_value=False)
    service._get_settings_for = MagicMock(return_value={"bandwidth_limit": 50})

    assert service.is_bandwidth_limit_enabled() is True


def test_is_bandwidth_limit_enabled_with_no_limit_set(service):
    "Should return False if bandwidth limit is 0 or not set."
    service.is_network_subscription = MagicMock(return_value=False)
    service._get_settings_for = MagicMock(return_value={"bandwidth_limit": 0})

    assert service.is_bandwidth_limit_enabled() is False
