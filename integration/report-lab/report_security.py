"""Additional MFA boundary for the cloud report service."""
from fastapi import HTTPException


def verify_report_identity(identity, *, enforce_mfa: bool):
    if enforce_mfa and not identity.mfa_verified:
        raise HTTPException(403, 'mfa_required')
    return identity
