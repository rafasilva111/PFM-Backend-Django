"""
Free vs. premium resource limits, in one place (used by the group and shopping
serializers).
"""

from rest_framework import serializers

from apps.common.constants import (
    MAX_USER_NORMAL_GROUPS, MAX_USER_PREMIUM_GROUPS,
    MAX_USER_NORMAL_SHOPPING_LISTS, MAX_USER_PREMIUM_SHOPPING_LISTS,
    MAX_USER_NORMAL_SHOPPING_LISTS_GROUPS, MAX_USER_PREMIUM_SHOPPING_LISTS_GROUPS,
)

GROUPS = "groups"
SHOPPING_LISTS = "shopping_lists"
GROUP_SHOPPING_LISTS = "group_shopping_lists"

_LIMITS = {
    GROUPS: (MAX_USER_NORMAL_GROUPS, MAX_USER_PREMIUM_GROUPS),
    SHOPPING_LISTS: (MAX_USER_NORMAL_SHOPPING_LISTS, MAX_USER_PREMIUM_SHOPPING_LISTS),
    GROUP_SHOPPING_LISTS: (MAX_USER_NORMAL_SHOPPING_LISTS_GROUPS, MAX_USER_PREMIUM_SHOPPING_LISTS_GROUPS),
}


def quota_for(user, kind):
    normal, premium = _LIMITS[kind]
    return premium if user.type == user.UserType.PREMIUM else normal


def enforce_quota(user, kind, current_count, field="limit"):
    """Raise a ValidationError when ``current_count`` already reached the user's limit."""
    limit = quota_for(user, kind)
    if current_count >= limit:
        raise serializers.ValidationError({field: [f"Exceeded the maximum allowed {kind.replace('_', ' ')} ({limit})."]})
