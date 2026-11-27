"""
Microsoft SSO login for EAIP.

Adds "Sign in with Microsoft" alongside the existing email/password login.
Password login is untouched — this is additive.

Flow:
  1. Browser hits  GET /api/v1/auth/microsoft/login
     -> we build a Microsoft authorise URL and redirect the browser to it
  2. User signs in at Microsoft
  3. Microsoft redirects the browser back to
     GET /api/v1/auth/microsoft/callback?code=...&state=...
  4. We exchange the code for a token, read the user's identity,
     find-or-create the matching row in `users`, issue our own JWT,
     and redirect the browser to the frontend with the tokens.

New users are created with access_level L1 and department OTHERS.
An admin changes those afterwards in Admin -> Users.

BEFORE USING THIS FILE, VERIFY:
  - The User model field names in db/models.py match those used in
    _find_or_create_user() below. They are marked with  # VERIFY
  - create_access_token / create_refresh_token exist in auth.py with
    these signatures (they did at the time of writing).
"""

import secrets
import time
from typing import Annotated, Optional
from urllib.parse import urlencode

import httpx
import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db.database import get_db
from ...db.models import User, generate_uuid
from .auth import create_access_token, create_refresh_token

logger = structlog.get_logger()
router = APIRouter(prefix="/auth/microsoft", tags=["Auth - Microsoft SSO"])


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════════════════════

# Where Microsoft sends the browser back to. This exact string must be
# registered in the Entra app registration, character for character.
import os as _os  # EAIP_PUBLIC_API_URL / EAIP_FRONTEND_URL can be set in .env (server address)
REDIRECT_URI = _os.getenv("EAIP_PUBLIC_API_URL", "https://localhost:8000").rstrip("/") + "/api/v1/auth/microsoft/callback"

# Where we send the browser once we have issued our own tokens.
FRONTEND_URL = _os.getenv("EAIP_FRONTEND_URL", "https://localhost:4554").rstrip("/")

# Defaults for a user who signs in with Microsoft but has no row yet.
DEFAULT_DEPARTMENT = "OTHERS"
DEFAULT_ACCESS_LEVEL = "L1"
DEFAULT_ROLE_TITLE = "User"
DEFAULT_ROLE_LEVEL = 1

# Delegated Graph scopes. openid/profile/email give us the identity;
# User.Read lets us read the signed-in user's display name.
SCOPES = "openid profile email User.Read"

# state values we have issued, so a callback cannot be forged.
# In-memory is fine for a single process; move to Redis if you run more
# than one worker.
_PENDING_STATES: dict[str, float] = {}
_STATE_TTL_SECONDS = 600


def _issue_state() -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    # opportunistic cleanup of expired states
    for k, ts in list(_PENDING_STATES.items()):
        if now - ts > _STATE_TTL_SECONDS:
            _PENDING_STATES.pop(k, None)
    _PENDING_STATES[token] = now
    return token


def _consume_state(token: str) -> bool:
    issued = _PENDING_STATES.pop(token, None)
    if issued is None:
        return False
    return (time.time() - issued) <= _STATE_TTL_SECONDS


