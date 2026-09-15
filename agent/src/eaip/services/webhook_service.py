"""
Webhook Delivery Service

From AGENT.md §6 B5:
- HMAC-SHA256 signed webhook delivery
- 3 retries with exponential backoff
- Event types: query_complete, file_ready, anomaly_detected

Webhook payloads are signed with user's webhook secret.
"""

import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Optional

import httpx
import structlog
from sqlalchemy.orm import Session
from tenacity import retry, stop_after_attempt, wait_exponential

from ..db.models import WebhookEndpoint

logger = structlog.get_logger()

# ═══════════════════════════════════════════════════════════════════════════════
# WEBHOOK EVENT TYPES
# ═══════════════════════════════════════════════════════════════════════════════

WEBHOOK_EVENT_TYPES = {
    "query_complete": "Fired when a query response is fully generated",
    "file_ready": "Fired when a file (Excel/PDF/Word) is generated",
    "anomaly_detected": "Fired when analytics detects an anomaly (>2σ)",
    "document_ingested": "Fired when a document is fully ingested",
    "document_expired": "Fired when a document reaches valid_until date",
    "scheduled_report_ready": "Fired when a scheduled report is generated",
}


# ═══════════════════════════════════════════════════════════════════════════════
# HMAC SIGNATURE
# ═══════════════════════════════════════════════════════════════════════════════


def generate_signature(payload: str, secret: str) -> str:
    """
    Generate HMAC-SHA256 signature for webhook payload.
    
    Signature format: sha256=<hex_digest>
    """
    signature = hmac.new(
        secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"sha256={signature}"


def verify_signature(payload: str, secret: str, signature: str) -> bool:
    """
    Verify HMAC-SHA256 signature from webhook payload.
    
    Used by external systems to verify webhook authenticity.
    """
    expected = generate_signature(payload, secret)
    return hmac.compare_digest(expected, signature)


# ═══════════════════════════════════════════════════════════════════════════════
# WEBHOOK DELIVERY
# ═══════════════════════════════════════════════════════════════════════════════


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    reraise=True,
)
async def _deliver_webhook_with_retry(
    url: str,
    payload: dict,
    signature: str,
) -> httpx.Response:
    """
    Deliver webhook with retry logic.
    
    3 attempts with exponential backoff: 2s, 4s, 8s
    """
    headers = {
        "Content-Type": "application/json",
        "X-EAIP-Signature": signature,
        "X-EAIP-Event-Timestamp": datetime.now(timezone.utc).isoformat(),
        "User-Agent": "EAIP-Webhook/1.0",
    }
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            url,
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        return response


async def deliver_webhook(
    endpoint: WebhookEndpoint,
    event_type: str,
    data: dict,
) -> bool:
    """
    Deliver a webhook to a registered endpoint.
    
    Args:
        endpoint: WebhookEndpoint from database
        event_type: One of WEBHOOK_EVENT_TYPES
        data: Event-specific payload data
        
    Returns:
        True if delivered successfully, False otherwise
    """
    log = logger.bind(
        webhook_id=endpoint.id,
        url=endpoint.url[:50],
        event_type=event_type,
    )
    
    # Check if endpoint is active and subscribed to this event
    if not endpoint.active:
        log.debug("webhook_inactive")
        return False
    
    if event_type not in endpoint.events:
        log.debug("webhook_not_subscribed", subscribed_events=endpoint.events)
        return False
    
    # Build payload
    payload = {
        "event": event_type,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": data,
    }
    payload_str = json.dumps(payload, sort_keys=True, default=str)
    
    # Sign payload
    signature = generate_signature(payload_str, endpoint.secret)
    
    try:
        response = await _deliver_webhook_with_retry(
            endpoint.url,
            payload,
            signature,
        )
        log.info(
            "webhook_delivered",
            status_code=response.status_code,
        )
        return True
    except httpx.HTTPStatusError as e:
        log.error(
            "webhook_delivery_failed",
            status_code=e.response.status_code,
            response_text=e.response.text[:200],
        )
        return False
    except Exception as e:
        log.error("webhook_delivery_error", error=str(e))
        return False


async def broadcast_event(
    db: Session,
    user_id: str,
    event_type: str,
    data: dict,
) -> int:
    """
    Broadcast an event to all active webhooks for a user.
    
    Returns the number of successful deliveries.
    """
    endpoints = db.query(WebhookEndpoint).filter(
        WebhookEndpoint.user_id == user_id,
        WebhookEndpoint.active == True,
    ).all()
    
    success_count = 0
    for endpoint in endpoints:
        if await deliver_webhook(endpoint, event_type, data):
            success_count += 1
    
    logger.info(
        "event_broadcast_complete",
        user_id=user_id,
        event_type=event_type,
        total_endpoints=len(endpoints),
        successful=success_count,
    )
    
    return success_count


