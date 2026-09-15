"""
Annotation Service

From AGENT.md §16 feature 9:
- Save collaborative annotations on document sections
- Inject annotations into chunk context at retrieval time
- Track annotation author and timestamp

Annotations are injected into retrieved chunks before sending to Claude.
"""

from datetime import datetime, timezone
from typing import Optional

import structlog
from sqlalchemy.orm import Session

from ..db.models import Annotation, Document

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# ANNOTATION CRUD
# ═══════════════════════════════════════════════════════════════════════════════


def create_annotation(
    db: Session,
    doc_id: str,
    user_id: str,
    content: str,
    section: Optional[str] = None,
) -> Annotation:
    """
    Create a new annotation on a document section.
    
    Args:
        db: Database session
        doc_id: Document to annotate
        user_id: User creating the annotation
        content: Annotation text
        section: Optional section identifier (e.g., "Leave Policy", "Section 3.2")
        
    Returns:
        Created Annotation
    """
    # Verify document exists
    document = db.query(Document).filter(Document.doc_id == doc_id).first()
    if not document:
        raise ValueError(f"Document not found: {doc_id}")
    
    annotation = Annotation(
        doc_id=doc_id,
        user_id=user_id,
        content=content,
        section=section,
    )
    db.add(annotation)
    db.commit()
    db.refresh(annotation)
    
    logger.info(
        "annotation_created",
        annotation_id=annotation.id,
        doc_id=doc_id,
        user_id=user_id,
        section=section,
    )
    
    return annotation


def get_annotations_for_document(
    db: Session,
    doc_id: str,
    section: Optional[str] = None,
) -> list[Annotation]:
    """
    Get all annotations for a document or section.
    
    Args:
        db: Database session
        doc_id: Document ID
        section: Optional section filter
        
    Returns:
        List of annotations
    """
    query = db.query(Annotation).filter(Annotation.doc_id == doc_id)
    
    if section:
        query = query.filter(Annotation.section == section)
    
    return query.order_by(Annotation.created_at.desc()).all()


def get_annotation(
    db: Session,
    annotation_id: str,
) -> Optional[Annotation]:
    """Get a single annotation by ID."""
    return db.query(Annotation).filter(Annotation.id == annotation_id).first()


def update_annotation(
    db: Session,
    annotation_id: str,
    user_id: str,
    content: Optional[str] = None,
    section: Optional[str] = None,
) -> Optional[Annotation]:
    """
    Update an annotation.
    
    Only the original author can update.
    """
    annotation = db.query(Annotation).filter(
        Annotation.id == annotation_id,
        Annotation.user_id == user_id,
    ).first()
    
    if not annotation:
        return None
    
    if content is not None:
        annotation.content = content
    if section is not None:
        annotation.section = section
    
    db.commit()
    db.refresh(annotation)
    
    logger.info(
        "annotation_updated",
        annotation_id=annotation_id,
    )
    
    return annotation


def delete_annotation(
    db: Session,
    annotation_id: str,
    user_id: str,
    is_admin: bool = False,
) -> bool:
    """
    Delete an annotation.
    
    Only the author or admin can delete.
    """
    query = db.query(Annotation).filter(Annotation.id == annotation_id)
    
    if not is_admin:
        query = query.filter(Annotation.user_id == user_id)
    
    annotation = query.first()
    
    if not annotation:
        return False
    
    db.delete(annotation)
    db.commit()
    
    logger.info(
        "annotation_deleted",
        annotation_id=annotation_id,
        deleted_by=user_id,
    )
    
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# ANNOTATION INJECTION INTO CHUNKS
# ═══════════════════════════════════════════════════════════════════════════════


