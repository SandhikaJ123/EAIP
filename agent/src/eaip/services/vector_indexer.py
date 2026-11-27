"""
Vector Indexer Service

Indexes documents into Qdrant vector database for semantic search.
"""

import uuid
from typing import Optional
import structlog

from ..config import get_settings
from ..db.models import Document

logger = structlog.get_logger(__name__)

# Fixed namespace for piece ids: the same document + piece number always gives
# the same id, so re-indexing REPLACES pieces instead of adding duplicates.
# Never change this value (it would make every piece look new again).
_POINT_NAMESPACE = uuid.UUID("6f1c2b7e-3d4a-5e8f-9a0b-1c2d3e4f5a6b")


async def delete_document_vectors(doc_id: str) -> dict:
    """
    Delete all vectors for a document from Qdrant.
    """
    settings = get_settings()
    
    try:
        from qdrant_client import QdrantClient
        from qdrant_client.models import Filter, FieldCondition, MatchValue
        
        client = QdrantClient(url=settings.qdrant_url)
        
        # Delete by doc_id filter
        client.delete(
            collection_name=settings.qdrant_collection_name,
            points_selector=Filter(
                must=[FieldCondition(key="doc_id", match=MatchValue(value=doc_id))]
            ),
        )
        
        logger.info("vectors_deleted", doc_id=doc_id)
        return {"deleted": True, "doc_id": doc_id}
        
    except Exception as e:
        logger.error("vector_deletion_failed", doc_id=doc_id, error=str(e))
        return {"deleted": False, "doc_id": doc_id, "error": str(e)}


async def index_documents_to_qdrant(documents: list, db=None) -> dict:
    """
    Index multiple documents to Qdrant.
    """
    results = {"indexed": 0, "errors": []}
    for doc in documents:
        try:
            result = await index_single_document_to_qdrant(doc, db)
            results["indexed"] += result.get("vectors_created", 0)
        except Exception as e:
            results["errors"].append(str(e))
    return results


# Ollama's embedding model (mxbai-embed-large) reads about 512 tokens. A longer piece
# (e.g. a big table) makes it answer "500 Internal Server Error", and the piece was
# left out of search. On such an error, embed a shorter version instead; the FULL
# piece text is still stored for Claude to read.
_EMBED_FALLBACK_LENGTHS = (1500, 800, 400)


def _squeeze_for_embedding(text):
    """Shrink token-heavy filler: dot leaders in tables of contents, long runs of
    underscores/dashes/spaces. Only used for the embedding numbers."""
    import re
    t = re.sub(r"(?:\.\s*){4,}", " ... ", text)      # ........  ->  ...
    t = re.sub(r"([_\-=*~])\1{3,}", r"\1", t)          # ______    ->  _
    t = re.sub(r"[ \t]{2,}", " ", t)                  # many spaces -> one
    return t.strip()


async def _embed_with_fallback(embed_query, text, log, chunk_idx):
    try:
        return await embed_query(text)
    except Exception as first_error:
        # Only a server error (5xx) means "this text is too much". Anything else,
        # e.g. Ollama not running, is raised immediately exactly as before.
        status = getattr(getattr(first_error, "response", None), "status_code", None)
        if status is None or status < 500:
            raise
        squeezed = _squeeze_for_embedding(text)
        candidates = []
        if squeezed != text:
            candidates.append(squeezed)
        candidates += [squeezed[:n] for n in _EMBED_FALLBACK_LENGTHS if len(squeezed) > n]
        for candidate in candidates:
            try:
                embedding = await embed_query(candidate)
                log.info("embedding_used_shortened_text", chunk_idx=chunk_idx,
                         original_length=len(text), used_length=len(candidate))
                return embedding
            except Exception:
                continue
        raise first_error