# ═══════════════════════════════════════════════════════════════════════════════
# WEBHOOK CRUD
# ═══════════════════════════════════════════════════════════════════════════════


def create_webhook_endpoint(
    db: Session,
    user_id: str,
    url: str,
    secret: str,
    events: list[str],
) -> WebhookEndpoint:
    """
    Create a new webhook endpoint subscription.
    
    Args:
        db: Database session
        user_id: User creating the webhook
        url: Destination URL for webhook delivery
        secret: Secret for HMAC signing
        events: List of event types to subscribe to
        
    Returns:
        Created WebhookEndpoint
    """
    # Validate event types
    invalid_events = set(events) - set(WEBHOOK_EVENT_TYPES.keys())
    if invalid_events:
        raise ValueError(f"Invalid event types: {invalid_events}")
    
    endpoint = WebhookEndpoint(
        user_id=user_id,
        url=url,
        secret=secret,
        events=events,
        active=True,
    )
    db.add(endpoint)
    db.commit()
    db.refresh(endpoint)
    
    logger.info(
        "webhook_endpoint_created",
        webhook_id=endpoint.id,
        user_id=user_id,
        events=events,
    )
    
    return endpoint


def update_webhook_endpoint(
    db: Session,
    webhook_id: str,
    user_id: str,
    url: Optional[str] = None,
    events: Optional[list[str]] = None,
    active: Optional[bool] = None,
) -> Optional[WebhookEndpoint]:
    """
    Update a webhook endpoint.
    
    Only the owning user can update their webhooks.
    """
    endpoint = db.query(WebhookEndpoint).filter(
        WebhookEndpoint.id == webhook_id,
        WebhookEndpoint.user_id == user_id,
    ).first()
    
    if not endpoint:
        return None
    
    if url is not None:
        endpoint.url = url
    if events is not None:
        invalid_events = set(events) - set(WEBHOOK_EVENT_TYPES.keys())
        if invalid_events:
            raise ValueError(f"Invalid event types: {invalid_events}")
        endpoint.events = events
    if active is not None:
        endpoint.active = active
    
    db.commit()
    db.refresh(endpoint)
    
    logger.info(
        "webhook_endpoint_updated",
        webhook_id=webhook_id,
    )
    
    return endpoint


def delete_webhook_endpoint(
    db: Session,
    webhook_id: str,
    user_id: str,
) -> bool:
    """
    Delete a webhook endpoint.
    
    Returns True if deleted, False if not found.
    """
    endpoint = db.query(WebhookEndpoint).filter(
        WebhookEndpoint.id == webhook_id,
        WebhookEndpoint.user_id == user_id,
    ).first()
    
    if not endpoint:
        return False
    
    db.delete(endpoint)
    db.commit()
    
    logger.info(
        "webhook_endpoint_deleted",
        webhook_id=webhook_id,
    )
    
    return True


def list_webhook_endpoints(
    db: Session,
    user_id: str,
) -> list[WebhookEndpoint]:
    """List all webhook endpoints for a user."""
    return db.query(WebhookEndpoint).filter(
        WebhookEndpoint.user_id == user_id,
    ).all()


# ═══════════════════════════════════════════════════════════════════════════════
# EVENT HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


async def notify_query_complete(
    db: Session,
    user_id: str,
    conversation_id: str,
    turn_id: str,
    intent: str,
    output_format: str,
    cost_usd: float,
) -> int:
    """Notify webhooks that a query completed."""
    return await broadcast_event(
        db,
        user_id,
        "query_complete",
        {
            "conversation_id": conversation_id,
            "turn_id": turn_id,
            "intent": intent,
            "output_format": output_format,
            "cost_usd": cost_usd,
        },
    )


async def notify_file_ready(
    db: Session,
    user_id: str,
    file_url: str,
    file_format: str,
    conversation_id: str,
) -> int:
    """Notify webhooks that a file is ready for download."""
    return await broadcast_event(
        db,
        user_id,
        "file_ready",
        {
            "file_url": file_url,
            "format": file_format,
            "conversation_id": conversation_id,
        },
    )


async def notify_anomaly_detected(
    db: Session,
    user_id: str,
    metric: str,
    actual_value: float,
    expected_value: float,
    deviation_sigma: float,
) -> int:
    """Notify webhooks that an anomaly was detected."""
    return await broadcast_event(
        db,
        user_id,
        "anomaly_detected",
        {
            "metric": metric,
            "actual_value": actual_value,
            "expected_value": expected_value,
            "deviation_sigma": deviation_sigma,
        },
    )


async def notify_document_ingested(
    db: Session,
    user_id: str,
    doc_id: str,
    title: str,
    chunk_count: int,
) -> int:
    """Notify webhooks that a document was ingested."""
    return await broadcast_event(
        db,
        user_id,
        "document_ingested",
        {
            "doc_id": doc_id,
            "title": title,
            "chunk_count": chunk_count,
        },
    )