def inject_annotations_into_chunks(
    db: Session,
    chunks: list[dict],
) -> list[dict]:
    """
    Inject relevant annotations into retrieved chunks.
    
    From AGENT.md §9 step 6 — Chunk pipeline.
    Annotations are injected AFTER boilerplate stripping and BEFORE LLM.
    
    Format:
    [Original chunk content]
    
    📝 Team Annotation by {author}:
    {annotation content}
    
    Args:
        db: Database session
        chunks: List of retrieved chunks with payload
        
    Returns:
        Chunks with annotations injected
    """
    if not chunks:
        return chunks
    
    # Collect unique doc_ids
    doc_ids = set()
    for chunk in chunks:
        payload = chunk.get("payload", {})
        doc_id = payload.get("doc_id")
        if doc_id:
            doc_ids.add(doc_id)
    
    if not doc_ids:
        return chunks
    
    # Fetch all annotations for these documents
    annotations = db.query(Annotation).filter(
        Annotation.doc_id.in_(doc_ids),
    ).all()
    
    if not annotations:
        return chunks
    
    # Index annotations by doc_id and section
    annotation_index = {}
    for ann in annotations:
        key = (ann.doc_id, ann.section)
        if key not in annotation_index:
            annotation_index[key] = []
        annotation_index[key].append(ann)
    
    # Inject into chunks
    enhanced_chunks = []
    for chunk in chunks:
        payload = chunk.get("payload", {})
        doc_id = payload.get("doc_id")
        section = payload.get("section", "")
        
        # Find matching annotations
        matching = []
        
        # Exact section match
        if (doc_id, section) in annotation_index:
            matching.extend(annotation_index[(doc_id, section)])
        
        # Document-level annotations (no section)
        if (doc_id, None) in annotation_index:
            matching.extend(annotation_index[(doc_id, None)])
        
        if matching:
            # Inject annotations into chunk content
            content = chunk.get("content", "")
            
            annotation_text = "\n\n📝 Team Annotations:\n"
            for ann in matching[:3]:  # Max 3 annotations per chunk
                annotation_text += f"• {ann.content}\n"
            
            chunk["content"] = content + annotation_text
            chunk["has_annotations"] = True
            chunk["annotation_count"] = len(matching)
        
        enhanced_chunks.append(chunk)
    
    injected_count = sum(1 for c in enhanced_chunks if c.get("has_annotations"))
    if injected_count > 0:
        logger.info(
            "annotations_injected",
            chunks_with_annotations=injected_count,
            total_chunks=len(chunks),
        )
    
    return enhanced_chunks


# ═══════════════════════════════════════════════════════════════════════════════
# ANNOTATION STATISTICS
# ═══════════════════════════════════════════════════════════════════════════════


def get_annotation_stats(
    db: Session,
    doc_id: Optional[str] = None,
) -> dict:
    """
    Get annotation statistics.
    
    Args:
        doc_id: Optional filter to specific document
        
    Returns:
        Statistics dict
    """
    from sqlalchemy import func
    
    query = db.query(Annotation)
    
    if doc_id:
        query = query.filter(Annotation.doc_id == doc_id)
    
    total = query.count()
    
    # By document
    by_doc = db.query(
        Annotation.doc_id,
        func.count(Annotation.id).label("count"),
    ).group_by(
        Annotation.doc_id,
    ).all()
    
    # By user
    by_user = db.query(
        Annotation.user_id,
        func.count(Annotation.id).label("count"),
    ).group_by(
        Annotation.user_id,
    ).all()
    
    return {
        "total": total,
        "by_document": {row.doc_id: row.count for row in by_doc},
        "by_user": {row.user_id: row.count for row in by_user},
    }


def get_recent_annotations(
    db: Session,
    limit: int = 20,
) -> list[Annotation]:
    """Get most recent annotations across all documents."""
    return db.query(Annotation).order_by(
        Annotation.created_at.desc()
    ).limit(limit).all()


# ═══════════════════════════════════════════════════════════════════════════════
# ANNOTATION EXPORT
# ═══════════════════════════════════════════════════════════════════════════════


def export_annotations(
    db: Session,
    doc_id: str,
) -> list[dict]:
    """
    Export all annotations for a document.
    
    Used for reports and backups.
    """
    annotations = get_annotations_for_document(db, doc_id)
    
    return [
        {
            "id": ann.id,
            "section": ann.section,
            "content": ann.content,
            "user_id": ann.user_id,
            "created_at": ann.created_at.isoformat() if ann.created_at else None,
        }
        for ann in annotations
    ]