def _sso_settings() -> tuple[str, str, str]:
    """Return (tenant_id, client_id, client_secret) or raise."""
    s = get_settings()
    tenant = getattr(s, "sso_tenant_id", None)
    client = getattr(s, "sso_client_id", None)
    secret = getattr(s, "sso_client_secret", None)
    if not (tenant and client and secret):
        raise HTTPException(
            status_code=503,
            detail="Microsoft SSO is not configured. Set SSO_TENANT_ID, "
                   "SSO_CLIENT_ID and SSO_CLIENT_SECRET in .env",
        )
    return tenant, client, secret


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 1 — send the browser to Microsoft
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/login")
async def microsoft_login():
    """Redirect the browser to the Microsoft sign-in page."""
    tenant_id, client_id, _ = _sso_settings()

    state = _issue_state()
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "response_mode": "query",
        "scope": SCOPES,
        "state": state,
    }
    auth_url = (
        f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/authorize"
        f"?{urlencode(params)}"
    )
    logger.info("sso_login_started", tenant=tenant_id)
    return RedirectResponse(url=auth_url)


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 2 — Microsoft sends the browser back here
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/callback")
async def microsoft_callback(
    db: Annotated[Session, Depends(get_db)],
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    error_description: Optional[str] = Query(default=None),
):
    """Exchange the code for a token, sign the user in, hand back our JWTs."""
    if error:
        logger.error("sso_callback_error", error=error, description=error_description)
        return RedirectResponse(url=f"{FRONTEND_URL}/login?sso_error={error}")

    if not code or not state:
        return RedirectResponse(url=f"{FRONTEND_URL}/login?sso_error=missing_code")

    if not _consume_state(state):
        # Either forged, replayed, or the server restarted between steps.
        logger.warning("sso_state_rejected")
        return RedirectResponse(url=f"{FRONTEND_URL}/login?sso_error=invalid_state")

    tenant_id, client_id, client_secret = _sso_settings()

    try:
        # ── exchange the code for an access token ────────────────────────────
        token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
        form = {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
            "scope": SCOPES,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            token_resp = await client.post(token_url, data=form)
            token_resp.raise_for_status()
            tokens = token_resp.json()

            # ── read who just signed in ──────────────────────────────────────
            me_resp = await client.get(
                "https://graph.microsoft.com/v1.0/me",
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )
            me_resp.raise_for_status()
            me = me_resp.json()

    except httpx.HTTPStatusError as e:
        logger.error("sso_token_exchange_failed",
                     status=e.response.status_code,
                     body=e.response.text[:400])
        return RedirectResponse(url=f"{FRONTEND_URL}/login?sso_error=token_exchange_failed")
    except Exception as e:
        logger.error("sso_callback_unexpected", error=str(e))
        return RedirectResponse(url=f"{FRONTEND_URL}/login?sso_error=unexpected")

    email = (me.get("mail") or me.get("userPrincipalName") or "").strip().lower()
    display_name = me.get("displayName") or email.split("@")[0]

    if not email:
        logger.error("sso_no_email_in_profile", profile_keys=list(me.keys()))
        return RedirectResponse(url=f"{FRONTEND_URL}/login?sso_error=no_email")

    user = _find_or_create_user(db, email=email, name=display_name)

    if not user:
        return RedirectResponse(url=f"{FRONTEND_URL}/login?sso_error=user_creation_failed")

    # VERIFY: field name for the active flag on your User model
    if hasattr(user, "is_active") and not user.is_active:
        logger.warning("sso_inactive_user_blocked", email=email)
        return RedirectResponse(url=f"{FRONTEND_URL}/login?sso_error=account_inactive")

    access = create_access_token(user)
    refresh = create_refresh_token(user)

    logger.info("sso_login_success", email=email, user_id=user.id)

    # Hand the tokens to the frontend. The frontend reads them from the query
    # string, stores them the same way it stores tokens from password login,
    # then clears them from the URL.
    qs = urlencode({"access_token": access, "refresh_token": refresh})
    return RedirectResponse(url=f"{FRONTEND_URL}/login?{qs}")


# ═══════════════════════════════════════════════════════════════════════════════
# USER LOOKUP / CREATION
# ═══════════════════════════════════════════════════════════════════════════════


def _find_or_create_user(db: Session, email: str, name: str) -> Optional[User]:
    """
    Match the Microsoft account to a row in `users` by email.

    If none exists, create one with the safe defaults — L1 and OTHERS —
    so a new sign-in can see almost nothing until an admin raises them.
    """
    existing = db.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if existing:
        return existing

    # Case-insensitive retry: stored emails may differ in case.
    existing = db.execute(
        select(User).where(User.email.ilike(email))
    ).scalar_one_or_none()
    if existing:
        return existing

    try:
        user = User(
            # VERIFY every field name below against db/models.py
            id=generate_uuid(),
            email=email,
            name=name,
            hashed_password="!sso-no-password",  # SSO user: unusable placeholder
            department=DEFAULT_DEPARTMENT,
            role_title=DEFAULT_ROLE_TITLE,
            role_level=DEFAULT_ROLE_LEVEL,
            access_level=DEFAULT_ACCESS_LEVEL,
            is_active=True,
            is_super_admin=False,
            is_dept_admin=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        logger.info("sso_user_created",
                    email=email,
                    department=DEFAULT_DEPARTMENT,
                    access_level=DEFAULT_ACCESS_LEVEL)
        return user
    except Exception as e:
        db.rollback()
        logger.error("sso_user_creation_failed", email=email, error=str(e))
        return None
