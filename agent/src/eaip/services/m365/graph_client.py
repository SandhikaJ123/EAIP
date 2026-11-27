"""
Minimal Microsoft Graph client for Demi (delegated, acts as the signed-in user).
"""

from __future__ import annotations

import asyncio
import html
from typing import Any, Optional

import httpx
import structlog

logger = structlog.get_logger()

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


class GraphError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message

    def user_message(self) -> str:
        if self.status == 403:
            return ("Microsoft 365 refused this action (missing permission). The Entra app "
                    "may need the Teams permissions granted, then reconnect Microsoft 365.")
        if self.status == 401:
            return "Microsoft 365 session expired. Please reconnect Microsoft 365."
        if self.status == 404:
            return "That person, team or channel was not found in Microsoft 365."
        return f"Microsoft 365 error: {self.message}"


def _text_to_html(text: str) -> str:
    """Teams renders HTML; escape user text and keep line breaks."""
    return html.escape(text).replace("\n", "<br>")


class GraphClient:
    def __init__(self, access_token: str, timeout: float = 30.0):
        self._headers = {"Authorization": f"Bearer {access_token}"}
        self._timeout = timeout

    async def _request(self, method: str, path: str, *, params: Optional[dict] = None,
                       json: Optional[dict] = None, headers: Optional[dict] = None) -> Any:
        url = path if path.startswith("http") else f"{GRAPH_BASE}{path}"
        hdrs = {**self._headers, **(headers or {})}
        for attempt in range(3):
            async with httpx.AsyncClient(timeout=self._timeout) as http:
                resp = await http.request(method, url, params=params, json=json, headers=hdrs)
            if (resp.status_code == 429 or resp.status_code >= 500) and attempt < 2:
                delay = min(float(resp.headers.get("Retry-After", 2 ** attempt)), 10.0)
                logger.info("graph_retry", status=resp.status_code, delay=delay, path=path)
                await asyncio.sleep(delay)
                continue
            break
        if resp.status_code >= 400:
            try:
                err = resp.json().get("error", {})
            except ValueError:
                err = {}
            logger.warning("graph_error", status=resp.status_code, path=path,
                           code=err.get("code"), message=str(err.get("message", ""))[:300])
            raise GraphError(resp.status_code, err.get("code", "error"), err.get("message", resp.text[:200]))
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    # ── people ──────────────────────────────────────────────────────────────
    async def me(self) -> dict:
        return await self._request("GET", "/me", params={"$select": "id,displayName,mail,userPrincipalName"})

    async def get_user(self, user_id: str) -> dict:
        return await self._request(
            "GET", f"/users/{user_id}",
            params={"$select": "id,displayName,mail,userPrincipalName,jobTitle,department"},
        )

    async def search_users(self, query: str, top: int = 6) -> list[dict]:
        """Search the directory by name or email."""
        q = query.replace('"', "").strip()
        if not q:
            return []
        data = await self._request(
            "GET", "/users",
            params={
                "$search": f'"displayName:{q}" OR "mail:{q}" OR "userPrincipalName:{q}"',
                "$select": "id,displayName,mail,userPrincipalName,jobTitle,department",
                "$top": str(top),
            },
            headers={"ConsistencyLevel": "eventual"},
        )
        return data.get("value", []) if data else []

    # ── teams & channels ────────────────────────────────────────────────────
    async def joined_teams(self) -> list[dict]:
        data = await self._request("GET", "/me/joinedTeams", params={"$select": "id,displayName,description"})
        return data.get("value", []) if data else []

    async def get_team(self, team_id: str) -> dict:
        return await self._request("GET", f"/teams/{team_id}", params={"$select": "id,displayName"})

    async def team_channels(self, team_id: str) -> list[dict]:
        data = await self._request(
            "GET", f"/teams/{team_id}/channels", params={"$select": "id,displayName,description,membershipType"}
        )
        return data.get("value", []) if data else []

    async def get_channel(self, team_id: str, channel_id: str) -> dict:
        return await self._request(
            "GET", f"/teams/{team_id}/channels/{channel_id}", params={"$select": "id,displayName"}
        )

    # ── sending ─────────────────────────────────────────────────────────────
    async def get_or_create_one_on_one_chat(self, my_user_id: str, other_user_id: str) -> str:
        """POST /chats for a oneOnOne chat returns the existing chat if there is one."""
        def member(uid: str) -> dict:
            return {
                "@odata.type": "#microsoft.graph.aadUserConversationMember",
                "roles": ["owner"],
                "user@odata.bind": f"{GRAPH_BASE}/users('{uid}')",
            }
        chat = await self._request("POST", "/chats", json={
            "chatType": "oneOnOne",
            "members": [member(my_user_id), member(other_user_id)],
        })
        return chat["id"]

    async def send_chat_message(self, chat_id: str, text: str) -> dict:
        return await self._request("POST", f"/chats/{chat_id}/messages", json={
            "body": {"contentType": "html", "content": _text_to_html(text)},
        })

    async def post_channel_message(self, team_id: str, channel_id: str, text: str) -> dict:
        return await self._request("POST", f"/teams/{team_id}/channels/{channel_id}/messages", json={
            "body": {"contentType": "html", "content": _text_to_html(text)},
        })
