"""
Per-user Microsoft 365 delegated tokens.

Uses the same Entra app registration as Microsoft SSO (SSO_TENANT_ID,
SSO_CLIENT_ID, SSO_CLIENT_SECRET). The user connects once ("Connect
Microsoft 365"), we keep their refresh token encrypted with Fernet, and
every Graph call runs as that user.

Required delegated Graph permissions on the Entra app (see GRAPH_SCOPES):
    User.Read, User.ReadBasic.All, Chat.Create, ChatMessage.Send,
    Team.ReadBasic.All, Channel.ReadBasic.All, ChannelMessage.Send,
    offline_access
The redirect URI  <EAIP_PUBLIC_API_URL>/api/v1/m365/callback  must also be
registered on the app (Web platform).
"""

from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlencode

import httpx
import structlog
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from ...config import settings
from ...db.models import M365Connection

logger = structlog.get_logger()

GRAPH_SCOPES = " ".join([
    "offline_access",
    "User.Read",
    "User.ReadBasic.All",
    "Chat.Create",
    "ChatMessage.Send",
    "Team.ReadBasic.All",
    "Channel.ReadBasic.All",
    "ChannelMessage.Send",
])


class M365NotConnected(Exception):
    """The user has not connected Microsoft 365, or the connection expired."""


# ─── encryption ──────────────────────────────────────────────────────────────

def _fernet() -> Fernet:
    key = settings.m365_token_encryption_key
    if not key:
        # Derive a stable key from the JWT secret so dev setups work out of the box.
        digest = hashlib.sha256(("eaip-m365:" + settings.jwt_secret_key).encode()).digest()
        key = base64.urlsafe_b64encode(digest).decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


def _encrypt(value: Optional[str]) -> Optional[str]:
    return _fernet().encrypt(value.encode()).decode() if value else None


def _decrypt(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        # Key changed since the token was stored - user must reconnect.
        logger.warning("m365_token_decrypt_failed")
        return None


# ─── OAuth helpers ───────────────────────────────────────────────────────────

def _app_credentials() -> tuple[str, str, str]:
    tenant, client, secret = settings.sso_tenant_id, settings.sso_client_id, settings.sso_client_secret
    if not (tenant and client and secret):
        raise M365NotConnected(
            "Microsoft 365 is not configured on this server. Set SSO_TENANT_ID, "
            "SSO_CLIENT_ID and SSO_CLIENT_SECRET in .env."
        )
    return tenant, client, secret


def _token_url(tenant: str) -> str:
    return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"


def build_authorize_url(redirect_uri: str, state: str, login_hint: Optional[str] = None) -> str:
    tenant, client, _ = _app_credentials()
    params = {
        "client_id": client,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "response_mode": "query",
        "scope": GRAPH_SCOPES,
        "state": state,
        "prompt": "select_account",
    }
    if login_hint:
        params["login_hint"] = login_hint
    return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize?{urlencode(params)}"


async def _token_request(form: dict) -> dict:
    tenant, client, secret = _app_credentials()
    form = {**form, "client_id": client, "client_secret": secret, "scope": GRAPH_SCOPES}
    async with httpx.AsyncClient(timeout=30) as http:
        resp = await http.post(_token_url(tenant), data=form)
    if resp.status_code != 200:
        try:
            err = resp.json()
        except ValueError:
            err = {"error": resp.text[:200]}
        logger.warning("m365_token_request_failed", status=resp.status_code,
                       error=err.get("error"), description=str(err.get("error_description", ""))[:300])
        raise M365NotConnected(f"Microsoft token request failed: {err.get('error', resp.status_code)}")
    return resp.json()


async def exchange_code(code: str, redirect_uri: str) -> dict:
    """Exchange an authorization code for tokens."""
    return await _token_request({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
    })


# ─── storage ─────────────────────────────────────────────────────────────────

def get_connection(db: Session, user_id: str) -> Optional[M365Connection]:
    return db.get(M365Connection, user_id)


def save_connection(db: Session, user_id: str, tokens: dict, profile: dict) -> M365Connection:
    conn = db.get(M365Connection, user_id) or M365Connection(user_id=user_id)
    conn.ms_user_id = profile.get("id")
    conn.ms_email = profile.get("mail") or profile.get("userPrincipalName")
    conn.ms_display_name = profile.get("displayName")
    conn.scopes = tokens.get("scope")
    conn.access_token_enc = _encrypt(tokens.get("access_token"))
    if tokens.get("refresh_token"):
        conn.refresh_token_enc = _encrypt(tokens["refresh_token"])
    conn.token_expires_at = datetime.utcnow() + timedelta(seconds=int(tokens.get("expires_in", 3600)))
    db.add(conn)
    db.commit()
    db.refresh(conn)
    return conn


def delete_connection(db: Session, user_id: str) -> bool:
    conn = db.get(M365Connection, user_id)
    if not conn:
        return False
    db.delete(conn)
    db.commit()
    return True


async def get_access_token(db: Session, user_id: str) -> tuple[str, M365Connection]:
    """Return a valid Graph access token for the user, refreshing if needed."""
    conn = db.get(M365Connection, user_id)
    if not conn:
        raise M365NotConnected("Microsoft 365 is not connected for this user.")

    access = _decrypt(conn.access_token_enc)
    if access and conn.token_expires_at and conn.token_expires_at > datetime.utcnow() + timedelta(minutes=5):
        return access, conn

    refresh = _decrypt(conn.refresh_token_enc)
    if not refresh:
        raise M365NotConnected("Microsoft 365 connection expired. Please reconnect.")

    tokens = await _token_request({"grant_type": "refresh_token", "refresh_token": refresh})
    conn.access_token_enc = _encrypt(tokens["access_token"])
    if tokens.get("refresh_token"):
        conn.refresh_token_enc = _encrypt(tokens["refresh_token"])
    conn.token_expires_at = datetime.utcnow() + timedelta(seconds=int(tokens.get("expires_in", 3600)))
    if tokens.get("scope"):
        conn.scopes = tokens["scope"]
    db.commit()
    return tokens["access_token"], conn
