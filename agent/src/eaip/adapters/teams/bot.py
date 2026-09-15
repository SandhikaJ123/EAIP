"""
Microsoft Teams Bot Adapter

From AGENT.md §13:
- Bot Framework activity handler
- Maps Teams user to EAIP user via channel_user_map
- Calls same POST /messages endpoint as web
- Returns Adaptive Card response

Only active when ENABLE_TEAMS_ADAPTER=true and Azure config provided.
"""

import json
from typing import Optional

import httpx
import structlog
from botbuilder.core import ActivityHandler, TurnContext
from botbuilder.schema import Activity, ActivityTypes, ChannelAccount

from core.config import settings

logger = structlog.get_logger()

# ═══════════════════════════════════════════════════════════════════════════════
# TEAMS BOT HANDLER
# ═══════════════════════════════════════════════════════════════════════════════


class EAIPTeamsBot(ActivityHandler):
    """
    Microsoft Teams bot for EAIP.
    
    Handles:
    - Message activities (user queries)
    - Member added events (welcome message)
    - Reactions (feedback)
    
    Flow from AGENT.md §13:
    1. Activity arrives from Bot Framework
    2. Extract Teams user AAD objectId
    3. Lookup eaip_user_id from channel_user_map
    4. If not linked, prompt to link account
    5. Call POST /messages with user's JWT context
    6. Convert response to Adaptive Card
    7. Return card to Teams
    """
    
    def __init__(self, api_base_url: str = "http://localhost:8000"):
        super().__init__()
        self.api_base_url = api_base_url
        self._http_client = httpx.AsyncClient(timeout=60.0)
    
    async def on_message_activity(self, turn_context: TurnContext) -> None:
        """Handle incoming message from Teams user."""
        log = logger.bind(
            channel="teams",
            activity_id=turn_context.activity.id,
        )
        
        # Extract Teams user info
        teams_user = turn_context.activity.from_property
        teams_user_id = teams_user.aad_object_id if teams_user else None
        
        if not teams_user_id:
            log.warning("teams_user_id_missing")
            await self._send_text_reply(
                turn_context,
                "Unable to identify your Teams account. Please try again."
            )
            return
        
        log = log.bind(teams_user_id=teams_user_id)
        
        # Get user query
        query = turn_context.activity.text
        if not query:
            return
        
        log.info("teams_message_received", query_preview=query[:50])
        
        # Check if user is linked
        eaip_user = await self._lookup_eaip_user(teams_user_id)
        
        if not eaip_user:
            # Prompt to link account
            await self._send_link_account_card(turn_context)
            return
        
        # Send typing indicator
        await turn_context.send_activity(Activity(type=ActivityTypes.typing))
        
        try:
            # Call EAIP API
            response = await self._call_eaip_api(
                eaip_user["user_id"],
                eaip_user.get("conversation_id"),
                query,
            )
            
            # Build and send Adaptive Card
            from adapters.teams.card_builder import build_response_card
            
            card = build_response_card(
                content=response.get("content", ""),
                sources=response.get("sources", []),
                followups=response.get("followups", []),
                file_url=response.get("file_url"),
                file_format=response.get("output_format"),
            )
            
            await turn_context.send_activity(
                Activity(
                    type=ActivityTypes.message,
                    attachments=[card],
                )
            )
            
            log.info(
                "teams_response_sent",
                intent=response.get("intent"),
                cost_usd=response.get("cost_usd"),
            )
            
        except Exception as e:
            log.error("teams_api_error", error=str(e))
            await self._send_text_reply(
                turn_context,
                "Sorry, I encountered an error processing your request. Please try again."
            )
    
    async def on_members_added_activity(
        self,
        members_added: list[ChannelAccount],
        turn_context: TurnContext,
    ) -> None:
        """Send welcome message when bot is added to a conversation."""
        for member in members_added:
            if member.id != turn_context.activity.recipient.id:
                welcome_text = (
                    "👋 Welcome to EAIP - Enterprise AI Intelligence Platform!\n\n"
                    "I can help you with:\n"
                    "• Document questions and summaries\n"
                    "• Financial analytics and reports\n"
                    "• Generate Excel, PDF, and Word files\n\n"
                    "To get started, please link your account by typing 'link account'."
                )
                await self._send_text_reply(turn_context, welcome_text)
    
    async def on_reactions_added(self, turn_context: TurnContext) -> None:
        """Handle reaction added (thumbs up/down for feedback)."""
        for reaction in turn_context.activity.reactions_added or []:
            # Map reactions to feedback
            feedback = None
            if reaction.type == "like":
                feedback = 1
            elif reaction.type == "dislike":
                feedback = -1
            
            if feedback is not None:
                logger.info(
                    "teams_feedback_received",
                    reaction=reaction.type,
                    feedback=feedback,
                )
                # TODO: Store feedback via API
    
    async def _lookup_eaip_user(self, teams_user_id: str) -> Optional[dict]:
        """
        Lookup EAIP user from Teams AAD objectId.
        
        Queries channel_user_map table via API.
        """
        try:
            response = await self._http_client.get(
                f"{self.api_base_url}/api/v1/auth/channel-user",
                params={
                    "channel": "teams",
                    "channel_user_id": teams_user_id,
                },
            )
            
            if response.status_code == 200:
                return response.json().get("data")
            elif response.status_code == 404:
                return None
            else:
                logger.warning(
                    "channel_user_lookup_failed",
                    status=response.status_code,
                )
                return None
                
        except Exception as e:
            logger.error("channel_user_lookup_error", error=str(e))
            return None
    
    async def _call_eaip_api(
        self,
        user_id: str,
        conversation_id: Optional[str],
        query: str,
    ) -> dict:
        """
        Call EAIP API to process query.
        
        Uses internal service-to-service auth.
        """
        # Create conversation if needed
        if not conversation_id:
            conv_response = await self._http_client.post(
                f"{self.api_base_url}/api/v1/conversations",
                headers={"X-EAIP-Internal-User-Id": user_id},
                json={"title": query[:50]},
            )
            conv_response.raise_for_status()
            conversation_id = conv_response.json()["data"]["id"]
        
        # Send message
        response = await self._http_client.post(
            f"{self.api_base_url}/api/v1/conversations/{conversation_id}/messages",
            headers={
                "X-EAIP-Internal-User-Id": user_id,
                "X-EAIP-Channel": "teams",
            },
            json={"content": query, "stream": False},
        )
        response.raise_for_status()
        
        return response.json()["data"]
    
    async def _send_text_reply(
        self,
        turn_context: TurnContext,
        text: str,
    ) -> None:
        """Send a plain text reply."""
        await turn_context.send_activity(
            Activity(type=ActivityTypes.message, text=text)
        )
    
    async def _send_link_account_card(
        self,
        turn_context: TurnContext,
    ) -> None:
        """Send account linking Adaptive Card."""
        from adapters.teams.card_builder import build_link_account_card
        
        card = build_link_account_card()
        await turn_context.send_activity(
            Activity(type=ActivityTypes.message, attachments=[card])
        )
    
    async def close(self) -> None:
        """Close HTTP client."""
        await self._http_client.aclose()


# ═══════════════════════════════════════════════════════════════════════════════
# BOT SERVICE SETUP
# ═══════════════════════════════════════════════════════════════════════════════


def create_bot() -> EAIPTeamsBot:
    """
    Create and configure the Teams bot.
    
    Only call this when ENABLE_TEAMS_ADAPTER=true.
    """
    if not settings.enable_teams_adapter:
        raise RuntimeError("Teams adapter is not enabled")
    
    return EAIPTeamsBot(api_base_url="http://localhost:8000")


def is_teams_enabled() -> bool:
    """Check if Teams adapter is enabled."""
    return settings.enable_teams_adapter