async def index_single_document_to_qdrant(document: Document, db=None) -> dict:
    """
    Index a single document to Qdrant.
    
    Steps:
    1. Extract text from document file
    2. Chunk the text
    3. Generate embeddings for each chunk
    4. Store vectors in Qdrant
    5. Update document status
    """
    from qdrant_client import QdrantClient
    from qdrant_client.models import PointStruct, VectorParams, Distance
    from .document_processor import extract_text_from_file, chunk_text
    from ..engines.document_engine import embed_query
    from ..db.database import SessionLocal
    
    settings = get_settings()
    log = logger.bind(doc_id=document.doc_id, title=document.title)
    
    result = {
        "doc_id": document.doc_id,
        "vectors_created": 0,
        "errors": [],
    }
    
    # Use provided db session or create new one
    own_db = db is None
    if own_db:
        db = SessionLocal()
    
    try:
        # Step 1: Extract text from file
        log.info("extracting_text_for_indexing")
        text = extract_text_from_file(document.file_path)
        
        if not text:
            result["errors"].append("Could not extract text")
            return result
        
        # Step 2: Chunk the text
        log.info("chunking_text", text_length=len(text))
        chunks = chunk_text(text, chunk_size=512, chunk_overlap=50)
        
        if not chunks:
            result["errors"].append("No chunks generated")
            return result
        
        log.info("chunks_generated", count=len(chunks))
        
        # Update document chunk count and reset vectors_indexed before indexing begins
        doc = db.query(Document).filter(Document.doc_id == document.doc_id).first()
        if doc:
            doc.chunk_count = len(chunks)
            doc.vectors_indexed = 0
            doc.status = "processing"
            db.commit()
        
        # Step 3: Connect to Qdrant
        client = QdrantClient(url=settings.qdrant_url)
        collection_name = settings.qdrant_collection_name
        
        # Ensure collection exists
        try:
            client.get_collection(collection_name)
        except Exception:
            # Create collection if it doesn't exist
            log.info("creating_qdrant_collection", name=collection_name)
            client.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(
                    size=settings.embedding_dimension,
                    distance=Distance.COSINE,
                ),
            )
        
        # Step 4: Generate embeddings and upsert to Qdrant in batches
        batch_size = 50
        points_created = 0
        indexed_ids = []  # ids written in this run (used to remove old pieces afterwards)
        consecutive_failures = 0
        max_consecutive_failures = 5  # Stop after 5 consecutive failures
        
        for i in range(0, len(chunks), batch_size):
            # Check if we should abort due to too many failures
            if consecutive_failures >= max_consecutive_failures:
                log.error("aborting_indexing_too_many_failures", 
                         consecutive_failures=consecutive_failures,
                         chunks_processed=i,
                         total_chunks=len(chunks))
                result["errors"].append(f"Aborted after {consecutive_failures} consecutive embedding failures")
                break
            
            batch = chunks[i:i + batch_size]
            points = []
            batch_failures = 0
            
            for j, chunk in enumerate(batch):
                chunk_idx = i + j
                
                # Handle both dict chunks and string chunks
                chunk_text = chunk.get('text', chunk) if isinstance(chunk, dict) else chunk
                
                try:
                    # Generate embedding
                    embedding = await _embed_with_fallback(embed_query, chunk_text, log, chunk_idx)
                    
                    # Check if we got a valid embedding (not all zeros)
                    if all(v == 0.0 for v in embedding[:10]):
                        batch_failures += 1
                        consecutive_failures += 1
                        if consecutive_failures >= max_consecutive_failures:
                            log.error("embedding_service_unavailable", chunk_idx=chunk_idx)
                            break
                        continue
                    
                    # Reset consecutive failures on success
                    consecutive_failures = 0
                    
                    # Create point with metadata
                    # Fixed id (was uuid4, which made every re-index ADD a new copy)
                    point_id = str(uuid.uuid5(_POINT_NAMESPACE, f"{document.doc_id}:{chunk_idx}"))
                    point = PointStruct(
                        id=point_id,
                        vector=embedding,
                        payload={
                            "doc_id": document.doc_id,
                            "title": document.title,
                            "doc_name": document.title,  # Also store as doc_name for consistency
                            "text": chunk_text,
                            "chunk_index": chunk_idx,
                            "department": document.department,
                            "access_level": document.access_level,
                            "file_type": document.file_type,
                        },
                    )
                    points.append(point)
                    
                except Exception as e:
                    batch_failures += 1
                    consecutive_failures += 1
                    log.warning("embedding_failed_for_chunk", chunk_idx=chunk_idx, error=str(e))
                    if consecutive_failures >= max_consecutive_failures:
                        log.error("embedding_service_unavailable", error=str(e))
                        break
                    continue
            
            if points:
                # Upsert batch to Qdrant
                client.upsert(
                    collection_name=collection_name,
                    points=points,
                )
                points_created += len(points)
                indexed_ids.extend(str(p.id) for p in points)
                log.info("batch_indexed", batch_num=i // batch_size + 1, points=len(points))
                # Progressive update so the frontend progress bar reflects real progress
                try:
                    _prog_doc = db.query(Document).filter(Document.doc_id == document.doc_id).first()
                    if _prog_doc:
                        _prog_doc.vectors_indexed = points_created
                        db.commit()
                except Exception:
                    pass  # Non-fatal — final update below is authoritative
        
        # Step 4.5: Remove this document's OLD pieces - only after EVERY piece was
        # stored. If indexing stopped part-way, the old pieces are kept so the
        # document stays searchable (a later successful re-index cleans up).
        if indexed_ids and points_created == len(chunks):
            try:
                from qdrant_client.models import Filter, FieldCondition, MatchValue, HasIdCondition
                client.delete(
                    collection_name=collection_name,
                    points_selector=Filter(
                        must=[FieldCondition(key="doc_id", match=MatchValue(value=document.doc_id))],
                        must_not=[HasIdCondition(has_id=indexed_ids)],
                    ),
                )
                log.info("old_vectors_removed", kept=len(indexed_ids))
            except Exception as e:
                log.warning("old_vector_cleanup_failed", error=str(e))
        elif points_created:
            log.warning("old_vector_cleanup_skipped_partial_index",
                        created=points_created, expected=len(chunks))

        # Step 5: Update document status
        doc = db.query(Document).filter(Document.doc_id == document.doc_id).first()
        if doc:
            doc.vectors_indexed = points_created
            doc.status = "indexed" if points_created > 0 else "failed"
            db.commit()
        
        result["vectors_created"] = points_created
        log.info("indexing_complete", vectors_created=points_created)
        
    except Exception as e:
        log.error("indexing_failed", error=str(e))
        result["errors"].append(str(e))
        
        # Mark as failed
        try:
            doc = db.query(Document).filter(Document.doc_id == document.doc_id).first()
            if doc:
                doc.status = "failed"
                db.commit()
        except Exception:
            pass
    
    finally:
        if own_db:
            db.close()
    
    return result
