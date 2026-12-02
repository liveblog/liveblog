"""Group structure of composite documents (posts).

A composite has a root group whose refs name the other groups by id (`idRef`),
and those groups hold refs to items (`residRef`).
"""
from collections import Counter

from superdesk.errors import SuperdeskApiError
from superdesk.metadata.packages import (
    GROUP_ID,
    GROUPS,
    ID_REF,
    MAIN_GROUP,
    MAIN_ROLE,
    REFS,
    RESIDREF,
    ROLE,
    ROOT_GROUP,
    ROOT_ROLE,
)


def create_root_group(doc):
    """Give `doc` an empty root and main group when it has no groups."""
    if len(doc.get(GROUPS, [])):
        return
    doc[GROUPS] = [
        {GROUP_ID: ROOT_GROUP, ROLE: ROOT_ROLE, REFS: [{ID_REF: MAIN_GROUP}]},
        {GROUP_ID: MAIN_GROUP, ROLE: MAIN_ROLE, REFS: []},
    ]


def check_root_group(groups):
    """Refuse groups without ids, without exactly one root group, or not all referenced by it."""
    if any(group for group in groups if not group.get(GROUP_ID)):
        raise SuperdeskApiError.forbiddenError(message="Group is missing id.")

    root_groups = [group for group in groups if group.get(GROUP_ID) == ROOT_GROUP]
    if len(root_groups) == 0:
        raise SuperdeskApiError.forbiddenError(message="Root group is missing.")
    if len(root_groups) > 1:
        raise SuperdeskApiError.forbiddenError(
            message="Only one root group is allowed."
        )

    rest = [
        group.get(GROUP_ID) for group in groups if group.get(GROUP_ID) != ROOT_GROUP
    ]
    refs = [
        ref.get(ID_REF)
        for group in groups
        for ref in group.get(REFS, [])
        if ref.get(ID_REF)
    ]

    repeated = [group_id for group_id, count in Counter(rest).items() if count > 1]
    if repeated:
        raise SuperdeskApiError.forbiddenError(
            message="{} group is added multiple times.".format(repeated[0])
        )
    if len(rest) != len(refs):
        raise SuperdeskApiError.forbiddenError(
            message="The number of groups and of referenced groups in the root group do not match."
        )
    if len(set(rest).intersection(refs)) != len(refs):
        raise SuperdeskApiError.forbiddenError(
            message="Not all groups are referenced in the root group."
        )


def check_for_duplicates(package_id, refs):
    """Refuse refs that point at the package itself or at the same item twice."""
    counter = Counter()
    for item_id in (ref[RESIDREF] for ref in refs if ref.get(RESIDREF)):
        if item_id == package_id:
            raise SuperdeskApiError.forbiddenError(
                message="Trying to self reference as an association."
            )
        counter[item_id] += 1

    if any(count > 1 for count in counter.values()):
        raise SuperdeskApiError.forbiddenError(
            message="Content associated multiple times"
        )
