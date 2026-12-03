from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings


class AuthenticationError(PermissionError):
    pass


class AuthorizationError(PermissionError):
    pass


@dataclass(frozen=True)
class Principal:
    actor_id: str
    roles: frozenset[str]
    patient_ids: frozenset[str]

    def can_access_patient(self, patient_id: str) -> bool:
        return (
            "administrator" in self.roles
            or "*" in self.patient_ids
            or patient_id in self.patient_ids
        )


def authenticate_request(request) -> Principal:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise AuthenticationError("A Bearer token is required.")
    token = header.removeprefix("Bearer ").strip()
    record = settings.CAREPATH_DEMO_PRINCIPALS.get(token)
    if not record:
        raise AuthenticationError("The Bearer token is invalid.")
    return Principal(
        record["actor_id"], frozenset(record["roles"]), frozenset(record["patient_ids"])
    )


def require_patient_access(principal: Principal, patient_id: str) -> None:
    if not principal.can_access_patient(patient_id):
        raise AuthorizationError("This actor is not authorized for the requested patient.")


def require_role(principal: Principal, *roles: str) -> None:
    if not principal.roles.intersection(roles) and "administrator" not in principal.roles:
        raise AuthorizationError("This actor does not have the required role.")
