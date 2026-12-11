from rest_framework.permissions import BasePermission


def role_required(*roles: str):
    """Permission class factory: role_required('moderator', 'admin')."""

    class HasRole(BasePermission):
        message = 'Your role does not allow this action.'

        def has_permission(self, request, view):
            user = request.user
            return bool(user and getattr(user, 'pk', None) and (user.role in roles or user.is_superuser))

    HasRole.__name__ = 'HasRole_' + '_'.join(roles)
    return HasRole


IsModerator = role_required('moderator', 'admin')
IsMethodist = role_required('methodist', 'admin')
IsStaffRole = role_required('moderator', 'methodist', 'admin')
