"""Centralized role checks for Gawsia Public Library.

Django's is_superuser flag remains a compatibility fallback for the existing
superadmin during the role-group transition. Library staff access is based on
the explicit library groups, not the generic is_staff flag.
"""


def is_superadmin(user):
    if not user or not user.is_authenticated:
        return False
    return user.is_superuser or user.groups.filter(name="superadmin").exists()


def is_librarian(user):
    if not user or not user.is_authenticated or is_superadmin(user):
        return False
    return user.groups.filter(name="librarian").exists()


def is_library_staff(user):
    return is_superadmin(user) or is_librarian(user)


def library_role_label(user):
    if is_superadmin(user):
        return "Super administrator"
    if is_librarian(user):
        return "Librarian"
    return "Library member"
