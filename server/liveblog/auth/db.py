from flask import request
from flask import current_app as app

from superdesk.errors import SuperdeskApiError
from superdesk import get_resource_service

from apps.auth.db import DbAuthService
from apps.auth.errors import CredentialsAuthError

AGENT_MOBILE_ANDROID = "okhttp/"
AGENT_MODILE_IOS = "org.sourcefabric.LiveBlogReporter"


class AccessAuthService(DbAuthService):
    async def authenticate(self, credentials, ignore_expire=False):
        self._check_subscription_level()
        await self.disable_sd_desktop_notification(credentials)
        return await super().authenticate(credentials, ignore_expire)

    def _check_subscription_level(self):
        # get user agent information to detect if request comes from mobile app
        user_agent = request.user_agent.string
        is_mobile_agent = any(
            [(AGENT_MODILE_IOS in user_agent), (AGENT_MOBILE_ANDROID in user_agent)]
        )

        if not app.features.is_enabled("mobile_app") and is_mobile_agent:
            raise SuperdeskApiError.forbiddenError(
                message="Liveblog mobile can not access on this subscription"
            )

    async def disable_sd_desktop_notification(self, credentials):
        # The system users service has no tenant filtering, and authentication
        # runs before any tenant context exists.
        users_service = get_resource_service("users")
        user = await users_service.find_one_async(
            req=None, username=credentials.get("username")
        )
        if not user:
            raise CredentialsAuthError(credentials)
        user_updates = user
        user_preferences = user_updates.get("user_preferences")
        if user_preferences:
            desktop_notification = user_preferences.get("desktop:notification")
            if desktop_notification:
                enabled = desktop_notification.get("enabled")
                if enabled:
                    user_updates["user_preferences"]["desktop:notification"][
                        "enabled"
                    ] = False
        await users_service.system_update_async(user["_id"], user_updates, user)
