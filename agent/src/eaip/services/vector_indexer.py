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
                    embedding = await embed_query(chunk_text)
                    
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
                    point_id = str(uuid.uuid4())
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
                log.info("batch_indexed", batch_num=i // batch_size + 1, points=len(points))
                # Progressive update so the frontend progress bar reflects real progress
                try:
                    _prog_doc = db.query(Document).filter(Document.doc_id == document.doc_id).first()
                    if _prog_doc:
                        _prog_doc.vectors_indexed = points_created
                        db.commit()
                except Exception:
                    pass  # Non-fatal — final update below is authoritative
        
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
