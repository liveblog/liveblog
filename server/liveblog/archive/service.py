"""Base service for the posts and items stored in the `archive` collection."""
from superdesk.metadata.item import GUID_NEWSML
from superdesk.metadata.utils import generate_guid
from superdesk.services import BaseService
from superdesk.utc import utcnow

from liveblog.common import get_user, update_dates_for

# Search hits carry `_type`, and documents copied from other Superdesk resources
# can carry `desk` or `archived`. None of them belong in a stored post or item.
UNWANTED_FIELDS = ("_type", "desk", "archived")


def remove_unwanted(doc):
    for field in UNWANTED_FIELDS:
        doc.pop(field, None)


class ArchiveContentService(BaseService):
    """Stamps the identity and authorship fields of posts and items.

    `_id` is the `guid` (`urn:newsml:<SERVER_DOMAIN>:<timestamp>:<uuid>` unless
    the caller sends one), so ids are strings, not ObjectIds.
    """

    def on_create(self, docs):
        user = get_user()
        for doc in docs:
            update_dates_for(doc)
            doc["original_creator"] = str(
                user.get("_id", doc.get("original_creator", ""))
            )
            if not doc.get("guid"):
                doc["guid"] = generate_guid(type=GUID_NEWSML)
            doc.setdefault("_id", doc["guid"])
            doc["version_creator"] = doc["original_creator"]
            remove_unwanted(doc)
        super().on_create(docs)

    def on_update(self, updates, original):
        user = get_user()
        remove_unwanted(updates)
        updates.setdefault("original_creator", original.get("original_creator"))
        updates["versioncreated"] = utcnow()
        updates["version_creator"] = str(user.get("_id")) if user else None
        super().on_update(updates, original)
