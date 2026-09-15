"""
Teams Adaptive Card Builder

From AGENT.md §13 step 6:
- Build Adaptive Cards for Teams responses
- Include fact set, text, file download button, follow-up action buttons

Card types:
- Response card (query result)
- File card (downloadable file)
- Error card
- Link account card
"""

from typing import Optional

from botbuilder.schema import Attachment, CardAction

# ═══════════════════════════════════════════════════════════════════════════════
# ADAPTIVE CARD TEMPLATES
# ═══════════════════════════════════════════════════════════════════════════════


def build_response_card(
    content: str,
    sources: list[dict],
    followups: list[str],
    file_url: Optional[str] = None,
    file_format: Optional[str] = None,
) -> Attachment:
    """
    Build Adaptive Card for a query response.
    
    Structure:
    - Response text (TextBlock)
    - Sources (FactSet)
    - File download button (if file generated)
    - Follow-up suggestions (ActionSet)
    """
    body = []
    actions = []
    
    # Main response text
    body.append({
        "type": "TextBlock",
        "text": content,
        "wrap": True,
        "size": "Medium",
    })
    
    # Sources section
    if sources:
        body.append({
            "type": "TextBlock",
            "text": "Sources",
            "weight": "Bolder",
            "size": "Small",
            "spacing": "Medium",
        })
        
        facts = []
        for i, source in enumerate(sources[:5], 1):
            doc_name = source.get("doc_name", source.get("title", "Document"))
            section = source.get("section", "")
            confidence = source.get("confidence", 0)
            
            fact_value = f"{doc_name}"
            if section:
                fact_value += f" — {section}"
            fact_value += f" ({int(confidence * 100)}%)"
            
            facts.append({
                "title": f"[{i}]",
                "value": fact_value,
            })
        
        body.append({
            "type": "FactSet",
            "facts": facts,
        })
    
    # File download button
    if file_url:
        format_labels = {
            "excel": "📊 Download Excel",
            "pdf": "📄 Download PDF",
            "word": "📝 Download Word",
            "csv": "📋 Download CSV",
        }
        label = format_labels.get(file_format, "📁 Download File")
        
        actions.append({
            "type": "Action.OpenUrl",
            "title": label,
            "url": file_url,
        })
    
    # Follow-up suggestions
    if followups:
        body.append({
            "type": "TextBlock",
            "text": "Related questions",
            "weight": "Bolder",
            "size": "Small",
            "spacing": "Medium",
        })
        
        for followup in followups[:3]:
            actions.append({
                "type": "Action.Submit",
                "title": followup[:50],
                "data": {
                    "type": "followup",
                    "query": followup,
                },
            })
    
    # Build card
    card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
    }
    
    if actions:
        card["actions"] = actions
    
    return Attachment(
        content_type="application/vnd.microsoft.card.adaptive",
        content=card,
    )


def build_file_card(
    file_url: str,
    file_format: str,
    title: str,
    description: Optional[str] = None,
) -> Attachment:
    """
    Build Adaptive Card for a generated file.
    
    Used when file generation is the primary output.
    """
    format_icons = {
        "excel": "📊",
        "pdf": "📄",
        "word": "📝",
        "csv": "📋",
    }
    icon = format_icons.get(file_format, "📁")
    
    body = [
        {
            "type": "ColumnSet",
            "columns": [
                {
                    "type": "Column",
                    "width": "auto",
                    "items": [
                        {
                            "type": "TextBlock",
                            "text": icon,
                            "size": "ExtraLarge",
                        }
                    ],
                },
                {
                    "type": "Column",
                    "width": "stretch",
                    "items": [
                        {
                            "type": "TextBlock",
                            "text": title,
                            "weight": "Bolder",
                            "size": "Medium",
                        },
                        {
                            "type": "TextBlock",
                            "text": description or f"Your {file_format.upper()} file is ready",
                            "size": "Small",
                            "isSubtle": True,
                        },
                    ],
                },
            ],
        },
    ]
    
    card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
        "actions": [
            {
                "type": "Action.OpenUrl",
                "title": "Download",
                "url": file_url,
                "style": "positive",
            },
        ],
    }
    
    return Attachment(
        content_type="application/vnd.microsoft.card.adaptive",
        content=card,
    )


