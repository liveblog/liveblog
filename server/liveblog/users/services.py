import flask
from flask import current_app as app
from superdesk import get_resource_service
from superdesk.activity import add_activity, ACTIVITY_UPDATE
from superdesk.emails import send_user_status_changed_email
from superdesk.users.services import DBUsersService


class LiveBlogBaseUsersService(DBUsersService):
    """
    The superdesk-core users service without its newsroom hooks.

    Core recomputes which desk stages a new user can see and, when a user is
    deleted, unlocks the archive items that user held. Live Blog has no desks,
    stages or item locks, and the resources those hooks query are not registered.
    """

    def update_stage_visibility_for_user(self, user):
        pass

    def on_deleted(self, doc):
        add_activity(
            ACTIVITY_UPDATE,
            "disabled user {{user}}",
            self.datasource,
            user=doc.get("display_name", doc.get("username")),
        )
        # A deleted user is only disabled: end their sessions and tell them.
        get_resource_service("auth").delete_action({"username": doc.get("username")})
        preferences = get_resource_service("preferences")
        if preferences.email_notification_is_enabled(user_id=doc["_id"]):
            send_user_status_changed_email([doc.get("email")], "disabled")
        get_resource_service("reset_user_password").remove_all_tokens_for_email(
            doc.get("email")
        )


class LiveBlogSystemUsersService(LiveBlogBaseUsersService):
    """
    Extends superdesk.users default app to add some additional functionality
    only concerning Live Blog, like hiding users' sensitive information for users
    that do not have enough permissions to do so.
    """

    def on_fetched(self, document):
        super().on_fetched(document)

        for doc in document["_items"]:
            self.__hide_sensitive_data(doc)

    def on_fetched_item(self, doc):
        super().on_fetched_item(doc)
        self.__hide_sensitive_data(doc)

    def __hide_sensitive_data(self, doc):
        """Set default fields for users"""

        if flask.g.user["_id"] == doc["_id"]:
            return

        if app.config["HIDE_USERS_SENSITIVE_DATA"]:
            doc["email"] = "hidden"
            doc["first_name"] = "hidden"
