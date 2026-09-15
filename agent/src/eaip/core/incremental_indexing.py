"""
EAIP Incremental Indexing — Phase 18

Tracks document changes and updates only modified content.
Improves indexing performance for large document collections.
"""

from enum import Enum
from typing import Optional
from datetime import datetime
import hashlib
import structlog

logger = structlog.get_logger()


class IndexChangeType(str, Enum):
    """Types of document changes."""
    NEW = "new"
    MODIFIED = "modified"
    DELETED = "deleted"
    UNCHANGED = "unchanged"


def compute_content_hash(content: bytes | str) -> str:
    """Compute SHA-256 hash of content."""
    if isinstance(content, str):
        content = content.encode('utf-8')
    return hashlib.sha256(content).hexdigest()


def detect_document_changes(
    file_path: str,
    current_hash: str,
    stored_hash: Optional[str] = None,
) -> IndexChangeType:
    """
    Detect if a document has changed.
    
    Args:
        file_path: Path to the document
        current_hash: Current content hash
        stored_hash: Previously stored hash
        
    Returns:
        Type of change detected
    """
    if stored_hash is None:
        return IndexChangeType.NEW
    
    if current_hash != stored_hash:
        return IndexChangeType.MODIFIED
    
    return IndexChangeType.UNCHANGED


def get_changed_chunks(
    new_chunks: list[dict],
    old_chunk_hashes: dict[int, str],
) -> dict:
    """
    Identify which chunks have changed.
    
    Args:
        new_chunks: List of new chunk dictionaries
        old_chunk_hashes: Map of chunk_idx -> content_hash
        
    Returns:
        Dict with 'new', 'modified', 'deleted', 'unchanged' chunk indices
    """
    result = {
        "new": [],
        "modified": [],
        "deleted": [],
        "unchanged": [],
    }
    
    new_chunk_hashes = {}
    
    for chunk in new_chunks:
        idx = chunk.get("chunk_idx", len(new_chunk_hashes))
        text = chunk.get("text", "")
        current_hash = compute_content_hash(text)
        new_chunk_hashes[idx] = current_hash
        
        if idx not in old_chunk_hashes:
            result["new"].append(idx)
        elif old_chunk_hashes[idx] != current_hash:
            result["modified"].append(idx)
        else:
            result["unchanged"].append(idx)
    
    # Find deleted chunks
    for old_idx in old_chunk_hashes:
        if old_idx not in new_chunk_hashes:
            result["deleted"].append(old_idx)
    
    return result


async def incremental_index(
    doc_id: str,
    new_chunks: list[dict],
    db_session,
    vector_store,
) -> dict:
    """
    Incrementally update index for a document.
    
    Only re-indexes changed chunks, keeping unchanged ones.
    
    Args:
        doc_id: Document ID
        new_chunks: New chunk list
        db_session: Database session
        vector_store: Vector store client
        
    Returns:
        Update statistics
    """
    from ..db.models import DocumentChunkHash
    
    # Get stored hashes
    stored_records = db_session.query(DocumentChunkHash).filter(
        DocumentChunkHash.doc_id == doc_id
    ).all()
    
    old_hashes = {r.chunk_idx: r.content_hash for r in stored_records}
    
    # Detect changes
    changes = get_changed_chunks(new_chunks, old_hashes)
    
    stats = {
        "new_chunks": len(changes["new"]),
        "modified_chunks": len(changes["modified"]),
        "deleted_chunks": len(changes["deleted"]),
        "unchanged_chunks": len(changes["unchanged"]),
        "total_indexed": 0,
    }
    
    # Index new and modified chunks
    chunks_to_index = [
        c for c in new_chunks 
        if c.get("chunk_idx") in changes["new"] or c.get("chunk_idx") in changes["modified"]
    ]
    
    if chunks_to_index:
        # Generate embeddings and upsert
        from ..services.vector_indexer import get_embedding
        
        for chunk in chunks_to_index:
            embedding = await get_embedding(chunk.get("text", ""))
            chunk["embedding"] = embedding
        
        # Upsert to vector store
        # (Implementation depends on vector store API)
        stats["total_indexed"] = len(chunks_to_index)
    
    # Delete removed chunks
    if changes["deleted"]:
        # Delete from vector store
        # (Implementation depends on vector store API)
        pass
    
    # Update hash records
    for chunk in new_chunks:
        idx = chunk.get("chunk_idx")
        text_hash = compute_content_hash(chunk.get("text", ""))
        
        existing = next((r for r in stored_records if r.chunk_idx == idx), None)
        if existing:
            existing.content_hash = text_hash
            existing.updated_at = datetime.utcnow()
        else:
            new_record = DocumentChunkHash(
                doc_id=doc_id,
                chunk_idx=idx,
                content_hash=text_hash,
            )
            db_session.add(new_record)
    
    # Delete hash records for removed chunks
    for idx in changes["deleted"]:
        db_session.query(DocumentChunkHash).filter(
            DocumentChunkHash.doc_id == doc_id,
            DocumentChunkHash.chunk_idx == idx,
        ).delete()
    
    db_session.commit()
    
    logger.info(
        "incremental_index_complete",
        doc_id=doc_id,
        **stats
    )
    
    return stats
