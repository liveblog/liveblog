"""
Sessions opened without credentials (support impersonation, partner login
links), shaped like the ones a password login creates.
"""

from superdesk import get_resource_service
from superdesk.utils import get_random_string

IDENTITY_FIELDS = (
    "_id",
    "username",
    "email",
    "display_name",
    "first_name",
    "last_name",
    "user_type",
    "role",
    "is_active",
    "is_enabled",
    "needs_activation",
    "tenant_id",
    "byline",
    "sign_off",
    "language",
    "picture_url",
    "_created",
    "_updated",
)


def create_session(user, **fields):
    """Store a session for `user` and return its auth document.

    `username` is stored like a password login does: disabling a user
    deletes its sessions by username.
    """
    session = {
        "user": user["_id"],
        "username": user["username"],
        "token": get_random_string(40),
        **fields,
    }
    auth_service = get_resource_service("auth")
    # AuthService.on_create authenticates credentials, which do not apply
    # here; on_created still sets the session-based preferences.
    auth_service.create([session])
    auth_service.on_created([session])
    return session


def session_response(session, user):
    """The `session` and `identity` the client stores, as after a login."""
    return {
        "session": {
            "_id": session["_id"],
            "token": session["token"],
            "user": session["user"],
            "_links": {
                "self": {
                    "href": "auth_db/{}".format(session["_id"]),
                    "title": "AuthResource",
                }
            },
        },
        "identity": {field: user.get(field) for field in IDENTITY_FIELDS},
    }
