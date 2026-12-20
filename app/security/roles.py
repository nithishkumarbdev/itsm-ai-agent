"""Roles and what each may do. Deliberately tiny: two roles, four permissions.

admin    everything an operator can do, plus managing the knowledge base
operator view and work tickets: create, process, change status, run operator tools; read the knowledge base

Users are created and managed by an administrator with `python -m scripts.manage_users`.
"""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"


class Permission(StrEnum):
    VIEW = "view"                        # read tickets, events, the knowledge base, the evaluation report
    WORK_TICKETS = "work_tickets"        # create tickets, process them, change status, run operator tools
    MANAGE_KNOWLEDGE = "manage_knowledge"  # create, change, deactivate knowledge-base documents
    MANAGE_USERS = "manage_users"        # reserved for the user-management CLI; there is no HTTP endpoint


_GRANTS: dict[Role, frozenset[Permission]] = {
    Role.OPERATOR: frozenset({Permission.VIEW, Permission.WORK_TICKETS}),
    Role.ADMIN: frozenset(Permission),
}


def allowed(role: str, permission: Permission) -> bool:
    """False for an unknown role: anything unexpected is denied."""
    try:
        return permission in _GRANTS[Role(role)]
    except (KeyError, ValueError):
        return False
