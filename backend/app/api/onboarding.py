from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..deps import AuthContext, get_container, require_admin_write
from ..schemas import (
    ChallengeRequest,
    CompleteOnboardingRequest,
    SendSmsRequest,
    VerifySmsRequest,
)

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])


@router.post("/challenge")
def create_challenge(
    payload: ChallengeRequest,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.onboarding.create_challenge(payload.phone, payload.account_id)


@router.post("/{session_id}/refresh")
def refresh_challenge(
    session_id: str,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.onboarding.refresh_challenge(session_id)


@router.post("/{session_id}/send-sms")
def send_sms(
    session_id: str,
    payload: SendSmsRequest,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.onboarding.send_sms(
        session_id,
        distance=payload.distance,
        track=payload.track,
        start_time=payload.start_time,
        end_time=payload.end_time,
    )


@router.post("/{session_id}/verify-sms")
def verify_sms(
    session_id: str,
    payload: VerifySmsRequest,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.onboarding.verify_sms(session_id, payload.code)


@router.post("/{session_id}/complete")
def complete_onboarding(
    session_id: str,
    payload: CompleteOnboardingRequest,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    return container.onboarding.complete(
        session_id,
        service_password=payload.service_password,
        note=payload.note,
    )


@router.delete("/{session_id}")
def cancel_onboarding(
    session_id: str,
    request: Request,
    _context: AuthContext = Depends(require_admin_write),
):
    container = get_container(request)
    container.onboarding.cancel(session_id)
    return {"cancelled": True}
