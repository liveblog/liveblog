import logging
import flask
from superdesk.errors import SuperdeskApiError
from settings import SUBSCRIPTION_LEVEL, SUBSCRIPTION_LEVEL_NETWORK

logger = logging.getLogger("liveblog")

USER_MANAGEMENT = "user_management"

# Features that count as enabled when a plan does not list them. Every other
# missing feature counts as disabled. Keep in sync with FEATURE_DEFAULTS in
# client/app/scripts/liveblog-features.service.ts.
FEATURE_DEFAULTS = {USER_MANAGEMENT: True}


class FeaturesService:
    """
    Service to manage feature flags based on user subscription levels.
    Loads and caches settings from a database.
    """

    def __init__(self, app, db_service):
        self.app = app
        self.db_service = db_service

        # will be loaded until it is necessary
        self._settings = None

    def load_settings(self):
        """
        Loads settings from the database into the service. If no settings are found,
        logs an error and initializes an empty settings dictionary.

        Returns:
            dict: The loaded or default settings dictionary.
        """

        db_settings = self.db_service.get_existing_config()
        settings = db_settings.get("settings", {})
        if not settings:
            logger.error(
                "No settings found in database. Please initialize the instance settings."
            )

        self._settings = settings
        return self._settings

    def get_settings(self):
        """
        Retrieves the cached settings. If settings are not loaded, it triggers the load process.

        Returns:
            dict: The current settings dictionary.
        """

        if self._settings:
            return self._settings

        return self.load_settings()

    def current_sub_level(self):
        """
        Returns the subscription level for the current tenant.

        In HTTP requests, reads from the tenant document (cached per-request
        via flask.g). Falls back to the global SUBSCRIPTION_LEVEL env var
        for CLI commands and Celery tasks without tenant context.
        """
        from liveblog.tenancy import get_tenant

        tenant = get_tenant(required=False)

        if not tenant and flask.has_request_context():
            from liveblog.auth.token_auth import (
                get_authenticated_user_from_context,
                get_request_auth_token,
                hydrate_request_context_from_token,
            )

            if not get_authenticated_user_from_context():
                hydrate_request_context_from_token(
                    get_request_auth_token(), touch_session=False
                )
                tenant = get_tenant(required=False)

        if tenant:
            return tenant.get("subscription_level", SUBSCRIPTION_LEVEL)
        return SUBSCRIPTION_LEVEL

    def is_network_subscription(self):
        return self.current_sub_level() == SUBSCRIPTION_LEVEL_NETWORK

    def is_enabled(self, feature_name):
        """
        Checks if a specific feature is enabled for the current subscription level.

        Args:
            feature_name (str): The name of the feature to check.

        Returns:
            bool: True if the feature is enabled, False otherwise.
        """

        if self.is_network_subscription():
            return True

        features = self._get_settings_for("features")

        return features.get(feature_name, FEATURE_DEFAULTS.get(feature_name, False))

    def is_limit_reached(self, feature_name, current_usage):
        """
        Checks if the limit for a specific feature has been reached.

        Args:
            feature_name (str): The name of the feature to check the limit.

        Returns:
            bool: True if the limit has been reached, False otherwise.
        """

        if self.is_network_subscription():
            return False

        limits = self._get_settings_for("limits")
        subscription_limit = limits.get(feature_name, 0)

        return current_usage > subscription_limit

    def get_feature_limit(self, feature_name):
        """
        Returns the limit for a specific feature

        Args:
            feature_name (str): The name of the feature to return the limit.

        Returns:
            integer: The limit of the feature, 0 if not found
        """

        if self.is_network_subscription():
            return 0

        limits = self._get_settings_for("limits")
        return limits.get(feature_name, 0)

    def is_bandwidth_limit_enabled(self):
        """
        Checks if the bandwidth limit is enabled for the current subscription plan.
        The limit could either be 0, which in this case means unlimited, or a number
        which represents the upper limit in GBs.

        Returns:
            bool: True if the bandwidth has a limit, False otherwise.
        """

        if self.is_network_subscription():
            return False

        limits = self._get_settings_for("limits")
        subscription_limit = limits.get("bandwidth_limit", 0)

        return subscription_limit > 0

    def _get_settings_for(self, settings_key):
        """
        Simple function to retrieve the settings for a given key from instance settings
        """

        settings = self.get_settings()
        subscription_level = self.current_sub_level()

        return settings.get(subscription_level, {}).get(settings_key, {})


def check_user_management_enabled():
    """Refuse the request when the current plan does not allow managing users."""
    if not flask.current_app.features.is_enabled(USER_MANAGEMENT):
        raise SuperdeskApiError.forbiddenError(
            message="User management is not available on this plan."
        )
