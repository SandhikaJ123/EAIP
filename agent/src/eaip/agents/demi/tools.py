"""
Demi's tools.

Read tools run immediately. Send tools never send directly: they are turned
into a *pending action* that the user must approve in the UI (Send/Cancel).
All Graph calls run with the user's own delegated token.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from ...services.m365 import GraphClient, GraphError, M365NotConnected, get_access_token

MAX_MESSAGE_CHARS = 4000


class ToolError(Exception):
    """A tool failed in a way the model should be told about."""


def _strict(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


TOOL_DEFS: list[dict] = [
    _strict(
        "find_person",
        "Search the organisation's Microsoft 365 directory for a person by name or email. "
        "Returns matching people with their id, name, email, job title and department. "
        "Always call this before messaging someone, and use the exact id it returns.",
        {"query": {"type": "string", "description": "Name, part of a name, or email address."}},
        ["query"],
    ),
    _strict(
        "list_my_teams",
        "List the Microsoft Teams teams the user is a member of (id and name).",
        {},
        [],
    ),
    _strict(
        "list_team_channels",
        "List the channels in one of the user's teams (id and name). Use a team id from list_my_teams.",
        {"team_id": {"type": "string", "description": "Team id from list_my_teams."}},
        ["team_id"],
    ),
    _strict(
        "send_teams_message",
        "Send a 1:1 Microsoft Teams chat message to a person, as the user. The user is shown a "
        "preview and must click Send before anything is delivered; the result tells you whether "
        "it was sent or cancelled. recipient_user_id must be an id returned by find_person.",
        {
            "recipient_user_id": {"type": "string", "description": "Directory id from find_person."},
            "message": {"type": "string", "description": "The exact message text to send."},
        },
        ["recipient_user_id", "message"],
    ),
    _strict(
        "post_channel_message",
        "Post a message in a Microsoft Teams channel, as the user. The user is shown a preview "
        "and must click Send first. Use ids from list_my_teams and list_team_channels.",
        {
            "team_id": {"type": "string"},
            "channel_id": {"type": "string"},
            "message": {"type": "string", "description": "The exact message text to post."},
        },
        ["team_id", "channel_id", "message"],
    ),
]

CONFIRM_TOOLS = {"send_teams_message", "post_channel_message"}


async def _graph(db: Session, user_id: str) -> tuple[GraphClient, Any]:
    try:
        token, conn = await get_access_token(db, user_id)
    except M365NotConnected as e:
        raise ToolError(f"{e} Ask the user to click 'Connect Microsoft 365' on the Demi page.")
    return GraphClient(token), conn


def _person(u: dict) -> dict:
    return {
        "id": u.get("id"),
        "name": u.get("displayName"),
        "email": u.get("mail") or u.get("userPrincipalName"),
        "job_title": u.get("jobTitle"),
        "department": u.get("department"),
    }


def _check_message(message: str) -> str:
    message = (message or "").strip()
    if not message:
        raise ToolError("The message is empty. Ask the user what to send.")
    if len(message) > MAX_MESSAGE_CHARS:
        raise ToolError(f"The message is longer than {MAX_MESSAGE_CHARS} characters. Shorten it.")
    return message


# ─── read tools ──────────────────────────────────────────────────────────────

async def run_read_tool(db: Session, user_id: str, name: str, args: dict) -> str:
    graph, _ = await _graph(db, user_id)
    try:
        if name == "find_person":
            people = [_person(u) for u in await graph.search_users(args["query"])]
            if not people:
                return f"No one in the directory matches '{args['query']}'."
            return json.dumps({"people": people})
        if name == "list_my_teams":
            teams = [{"id": t["id"], "name": t.get("displayName")} for t in await graph.joined_teams()]
            return json.dumps({"teams": teams}) if teams else "The user is not a member of any team."
        if name == "list_team_channels":
            chans = [{"id": c["id"], "name": c.get("displayName")} for c in await graph.team_channels(args["team_id"])]
            return json.dumps({"channels": chans})
    except GraphError as e:
        raise ToolError(e.user_message())
    raise ToolError(f"Unknown tool {name}.")


# ─── send tools: prepare (validate + resolve names for the preview) ─────────

async def prepare_action(db: Session, user_id: str, name: str, args: dict) -> dict:
    """Validate a send request and build the preview the user confirms."""
    graph, conn = await _graph(db, user_id)
    message = _check_message(args.get("message", ""))
    try:
        if name == "send_teams_message":
            target = _person(await graph.get_user(args["recipient_user_id"]))
            if target["id"] and conn.ms_user_id and target["id"] == conn.ms_user_id:
                raise ToolError("That is the user themself. Ask who the message is for.")
            return {"type": "teams_chat", "recipient": target, "message": message}
        if name == "post_channel_message":
            team = await graph.get_team(args["team_id"])
            chan = await graph.get_channel(args["team_id"], args["channel_id"])
            return {
                "type": "teams_channel",
                "team": {"id": team["id"], "name": team.get("displayName")},
                "channel": {"id": chan["id"], "name": chan.get("displayName")},
                "message": message,
            }
    except GraphError as e:
        raise ToolError(e.user_message())
    raise ToolError(f"Unknown tool {name}.")


async def execute_action(db: Session, user_id: str, action: dict) -> str:
    """Actually send. Only called after the user clicked Send."""
    graph, conn = await _graph(db, user_id)
    try:
        if action["type"] == "teams_chat":
            if not conn.ms_user_id:
                conn.ms_user_id = (await graph.me())["id"]
                db.commit()
            chat_id = await graph.get_or_create_one_on_one_chat(conn.ms_user_id, action["recipient"]["id"])
            await graph.send_chat_message(chat_id, action["message"])
            return f"Sent to {action['recipient']['name']} on Teams."
        if action["type"] == "teams_channel":
            await graph.post_channel_message(action["team"]["id"], action["channel"]["id"], action["message"])
            return f"Posted in {action['team']['name']} > {action['channel']['name']}."
    except GraphError as e:
        raise ToolError(e.user_message())
    raise ToolError("Unknown action type.")
