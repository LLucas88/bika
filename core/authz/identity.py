from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from fastapi import Request


@dataclass(frozen=True)
class VerifiedIdentity:
    user_id: UUID
    issuer: str
    subject: str
    mfa_verified: bool


class IdentityProvider(Protocol):
    def resolve_session(self, opaque_cookie: str) -> VerifiedIdentity:
        """Verify trusted issuer/session/expiry/revocation; never trust forwarded user IDs."""
        ...


def authenticated_identity(request: Request) -> VerifiedIdentity:
    from core.authz.oidc import resolve_session
    value = resolve_session(request)
    return VerifiedIdentity(UUID(value['user_id']), value['issuer'], value['subject'], value['mfa_verified'])
