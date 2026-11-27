"""Microsoft 365 (Graph) integration: per-user delegated tokens and Graph calls."""

from .graph_client import GraphClient, GraphError
from .token_store import (
    M365NotConnected,
    GRAPH_SCOPES,
    build_authorize_url,
    exchange_code,
    get_access_token,
    get_connection,
    save_connection,
    delete_connection,
)

__all__ = [
    "GraphClient",
    "GraphError",
    "M365NotConnected",
    "GRAPH_SCOPES",
    "build_authorize_url",
    "exchange_code",
    "get_access_token",
    "get_connection",
    "save_connection",
    "delete_connection",
]
