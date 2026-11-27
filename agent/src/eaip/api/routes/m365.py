"""
Microsoft 365 connection for Demi.

  GET    /api/v1/m365/status      -> is this user connected?
  GET    /api/v1/m365/connect     -> {auth_url}; the frontend sends the browser there
  GET    /api/v1/m365/callback    -> Microsoft redirects here; we store the tokens
  DELETE /api/v1/m365/disconnect  -> forget the user's tokens

The callback URL must be registered on the Entra app:
  <EAIP_PUBLIC_API_URL>/api/v1/m365/callback
"""

import os
import secrets
import time
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...services.m365 import (
    GraphClient,
    GraphError,
    M365NotConnected,
    build_authorize_url,
    delete_connection,
    exchange_code,
    get_connection,
    save_connection,
)
from .auth import UserContext, get_current_user

logger = structlog.get_logger()
router = APIRouter(prefix="/m365", tags=["Microsoft 365"])

PUBLIC_API_URL = os.getenv("EAIP_PUBLIC_API_URL", "https://localhost:8000").rstrip("/")
FRONTEND_URL = os.getenv("EAIP_FRONTEND_URL", "https://localhost:4554").rstrip("/")
REDIRECT_URI = f"{PUBLIC_API_URL}/api/v1/m365/callback"

# state -> (user_id, issued_at). In-memory: fine for one API process.
_PENDING: dict[str, tuple[str, float]] = {}
_STATE_TTL = 600


def _issue_state(user_id: str) -> str:
    now = time.time()
    for k, (_, ts) in list(_PENDING.items()):
        if now - ts > _STATE_TTL:
            _PENDING.pop(k, None)
    state = secrets.token_urlsafe(32)
    _PENDING[state] = (user_id, now)
    return state


def _consume_state(state: str) -> str | None:
    entry = _PENDING.pop(state, None)
    if not entry or time.time() - entry[1] > _STATE_TTL:
        return None
    return entry[0]


@router.get("/status")
async def m365_status(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    conn = get_connection(db, user.user_id)
    if not conn:
        return {"connected": False}
    return {
        "connected": True,
        "email": conn.ms_email,
        "display_name": conn.ms_display_name,
        "scopes": (conn.scopes or "").split(),
        "connected_at": conn.created_at.isoformat() if conn.created_at else None,
    }


@router.get("/connect")
async def m365_connect(user: Annotated[UserContext, Depends(get_current_user)]):
    try:
        url = build_authorize_url(REDIRECT_URI, _issue_state(user.user_id), login_hint=user.email)
    except M365NotConnected as e:
        raise HTTPException(status_code=503, detail=str(e))
    return {"auth_url": url}


@router.get("/callback")
async def m365_callback(
    db: Annotated[Session, Depends(get_db)],
    code: str | None = Query(None),
    state: str | None = Query(None),
    error: str | None = Query(None),
    error_description: str | None = Query(None),
):
    back = f"{FRONTEND_URL}/demi"
    if error:
        logger.warning("m365_connect_denied", error=error, description=(error_description or "")[:300])
        return RedirectResponse(f"{back}?m365_error={error}")
    user_id = _consume_state(state or "")
    if not user_id or not code:
        return RedirectResponse(f"{back}?m365_error=invalid_state")

    try:
        tokens = await exchange_code(code, REDIRECT_URI)
        profile = await GraphClient(tokens["access_token"]).me()
    except (M365NotConnected, GraphError, KeyError) as e:
        logger.error("m365_connect_failed", error=str(e)[:300])
        return RedirectResponse(f"{back}?m365_error=token_exchange_failed")

    save_connection(db, user_id, tokens, profile)
    logger.info("m365_connected", user_id=user_id, ms_user=profile.get("id"))
    return RedirectResponse(f"{back}?m365=connected")


@router.delete("/disconnect")
async def m365_disconnect(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    return {"disconnected": delete_connection(db, user.user_id)}
