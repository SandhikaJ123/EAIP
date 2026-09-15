"""
Streamlit Web Adapter

API client for the Streamlit frontend.
Streamlit is an API CONSUMER ONLY — no pipeline logic lives here.

Features:
- SSE streaming support (st.write_stream)
- Session management
- File download handling
- FAQ chips rendering
"""

import json
from typing import Any, AsyncGenerator, Generator

import httpx
import streamlit as st


class EAIPClient:
    """
    EAIP API client for Streamlit.
    
    Manages authentication, API calls, and SSE streaming.
    """

    def __init__(self, base_url: str = "http://localhost:8000"):
        self.base_url = base_url
        self._client: httpx.AsyncClient | None = None
        self._access_token: str | None = None
        self._refresh_token: str | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        """Get or create httpx client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(base_url=self.base_url, timeout=60.0)
        return self._client

    # ═══════════════════════════════════════════════════════════════════════════
    # AUTHENTICATION
    # ═══════════════════════════════════════════════════════════════════════════

    async def login(self, email: str, password: str) -> dict:
        """
        Login and store tokens.
        
        Returns user info on success.
        """
        response = await self.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        response.raise_for_status()
        data = response.json()

        self._access_token = data["access_token"]
        self._refresh_token = data["refresh_token"]

        # Store in session state
        st.session_state["access_token"] = self._access_token
        st.session_state["refresh_token"] = self._refresh_token

        return data

    async def refresh_token(self) -> bool:
        """Refresh access token using refresh token."""
        if not self._refresh_token:
            return False

        try:
            response = await self.client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": self._refresh_token},
            )
            response.raise_for_status()
            data = response.json()

            self._access_token = data["access_token"]
            self._refresh_token = data["refresh_token"]
            st.session_state["access_token"] = self._access_token
            st.session_state["refresh_token"] = self._refresh_token

            return True
        except Exception:
            return False

    def logout(self) -> None:
        """Clear authentication state."""
        self._access_token = None
        self._refresh_token = None
        st.session_state.pop("access_token", None)
        st.session_state.pop("refresh_token", None)

    @property
    def is_authenticated(self) -> bool:
        """Check if user is authenticated."""
        return bool(self._access_token or st.session_state.get("access_token"))

    def _get_headers(self) -> dict:
        """Get request headers with auth token."""
        token = self._access_token or st.session_state.get("access_token")
        headers = {"X-EAIP-Channel": "web"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    # ═══════════════════════════════════════════════════════════════════════════
    # CONVERSATIONS
    # ═══════════════════════════════════════════════════════════════════════════

    async def create_conversation(self, department: str, context_doc_id: str | None = None) -> dict:
        """Create a new conversation."""
        response = await self.client.post(
            "/api/v1/conversations",
            json={"department": department, "context_doc_id": context_doc_id},
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.json()["data"]

    async def list_conversations(
        self,
        page: int = 1,
        page_size: int = 20,
        pinned: bool | None = None,
        search: str | None = None,
    ) -> dict:
        """List user's conversations."""
        params = {"page": page, "page_size": page_size}
        if pinned is not None:
            params["pinned"] = pinned
        if search:
            params["search"] = search

        response = await self.client.get(
            "/api/v1/conversations",
            params=params,
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.json()

    async def get_conversation(self, conversation_id: str) -> dict:
        """Get full conversation with turns."""
        response = await self.client.get(
            f"/api/v1/conversations/{conversation_id}",
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.json()["data"]

    async def delete_conversation(self, conversation_id: str) -> None:
        """Delete a conversation."""
        response = await self.client.delete(
            f"/api/v1/conversations/{conversation_id}",
            headers=self._get_headers(),
        )
        response.raise_for_status()

    async def pin_conversation(self, conversation_id: str, pinned: bool) -> dict:
        """Pin or unpin a conversation."""
        response = await self.client.patch(
            f"/api/v1/conversations/{conversation_id}",
            json={"pinned": pinned},
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.json()["data"]

    async def share_conversation(self, conversation_id: str) -> dict:
        """
        Generate a 24-hour share link for conversation.
        
        Returns: {share_url: str, expires_at: str}
        """
        response = await self.client.post(
            f"/api/v1/conversations/{conversation_id}/share",
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.json()["data"]

    async def export_conversation_pdf(self, conversation_id: str) -> bytes:
        """
        Export conversation as PDF.
        
        Returns: PDF file bytes
        """
        response = await self.client.get(
            f"/api/v1/conversations/{conversation_id}/export",
            params={"format": "pdf"},
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.content

    # ═══════════════════════════════════════════════════════════════════════════
    # MESSAGES (SSE STREAMING)
    # ═══════════════════════════════════════════════════════════════════════════

    async def send_message_stream(
        self,
        conversation_id: str,
        content: str,
        output_format: str = "auto",
    ) -> AsyncGenerator[dict, None]:
        """
        Send message and yield SSE events.
        
        Use with st.write_stream for live token rendering.
        
        Yields events:
        - turn_start: {turn_id, intent, engine}
        - token: {text}
        - tool_call: {tool, args}
        - tool_result: {tool, result_preview}
        - file_ready: {file_url, format}
        - sources: {sources: [...]}
        - followups: {suggestions: [...]}
        - turn_end: {turn_id, cost_usd, latency_ms}
        - error: {code, message}
        """
        headers = self._get_headers()
        headers["Accept"] = "text/event-stream"

        async with httpx.AsyncClient(base_url=self.base_url, timeout=120.0) as client:
            async with client.stream(
                "POST",
                f"/api/v1/conversations/{conversation_id}/messages",
                json={
                    "content": content,
                    "output_format": output_format,
                    "stream": True,
                },
                headers=headers,
            ) as response:
                response.raise_for_status()

                buffer = ""
                async for chunk in response.aiter_text():
                    buffer += chunk

                    while "\n\n" in buffer:
                        event_str, buffer = buffer.split("\n\n", 1)
                        event = self._parse_sse_event(event_str)
                        if event:
                            yield event

    def _parse_sse_event(self, event_str: str) -> dict | None:
        """Parse SSE event string into dict."""
        event_type = None
        data = None

        for line in event_str.split("\n"):
            if line.startswith("event: "):
                event_type = line[7:]
            elif line.startswith("data: "):
                data = line[6:]

        if event_type and data:
            try:
                return {"event": event_type, "data": json.loads(data)}
            except json.JSONDecodeError:
                return {"event": event_type, "data": {"raw": data}}

        return None

    async def send_message(
        self,
        conversation_id: str,
        content: str,
        output_format: str = "auto",
    ) -> dict:
        """
        Send message (non-streaming).
        
        For Teams adapter compatibility.
        """
        response = await self.client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={
                "content": content,
                "output_format": output_format,
                "stream": False,
            },
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.json()["data"]

    async def submit_feedback(
        self,
        conversation_id: str,
        turn_id: str,
        feedback: int,
    ) -> None:
        """Submit feedback for a turn (1 or -1)."""
        response = await self.client.patch(
            f"/api/v1/conversations/{conversation_id}/messages/{turn_id}/feedback",
            json={"feedback": feedback},
            headers=self._get_headers(),
        )
        response.raise_for_status()

    # ═══════════════════════════════════════════════════════════════════════════
    # FILES
    # ═══════════════════════════════════════════════════════════════════════════

    async def download_file(self, file_url: str) -> bytes:
        """Download a generated file."""
        response = await self.client.get(
            file_url,
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.content

    # ═══════════════════════════════════════════════════════════════════════════
    # FAQ
    # ═══════════════════════════════════════════════════════════════════════════

    async def get_faq_chips(self, department: str, role_level: int) -> list[dict]:
        """Get FAQ chips for department and role."""
        response = await self.client.get(
            "/api/v1/faq",
            params={"department": department, "role_level": role_level},
            headers=self._get_headers(),
        )
        if response.status_code == 404:
            return []  # FAQ endpoint not yet implemented
        response.raise_for_status()
        return response.json()["data"]

    async def search_faq(
        self, department: str, role_level: int, search_term: str
    ) -> list[dict]:
        """Fuzzy search FAQ chips (⌘K command palette)."""
        response = await self.client.get(
            "/api/v1/faq/search",
            params={
                "department": department,
                "role_level": role_level,
                "q": search_term,
            },
            headers=self._get_headers(),
        )
        if response.status_code == 404:
            return []
        response.raise_for_status()
        return response.json()["data"]

    async def create_faq(
        self,
        dept: str,
        query_string: str,
        label: str,
        icon: str = "📋",
        role_level_min: int = 1,
    ) -> dict:
        """Create a new FAQ chip (admin only)."""
        response = await self.client.post(
            "/api/v1/admin/faq",
            json={
                "dept": dept,
                "query_string": query_string,
                "label": label,
                "icon": icon,
                "role_level_min": role_level_min,
            },
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.json()["data"]

    async def delete_faq(self, faq_id: str) -> None:
        """Delete a FAQ chip (admin only)."""
        response = await self.client.delete(
            f"/api/v1/admin/faq/{faq_id}",
            headers=self._get_headers(),
        )
        response.raise_for_status()

    async def list_admin_faqs(self, dept: str | None = None) -> list[dict]:
        """List all FAQs for admin management."""
        params = {"dept": dept} if dept else {}
        response = await self.client.get(
            "/api/v1/admin/faq",
            params=params,
            headers=self._get_headers(),
        )
        if response.status_code == 404:
            return []
        response.raise_for_status()
        return response.json()["data"]

    # ═══════════════════════════════════════════════════════════════════════════
    # DOCUMENTS
    # ═══════════════════════════════════════════════════════════════════════════

    async def list_documents(
        self,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
    ) -> dict:
        """List accessible documents."""
        params = {"page": page, "page_size": page_size}
        if search:
            params["search"] = search

        response = await self.client.get(
            "/api/v1/documents",
            params=params,
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.json()

    async def get_document(self, doc_id: str) -> dict:
        """Get document details."""
        response = await self.client.get(
            f"/api/v1/documents/{doc_id}",
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.json()["data"]

    async def upload_document(
        self,
        file: bytes,
        filename: str,
        title: str,
        description: str,
        permitted_departments: list[str],
    ) -> dict:
        """Upload a new document."""
        files = {"file": (filename, file)}
        data = {
            "title": title,
            "description": description,
            "permitted_departments": ",".join(permitted_departments),
        }

        response = await self.client.post(
            "/api/v1/documents",
            files=files,
            data=data,
            headers=self._get_headers(),
        )
        response.raise_for_status()
        return response.json()["data"]

    async def delete_document(self, doc_id: str) -> None:
        """Delete a document."""
        response = await self.client.delete(
            f"/api/v1/documents/{doc_id}",
            headers=self._get_headers(),
        )
        response.raise_for_status()

    # ═══════════════════════════════════════════════════════════════════════════
    # HEALTH
    # ═══════════════════════════════════════════════════════════════════════════

    async def health_check(self) -> dict:
        """Check API health status."""
        response = await self.client.get("/health")
        response.raise_for_status()
        return response.json()


# ═══════════════════════════════════════════════════════════════════════════════
# STREAMLIT HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def token_stream_generator(events: AsyncGenerator) -> Generator[str, None, None]:
    """
    Convert async SSE events to sync generator for st.write_stream.
    
    Yields only token text for streaming display.
    """
    import asyncio

    async def collect():
        async for event in events:
            if event.get("event") == "token":
                yield event["data"].get("text", "")

    # Run async generator in event loop
    loop = asyncio.new_event_loop()
    agen = collect()

    try:
        while True:
            try:
                text = loop.run_until_complete(agen.__anext__())
                yield text
            except StopAsyncIteration:
                break
    finally:
        loop.close()


def render_sources(sources: list[dict]) -> None:
    """Render source citations in Streamlit."""
    if not sources:
        return

    with st.expander("📚 Sources", expanded=False):
        for src in sources:
            confidence = src.get("confidence", 0)
            icon = "🟢" if confidence > 0.7 else "🟡" if confidence > 0.4 else "🔴"
            st.markdown(
                f"{icon} **{src.get('doc_name', 'Unknown')}** "
                f"({src.get('section', 'N/A')}) - {confidence:.0%}"
            )


def render_followup_chips(suggestions: list[str], callback) -> None:
    """Render follow-up suggestion chips."""
    if not suggestions:
        return

    cols = st.columns(len(suggestions))
    for i, suggestion in enumerate(suggestions):
        with cols[i]:
            if st.button(suggestion, key=f"followup_{i}"):
                callback(suggestion)


def render_download_button(file_url: str, format: str) -> None:
    """Render download button for generated files."""
    icon_map = {"xlsx": "📊", "pdf": "📄", "docx": "📝", "csv": "📈"}
    icon = icon_map.get(format, "📁")

    st.download_button(
        label=f"{icon} Download {format.upper()}",
        data=file_url,  # In real impl, fetch file content
        file_name=f"eaip_export.{format}",
        mime=f"application/{format}",
    )