def build_error_card(
    error_message: str,
    error_code: Optional[str] = None,
) -> Attachment:
    """
    Build Adaptive Card for an error response.
    """
    body = [
        {
            "type": "ColumnSet",
            "columns": [
                {
                    "type": "Column",
                    "width": "auto",
                    "items": [
                        {
                            "type": "TextBlock",
                            "text": "⚠️",
                            "size": "ExtraLarge",
                        }
                    ],
                },
                {
                    "type": "Column",
                    "width": "stretch",
                    "items": [
                        {
                            "type": "TextBlock",
                            "text": "Something went wrong",
                            "weight": "Bolder",
                            "size": "Medium",
                        },
                        {
                            "type": "TextBlock",
                            "text": error_message,
                            "wrap": True,
                            "isSubtle": True,
                        },
                    ],
                },
            ],
        },
    ]
    
    if error_code:
        body.append({
            "type": "TextBlock",
            "text": f"Error code: {error_code}",
            "size": "Small",
            "isSubtle": True,
        })
    
    card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
        "actions": [
            {
                "type": "Action.Submit",
                "title": "Try again",
                "data": {"type": "retry"},
            },
        ],
    }
    
    return Attachment(
        content_type="application/vnd.microsoft.card.adaptive",
        content=card,
    )


def build_link_account_card() -> Attachment:
    """
    Build Adaptive Card for account linking prompt.
    
    Shown when Teams user is not linked to an EAIP account.
    """
    card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": [
            {
                "type": "TextBlock",
                "text": "🔗 Link Your Account",
                "weight": "Bolder",
                "size": "Large",
            },
            {
                "type": "TextBlock",
                "text": "To use EAIP in Teams, please link your account.",
                "wrap": True,
            },
            {
                "type": "TextBlock",
                "text": "Enter your EAIP email address:",
                "spacing": "Medium",
            },
            {
                "type": "Input.Text",
                "id": "email",
                "placeholder": "your.email@company.com",
            },
        ],
        "actions": [
            {
                "type": "Action.Submit",
                "title": "Link Account",
                "data": {"type": "link_account"},
                "style": "positive",
            },
        ],
    }
    
    return Attachment(
        content_type="application/vnd.microsoft.card.adaptive",
        content=card,
    )


def build_clarification_card(
    message: str,
    options: list[str],
) -> Attachment:
    """
    Build Adaptive Card for clarification request.
    
    Shows when intent confidence is low.
    """
    body = [
        {
            "type": "TextBlock",
            "text": "🤔 Can you clarify?",
            "weight": "Bolder",
            "size": "Medium",
        },
        {
            "type": "TextBlock",
            "text": message,
            "wrap": True,
        },
    ]
    
    actions = []
    for option in options[:4]:
        actions.append({
            "type": "Action.Submit",
            "title": option,
            "data": {
                "type": "clarification",
                "choice": option,
            },
        })
    
    card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
        "actions": actions,
    }
    
    return Attachment(
        content_type="application/vnd.microsoft.card.adaptive",
        content=card,
    )


def build_feedback_card(turn_id: str) -> Attachment:
    """
    Build Adaptive Card for feedback collection.
    
    Appended to responses when feedback is requested.
    """
    card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": [
            {
                "type": "TextBlock",
                "text": "Was this helpful?",
                "size": "Small",
            },
        ],
        "actions": [
            {
                "type": "Action.Submit",
                "title": "👍",
                "data": {"type": "feedback", "turn_id": turn_id, "rating": 1},
            },
            {
                "type": "Action.Submit",
                "title": "👎",
                "data": {"type": "feedback", "turn_id": turn_id, "rating": -1},
            },
        ],
    }
    
    return Attachment(
        content_type="application/vnd.microsoft.card.adaptive",
        content=card,
    )
