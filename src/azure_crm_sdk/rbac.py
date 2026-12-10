"""Pre-filtering RBAC access control applied before building LLM context."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from enum import StrEnum
from typing import TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class Role(StrEnum):
    """Supported enterprise CRM roles."""

    ADMIN = "admin"
    REGIONAL_MANAGER = "regional_manager"
    ACCOUNT_EXEC = "account_exec"
    ANALYST = "analyst"


class UserPrincipal(BaseModel):
    """Authenticated caller identity with role and allowed CRM regions."""

    user_id: str = Field(..., min_length=1)
    role: Role
    allowed_regions: list[str] = Field(default_factory=list)


class RBACAccessDeniedError(PermissionError):
    """Raised when a principal requests access to an unauthorized region or resource."""


class RBACPolicy:
    """Enforces region and role boundaries before data enters the LLM prompt context."""

    @staticmethod
    def _normalized_regions(regions: Sequence[str]) -> set[str]:
        return {r.strip().upper() for r in regions if r.strip()}

    @classmethod
    def validate_region_access(
        cls,
        principal: UserPrincipal,
        requested_region: str | None,
    ) -> None:
        """Fail fast if a caller explicitly requests a region they are not authorized to access."""
        if principal.role == Role.ADMIN or "*" in principal.allowed_regions:
            return

        if not principal.allowed_regions:
            raise RBACAccessDeniedError(
                f"User '{principal.user_id}' has no authorized regions configured."
            )

        if requested_region is not None:
            allowed = cls._normalized_regions(principal.allowed_regions)
            if requested_region.strip().upper() not in allowed:
                raise RBACAccessDeniedError(
                    f"User '{principal.user_id}' (role={principal.role.value}) "
                    f"is not authorized to access region '{requested_region}'."
                )

    @classmethod
    def filter_records(
        cls,
        principal: UserPrincipal,
        records: Sequence[T],
        region_getter: Callable[[T], str] | None = None,
    ) -> list[T]:
        """Pre-filter CRM records by authorized regions before building LLM context."""
        if principal.role == Role.ADMIN or "*" in principal.allowed_regions:
            return list(records)

        allowed = cls._normalized_regions(principal.allowed_regions)
        if not allowed:
            return []

        getter = region_getter or (lambda rec: rec.region)
        return [rec for rec in records if str(getter(rec)).strip().upper() in allowed]
