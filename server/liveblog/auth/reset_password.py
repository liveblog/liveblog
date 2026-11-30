import logging

import superdesk
from apps.auth.db.reset_password import ResetPasswordService
from superdesk.errors import SuperdeskApiError

from liveblog.billing.service import is_partner_billed
from liveblog.utils.hooks import trigger_hooks, events, build_hook_data

logger = logging.getLogger(__name__)


class LiveBlogResetPasswordService(ResetPasswordService):
    """Overrides default Superdesk Reset Password Service in
    order to be able to trigger hooks when user has activated account"""

    def reset_password(self, doc):
        key = doc.get("token")
        users_service = superdesk.get_resource_service("users")
        reset_request = self.check_if_valid_token(key)
        user = users_service.find_one(req=None, _id=reset_request["user"])

        # let's store the activation status before completing request
        awaiting_activation = users_service.user_is_waiting_activation(user)

        # now run default logic on password reset
        response = super().reset_password(doc)

        # then reload user and check if it's been activated. Then trigger hook
        user = users_service.find_one(req=None, _id=reset_request["user"])
        now_active = not users_service.user_is_waiting_activation(user)

        if awaiting_activation and now_active:
            hook_data = build_hook_data(events.USER_ACTIVATION, email=user["email"])
            trigger_hooks(hook_data)

        return response

    def initialize_reset_password(self, doc, email):
        # Partner-provisioned accounts log in only through the partner's login
        # link. Refused with the core's unknown-email answer so the response
        # does not tell such an account exists.
        user = superdesk.get_resource_service("users").find_one(req=None, email=email)
        tenant_id = user.get("tenant_id") if user else None
        if tenant_id:
            tenant = superdesk.get_resource_service("tenants").find_one(
                req=None, _id=tenant_id
            )
            if is_partner_billed(tenant):
                logger.warning("Password reset refused for a partner-provisioned user")
                raise SuperdeskApiError.badRequestError("Invalid email")

        return super().initialize_reset_password(doc, email)
