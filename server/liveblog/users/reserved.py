"""
Usernames reserved for accounts that partners provision.

Partner provisioning derives usernames from public account ids, so anyone
able to create a user could take one first and block that account. Users
with a reserved prefix are only created inside `allow_reserved_usernames()`.
"""

import contextlib
import contextvars

from superdesk.errors import SuperdeskApiError

AIRTIME_USERNAME_PREFIX = "airtime-"
RESERVED_USERNAME_PREFIXES = (AIRTIME_USERNAME_PREFIX,)

_reserved_allowed = contextvars.ContextVar("reserved_usernames_allowed", default=False)


@contextlib.contextmanager
def allow_reserved_usernames():
    token = _reserved_allowed.set(True)
    try:
        yield
    finally:
        _reserved_allowed.reset(token)


def check_username_not_reserved(username):
    if _reserved_allowed.get() or not isinstance(username, str):
        return
    if username.lower().startswith(RESERVED_USERNAME_PREFIXES):
        raise SuperdeskApiError.badRequestError(
            message="Usernames starting with '{}' are reserved".format(
                AIRTIME_USERNAME_PREFIX
            ),
            payload={"username": {"reserved": 1}},
        )


class ReservedUsernamesMixin:
    """Refuse reserved usernames on create and on rename, for users services."""

    def on_create(self, docs):
        for doc in docs:
            check_username_not_reserved(doc.get("username"))
        super().on_create(docs)

    def on_update(self, updates, original):
        if "username" in updates and updates["username"] != original.get("username"):
            check_username_not_reserved(updates.get("username"))
        super().on_update(updates, original)
