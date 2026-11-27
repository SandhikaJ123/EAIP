"""
Hybrid Search with Reciprocal Rank Fusion

Combines Vector (semantic) search with BM25 (keyword) search for better retrieval.

Research shows that hybrid search typically outperforms either method alone by 5-15%.

Phase 9: GraphRAG integration for multi-hop reasoning.
"""

import re
import math
from typing import Optional
from collections import defaultdict
import structlog

from ..config import get_settings

logger = structlog.get_logger()

# Phase 9: GraphRAG configuration
USE_GRAPH_AUGMENTATION = True
GRAPH_TRAVERSAL_HOPS = 2

# BM25 parameters
BM25_K1 = 1.5  # Term frequency saturation
BM25_B = 0.75  # Length normalization


def reciprocal_rank_fusion(
    result_lists: list[list[dict]],
    k: int = 60,
    id_field: str = "id",
) -> list[dict]:
    """
    Combine multiple ranked result lists using Reciprocal Rank Fusion (RRF).
    
    RRF Score = Σ 1/(k + rank_i) for each result list
    
    Args:
        result_lists: List of ranked result lists
        k: Constant to prevent high scores for top results (default 60)
        id_field: Field to use as unique identifier
    
    Returns:
        Combined and re-ranked results
    """
    fused_scores = defaultdict(float)
    result_map = {}  # Store full result objects
    
    for results in result_lists:
        for rank, result in enumerate(results, start=1):
            result_id = result.get(id_field) or result.get("doc_id") or str(rank)
            
            # RRF formula
            fused_scores[result_id] += 1.0 / (k + rank)
            
            # Keep the result with highest individual score if duplicates
            if result_id not in result_map:
                result_map[result_id] = result
            else:
                # Merge scores if same result from multiple sources
                existing_score = result_map[result_id].get("vector_score", 0)
                new_score = result.get("vector_score", 0)
                if new_score > existing_score:
                    result_map[result_id] = result
    
    # Sort by fused score
    sorted_ids = sorted(fused_scores.keys(), key=lambda x: fused_scores[x], reverse=True)
    
    # Build final results with RRF score
    fused_results = []
    for result_id in sorted_ids:
        result = result_map[result_id].copy()
        result["rrf_score"] = fused_scores[result_id]
        result["fusion_score"] = fused_scores[result_id]
        fused_results.append(result)
    
    return fused_results


def compute_bm25_scores(
    query: str,
    documents: list[dict],
    text_field: str = "text",
) -> list[dict]:
    """
    Compute BM25 scores for documents given a query.
    
    BM25 is a probabilistic retrieval model that considers:
    - Term frequency (TF) with saturation
    - Inverse document frequency (IDF)
    - Document length normalization
    
    Args:
        query: Search query
        documents: List of document dicts with text field
        text_field: Field containing text to search
    
    Returns:
        Documents with bm25_score added
    """
    if not documents:
        return []
    
    # Tokenize query
    query_terms = _tokenize(query)
    if not query_terms:
        return documents
    
    # Calculate document statistics
    doc_texts = [_tokenize(doc.get(text_field, "")) for doc in documents]
    doc_lengths = [len(tokens) for tokens in doc_texts]
    avg_doc_length = sum(doc_lengths) / len(doc_lengths) if doc_lengths else 1
    
    # Calculate IDF for each query term
    n_docs = len(documents)
    idf = {}
    for term in query_terms:
        doc_freq = sum(1 for tokens in doc_texts if term in tokens)
        # BM25 IDF formula
        idf[term] = math.log((n_docs - doc_freq + 0.5) / (doc_freq + 0.5) + 1)
    
    # Calculate BM25 score for each document
    results = []
    for i, doc in enumerate(documents):
        tokens = doc_texts[i]
        doc_len = doc_lengths[i]
        
        # Count term frequencies
        tf = defaultdict(int)
        for token in tokens:
            tf[token] += 1
        
        # Calculate BM25 score
        score = 0.0
        for term in query_terms:
            if term in tf:
                # BM25 scoring formula
                term_freq = tf[term]
                numerator = term_freq * (BM25_K1 + 1)
                denominator = term_freq + BM25_K1 * (1 - BM25_B + BM25_B * doc_len / avg_doc_length)
                score += idf.get(term, 0) * (numerator / denominator)
        
        result = doc.copy()
        result["bm25_score"] = score
        results.append(result)
    
    # Sort by BM25 score
    results.sort(key=lambda x: x.get("bm25_score", 0), reverse=True)
    
    return results


def _tokenize(text: str) -> list[str]:
    """
    Simple tokenizer for BM25.
    
    - Lowercases
    - Splits on non-alphanumeric
    - Removes short tokens
    - Removes common stop words
    """
    if not text:
        return []
    
    # Lowercase and split
    tokens = re.findall(r'\b[a-z0-9]+\b', text.lower())
    
    # Common English stop words
    stop_words = {
        'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
        'of', 'with', 'by', 'from', 'is', 'are', 'was', 'were', 'be', 'been',
        'being', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would',
        'could', 'should', 'may', 'might', 'must', 'shall', 'can', 'need',
        'that', 'which', 'who', 'whom', 'this', 'these', 'those', 'it', 'its',
        'as', 'if', 'when', 'than', 'because', 'while', 'although', 'where',
        'what', 'how', 'why', 'not', 'no', 'yes', 'all', 'each', 'every',
        'both', 'few', 'more', 'most', 'other', 'some', 'such', 'only', 'own',
        'same', 'so', 'too', 'very', 'just', 'about', 'into', 'through',
        'during', 'before', 'after', 'above', 'below', 'up', 'down', 'out',
        'off', 'over', 'under', 'again', 'further', 'then', 'once', 'here',
        'there', 'any', 'me', 'my', 'your', 'you', 'we', 'our', 'us', 'tell',
        'show', 'give', 'explain', 'describe', 'please', 'help', 'want', 'know',
        # Document-vocabulary words: present in most corporate document titles,
        # so they match everything and discriminate nothing.
        'policy', 'policies', 'document', 'documents', 'procedure', 'procedures',
        'guideline', 'guidelines', 'manual', 'plan', 'report', 'version',
    }
    
    # Filter
    filtered = [t for t in tokens if len(t) > 2 and t not in stop_words]
    
    return filtered


def _extract_identifiers(text: str) -> list[str]:
    """
    Extract potential identifiers/codes from text.
    
    Identifiers are alphanumeric codes like:
    - Error codes: CRDC1402960, ERR-123, ERROR_456
    - Ticket IDs: JIRA-123, INC000123, SR12345
    - Reference numbers: REF-2024-001, TXN123456
    
    These require exact or near-exact matches, not semantic similarity.
    
    Returns:
        List of identified codes (uppercase)
    """
    if not text:
        return []
    
    identifiers = []
    
    # Pattern 1: Alphanumeric codes with letters AND numbers (min 5 chars)
    # Examples: CRDC1402960, ABC123, 123ABC
    alpha_num_pattern = r'\b([A-Za-z]+\d+[A-Za-z0-9]*|\d+[A-Za-z]+[A-Za-z0-9]*)\b'
    
    # Pattern 2: Codes with separators (PREFIX-NUMBER or PREFIX_NUMBER)
    # Examples: ERR-123, INC_000123, JIRA-456
    separator_pattern = r'\b([A-Za-z]+[-_]\d+[A-Za-z0-9-_]*)\b'
    
    # Pattern 3: All uppercase codes that look like identifiers (min 4 chars)
    # Examples: CRDC, ABCD1234
    upper_pattern = r'\b([A-Z]{2,}[A-Z0-9]*\d[A-Z0-9]*)\b'
    
    for pattern in [alpha_num_pattern, separator_pattern, upper_pattern]:
        matches = re.findall(pattern, text)
        for match in matches:
            # Filter out common false positives
            upper_match = match.upper()
            if len(upper_match) >= 4 and upper_match not in {
                'THE', 'AND', 'FOR', 'ARE', 'BUT', 'NOT', 'YOU', 'ALL',
                'CAN', 'HAD', 'HER', 'WAS', 'ONE', 'OUR', 'OUT', 'HAS',
                '2024', '2023', '2025', '2026',  # Years
                'HTTP', 'HTTPS', 'HTML', 'JSON', 'PDF', 'XLSX', 'DOCX',
            }:
                identifiers.append(upper_match)
    
    # Deduplicate while preserving order
    seen = set()
    unique = []
    for ident in identifiers:
        if ident not in seen:
            seen.add(ident)
            unique.append(ident)
    
    return unique


def _search_excel_files_for_identifiers(
    db,
    identifiers: list[str],
    department_filter: list[str],
) -> list[dict]:
    """
    Search Excel files for specific identifiers.
    
    Excel files are stored differently from PDFs - they don't have text chunks
    in Qdrant. Instead, we need to search the actual Excel file content.
    
    Args:
        db: SQLAlchemy session
        identifiers: List of identifiers to search for (uppercase)
        department_filter: Department access restrictions
        
    Returns:
        List of matching documents as candidate dicts
    """
    from pathlib import Path
    import pandas as pd
    from ..db.models import Document
    
    if not identifiers:
        return []
    
    # Get all indexed Excel files
    excel_query = db.query(Document).filter(
        Document.status == "indexed",
        Document.file_type.in_(["xlsx", "xls", "csv", "excel"])
    )
    
    if department_filter and "*" not in department_filter:
        excel_query = excel_query.filter(Document.department.in_(department_filter))
    
    excel_docs = excel_query.all()
    
    if not excel_docs:
        logger.info("excel_search_no_files", message="No Excel files in database")
        return []
    
    logger.info(
        "excel_identifier_search_start",
        identifiers=identifiers,
        excel_file_count=len(excel_docs),
    )
    
    # Project root for resolving relative paths
    project_root = Path(__file__).resolve().parent.parent.parent.parent.parent
    
    matching_docs = []
    
    for doc in excel_docs:
        try:
            # Resolve file path
            file_path = Path(doc.file_path)
            if not file_path.is_absolute():
                file_path = project_root / file_path
            
            if not file_path.exists():
                logger.warning("excel_file_not_found", path=str(file_path), doc_id=doc.doc_id)
                continue
            
            # Read all sheets from Excel file
            try:
                all_sheets = pd.read_excel(str(file_path), sheet_name=None)
            except Exception as e:
                logger.warning("excel_read_failed", path=str(file_path), error=str(e))
                continue
            
            # Search each sheet for identifiers
            for sheet_name, df in all_sheets.items():
                # Convert entire dataframe to string and search
                df_text = df.astype(str).values.flatten()
                df_text_combined = " ".join(str(v).upper() for v in df_text)
                
                for identifier in identifiers:
                    if identifier in df_text_combined:
                        logger.info(
                            "excel_identifier_found",
                            identifier=identifier,
                            doc_id=doc.doc_id,
                            doc_name=doc.name,
                            sheet=sheet_name,
                        )
                        
                        matching_docs.append({
                            "doc_id": doc.doc_id,
                            "title": doc.name,
                            "department": doc.department,
                            "file_type": doc.file_type,
                            "access_level": doc.access_level,
                            "relevance_score": 0.95,  # High confidence since it's an exact match
                            "match_reason": f"Excel contains identifier {identifier} (sheet: {sheet_name})",
                            "metadata_score": 0.0,
                            "vector_score": 0.0,
                        })
                        break  # Found in this doc, move to next doc
                else:
                    continue  # Only executed if inner loop didn't break
                break  # Exit sheet loop if found
                
        except Exception as e:
            logger.warning("excel_search_error", doc_id=doc.doc_id, error=str(e))
            continue
    
    logger.info(
        "excel_identifier_search_complete",
        identifiers=identifiers,
        matches=len(matching_docs),
    )
    
    return matching_docs


async def _scroll_keyword_search(
    client,
    collection_name: str,
    query_terms: list[str],
    filter_conditions: list,
    existing_ids: set,
    max_results: int = 20,
) -> list[dict]:
    """
    Keyword-based search via Qdrant scroll.
    
    Scans collection to find chunks containing query terms.
    Used to catch results that pure vector search might miss.
    
    Args:
        client: Qdrant client
        collection_name: Collection to search
        query_terms: Tokenized query terms to search for
        filter_conditions: Base filter conditions
        existing_ids: IDs already found by vector search (to avoid duplicates)
        max_results: Maximum keyword matches to return
    
    Returns:
        List of matching chunks with keyword_score
    """
    from qdrant_client.models import Filter
    
    keyword_results = []
    offset = None
    scanned = 0
    max_scan = 200  # Reduced limit for performance - prevents long scrolls
    
    try:
        while scanned < max_scan and len(keyword_results) < max_results:
            result = client.scroll(
                collection_name=collection_name,
                limit=100,
                offset=offset,
                with_payload=True,
                scroll_filter=Filter(must=filter_conditions) if filter_conditions else None,
            )
            points, offset = result
            
            if not points:
                break
            
            for point in points:
                scanned += 1
                point_id = str(point.id)
                
                # Skip if already in vector results
                if point_id in existing_ids:
                    continue
                
                payload = point.payload or {}
                text = payload.get("text", "").lower()
                
                # Count matching terms
                matches = sum(1 for term in query_terms if term in text)
                
                if matches > 0:
                    # Score based on term matches (normalized by query length)
                    keyword_score = matches / len(query_terms) if query_terms else 0
                    
                    # Boost for multiple distinct matches
                    if matches >= 2:
                        keyword_score *= 1.2
                    if matches >= 3:
                        keyword_score *= 1.1
                    
                    keyword_results.append({
                        "id": point_id,
                        "text": payload.get("text", ""),
                        "doc_id": payload.get("doc_id", ""),
                        "doc_name": payload.get("doc_name") or payload.get("title", "Unknown"),
                        "section": payload.get("section"),
                        "access_level": payload.get("access_level"),
                        "department": payload.get("department", ""),
                        "keyword_score": keyword_score,
                        "vector_score": 0,  # Will be filled by fusion
                        "parent_content": payload.get("parent_content", ""),
                    })
                    existing_ids.add(point_id)  # Prevent duplicates in subsequent pages
                    
                    if len(keyword_results) >= max_results:
                        break
        
        # Sort by keyword score
        keyword_results.sort(key=lambda x: x.get("keyword_score", 0), reverse=True)
        
    except Exception as e:
        logger.warning("keyword_scroll_failed", error=str(e))
    
    return keyword_results


async def hybrid_search_with_fusion(
    query: str,
    query_embedding: list[float],
    department_filter: list[str],
    access_level_filter: list[str],
    top_k: int = 10,
    doc_id_filter: Optional[str | list[str]] = None,
    vector_weight: float = 0.7,
    bm25_weight: float = 0.3,
    use_graph: bool = True,
) -> list[dict]:
    """
    Perform hybrid search combining vector similarity and BM25 keyword matching.
    
    Uses Reciprocal Rank Fusion to combine results from both methods.
    Phase 9: Optionally augments results with graph-connected chunks.
    
    Args:
        query: User's search query
        query_embedding: Pre-computed embedding vector
        department_filter: Departments to filter by
        access_level_filter: Access levels to filter by
        top_k: Number of results to return
        doc_id_filter: Optional document filter (single ID string or list of IDs)
        use_graph: Whether to use GraphRAG augmentation (Phase 9)
        vector_weight: Weight for vector search results
        bm25_weight: Weight for BM25 results
    
    Returns:
        List of chunks with fusion scores
    """
    settings = get_settings()
    
    vector_results = []
    keyword_results = []
    
    # Extract key terms for keyword search
    query_terms = _tokenize(query)
    
    # 1. Vector Search (Qdrant)
    try:
        from qdrant_client import QdrantClient
        from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny
        
        client = QdrantClient(url=settings.qdrant_url)
        
        # Build filter
        filter_conditions = []
        
        if doc_id_filter:
            # Support both single doc_id (string) and multiple (list)
            if isinstance(doc_id_filter, list):
                filter_conditions.append(
                    FieldCondition(key="doc_id", match=MatchAny(any=doc_id_filter))
                )
            else:
                filter_conditions.append(
                    FieldCondition(key="doc_id", match=MatchValue(value=doc_id_filter))
                )
        
        if department_filter and "*" not in department_filter:
            filter_conditions.append(
                FieldCondition(key="department", match=MatchAny(any=department_filter))
            )
        
        if access_level_filter:
            filter_conditions.append(
                FieldCondition(key="access_level", match=MatchAny(any=access_level_filter))
            )
        
        # Query with higher limit for fusion (increased from top_k * 2 to top_k * 4)
        results = client.query_points(
            collection_name=settings.qdrant_collection_name,
            query=query_embedding,
            limit=top_k * 4,  # Fetch more for better fusion
            query_filter=Filter(must=filter_conditions) if filter_conditions else None,
        )
        
        for result in results.points:
            payload = result.payload or {}
            vector_results.append({
                "id": str(result.id),
                "text": payload.get("text", ""),
                "doc_id": payload.get("doc_id", ""),
                "doc_name": payload.get("doc_name") or payload.get("title", "Unknown"),
                "section": payload.get("section"),
                "access_level": payload.get("access_level"),
                "department": payload.get("department", ""),
                "vector_score": result.score,
                "parent_content": payload.get("parent_content", ""),
            })
        
        logger.debug("vector_search_complete", count=len(vector_results))
        
        # 2. Keyword Search via Qdrant scroll (find chunks containing query terms)
        # This catches results that vector search might miss
        if query_terms and len(query_terms) <= 5:  # Only for reasonable queries
            existing_ids = {r["id"] for r in vector_results}
            keyword_results = await _scroll_keyword_search(
                client=client,
                collection_name=settings.qdrant_collection_name,
                query_terms=query_terms,
                filter_conditions=filter_conditions,
                existing_ids=existing_ids,
                max_results=top_k * 2,
            )
            logger.debug("keyword_search_complete", count=len(keyword_results), terms=query_terms[:3])
        
    except Exception as e:
        logger.warning("vector_search_failed", error=str(e))
    
    # 3. Combine vector and keyword results for BM25 scoring
    all_results = vector_results.copy()
    for kr in keyword_results:
        if kr["id"] not in {r["id"] for r in all_results}:
            all_results.append(kr)
    
    # 4. BM25 Search on combined results
    bm25_results = []
    if all_results:
        bm25_results = compute_bm25_scores(query, all_results, text_field="text")
        
        # Normalize BM25 scores to 0-1 range
        if bm25_results:
            max_bm25 = max(r.get("bm25_score", 0) for r in bm25_results) or 1
            for r in bm25_results:
                r["bm25_score"] = r.get("bm25_score", 0) / max_bm25
    
    # 5. Reciprocal Rank Fusion (vector + keyword + BM25)
    if all_results and bm25_results:
        # Sort each list by their respective scores for RRF
        vector_sorted = sorted(vector_results, key=lambda x: x.get("vector_score", 0), reverse=True)
        keyword_sorted = sorted(keyword_results, key=lambda x: x.get("keyword_score", 0), reverse=True) if keyword_results else []
        bm25_sorted = sorted(bm25_results, key=lambda x: x.get("bm25_score", 0), reverse=True)
        
        # Include keyword results in fusion if available
        lists_to_fuse = [vector_sorted, bm25_sorted]
        if keyword_sorted:
            lists_to_fuse.append(keyword_sorted)
        
        fused_results = reciprocal_rank_fusion(
            lists_to_fuse,
            k=60,
            id_field="id"
        )
        
        # Add combined score
        for result in fused_results:
            vs = result.get("vector_score", 0)
            bs = result.get("bm25_score", 0)
            ks = result.get("keyword_score", 0)
            result["hybrid_score"] = vector_weight * vs + bm25_weight * bs + 0.3 * ks
        
        logger.info(
            "hybrid_search_complete",
            query_preview=query[:50],
            vector_count=len(vector_results),
            keyword_count=len(keyword_results),
            fused_count=len(fused_results),
            top_fusion_score=fused_results[0].get("rrf_score") if fused_results else 0,
        )
        
        # Phase 9: GraphRAG augmentation
        final_results = fused_results[:top_k]
        if use_graph and USE_GRAPH_AUGMENTATION:
            try:
                from .graphrag import augment_search_with_graph
                final_results, graph_cost = await augment_search_with_graph(
                    query=query,
                    vector_results=final_results,
                    hops=GRAPH_TRAVERSAL_HOPS,
                )
                logger.debug("graph_augmentation_applied", cost=graph_cost)
            except ImportError:
                logger.debug("graphrag_not_available")
            except Exception as e:
                logger.warning("graph_augmentation_failed", error=str(e))
        
        return final_results
    
    elif all_results:
        # Fallback to combined results sorted by any available score
        final_results = sorted(all_results, key=lambda x: x.get("vector_score", 0) or x.get("keyword_score", 0), reverse=True)[:top_k]
        
        # Phase 9: GraphRAG augmentation (fallback case)
        if use_graph and USE_GRAPH_AUGMENTATION:
            try:
                from .graphrag import augment_search_with_graph
                final_results, _ = await augment_search_with_graph(
                    query=query,
                    vector_results=final_results,
                    hops=GRAPH_TRAVERSAL_HOPS,
                )
            except Exception:
                pass  # Silent fail in fallback
        
        return final_results
    
    else:
        return []


async def search_with_query_expansion(
    query: str,
    query_variants: list[str],
    embed_fn,
    department_filter: list[str],
    access_level_filter: list[str],
    top_k: int = 10,
    doc_id_filter: Optional[str | list[str]] = None,
) -> list[dict]:
    """
    RAG Fusion: Search with multiple query variants and fuse results.
    
    Args:
        query: Original query
        query_variants: List of query reformulations
        embed_fn: Async function to generate embeddings
        department_filter: Department access filter
        access_level_filter: Access level filter
        top_k: Results to return
        doc_id_filter: Optional doc ID filter (single or list)
    
    Returns:
        Fused results from all query variants
    """
    all_results = []
    
    # Search for each variant
    queries_to_search = [query] + query_variants[:3]  # Max 4 queries total
    
    for variant in queries_to_search:
        try:
            embedding = await embed_fn(variant)
            results = await hybrid_search_with_fusion(
                query=variant,
                query_embedding=embedding,
                department_filter=department_filter,
                access_level_filter=access_level_filter,
                top_k=top_k,
                doc_id_filter=doc_id_filter,
            )
            all_results.append(results)
        except Exception as e:
            logger.warning("query_variant_search_failed", variant=variant[:30], error=str(e))
    
    if not all_results:
        return []
    
    if len(all_results) == 1:
        return all_results[0]
    
    # Fuse all results
    fused = reciprocal_rank_fusion(all_results, k=60, id_field="id")
    
    logger.info(
        "rag_fusion_complete",
        num_variants=len(queries_to_search),
        total_unique=len(fused),
    )
    
    return fused[:top_k]


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENT DISCOVERY GATE
# ═══════════════════════════════════════════════════════════════════════════════


async def discover_relevant_documents(
    query: str,
    query_embedding: list[float],
    db,                          # SQLAlchemy Session
    department_filter: list[str],
    access_level_filter: list[int],
    top_n: int = 15,
    min_score: float = 0.35,
    metadata_query: Optional[str] = None,  # raw (pre-enrichment) query for SQL title match
) -> list[dict]:
    """
    Document-level relevance discovery for whole-KB search.

    Three-pronged approach:
      0. Identifier detection — if query has specific IDs (CRDC1402960), require content match
      A. SQL metadata search  — fast keyword match on title + description
      B. Qdrant vector search — aggregate max chunk score per doc_id

    Combined score = 0.5 * metadata_score + 0.5 * vector_score

    Returns up to top_n dicts:
      {doc_id, title, department, file_type, relevance_score, match_reason}
    sorted by relevance_score descending.
    """
    from qdrant_client import QdrantClient
    from qdrant_client.models import Filter, FieldCondition, MatchAny
    from ..db.models import Document

    settings = get_settings()
    scores: dict[str, dict] = {}   # doc_id → {metadata_score, vector_score, ...}

    # Use raw (pre-enrichment) query for matching when available.
    _meta_q = metadata_query or query
    
    # ══════════════════════════════════════════════════════════════════════════
    # PHASE 0: IDENTIFIER DETECTION
    # If the query contains specific identifiers (error codes, ticket IDs, etc.),
    # we REQUIRE those identifiers to be present in the document content.
    # This prevents generic semantic matches from returning irrelevant documents.
    # ══════════════════════════════════════════════════════════════════════════
    identifiers = _extract_identifiers(_meta_q)
    
    if identifiers:
        logger.info(
            "identifier_detection",
            query=_meta_q[:60],
            identifiers=identifiers,
        )

    # ── A. SQL metadata keyword search ────────────────────────────────────────
    query_terms = _tokenize(_meta_q)

    # Build 2-gram phrases from the metadata query for phrase-level boosting.
    _meta_q_lower = _meta_q.lower()
    _meta_tokens_raw = re.findall(r'\b[a-z0-9]+\b', _meta_q_lower)
    _phrases = [
        f"{_meta_tokens_raw[i]} {_meta_tokens_raw[i+1]}"
        for i in range(len(_meta_tokens_raw) - 1)
    ]

    try:
        doc_query = db.query(Document).filter(Document.status == "indexed")

        if department_filter and "*" not in department_filter:
            doc_query = doc_query.filter(Document.department.in_(department_filter))

        if access_level_filter:
            # Handle both string ('L1') and integer (1) access levels
            # Database stores access_level as 'L1', 'L2', 'L3', 'L4' strings
            str_levels = [
                lvl if isinstance(lvl, str) and lvl.startswith('L') else f"L{lvl}"
                for lvl in access_level_filter
            ]
            doc_query = doc_query.filter(Document.access_level.in_(str_levels))

        all_docs = doc_query.all()

        for doc in all_docs:
            metadata_score = 0.0
            match_reason = ""

            title_lower = (doc.title or "").lower()
            desc_lower  = (doc.description or "").lower()

            # Exact full-query match in title → highest score
            if _meta_q_lower in title_lower:
                metadata_score = 1.0
                match_reason = "title exact"
            else:
                # Phrase match (2-gram) in title → strong signal
                phrase_hits = sum(1 for p in _phrases if p in title_lower)
                if phrase_hits:
                    phrase_score = min(0.95, 0.75 + 0.1 * phrase_hits)
                    metadata_score = max(metadata_score, phrase_score)
                    match_reason = f"title phrase ({phrase_hits} phrases)"

                # Token-level title match
                title_hits = sum(1 for t in query_terms if t in title_lower)
                if title_hits:
                    token_score = 0.6 + 0.1 * min(title_hits, 4)
                    if token_score > metadata_score:
                        metadata_score = token_score
                        match_reason = f"title ({title_hits} terms)"

                # Phrase match in description
                desc_phrase_hits = sum(1 for p in _phrases if p in desc_lower)
                if desc_phrase_hits:
                    desc_phrase_score = 0.5 + 0.08 * min(desc_phrase_hits, 4)
                    if desc_phrase_score > metadata_score:
                        metadata_score = desc_phrase_score
                        match_reason = f"description phrase ({desc_phrase_hits} phrases)"

                # Description token match (lower weight)
                desc_hits = sum(1 for t in query_terms if t in desc_lower)
                if desc_hits:
                    desc_score = 0.3 + 0.05 * min(desc_hits, 4)
                    if desc_score > metadata_score:
                        metadata_score = desc_score
                        match_reason = f"description ({desc_hits} terms)"

            if metadata_score > 0:
                scores[doc.doc_id] = {
                    "doc_id":        doc.doc_id,
                    "title":         doc.title,
                    "department":    doc.department or "",
                    "file_type":     doc.file_type or "",
                    "metadata_score": metadata_score,
                    "vector_score":  0.0,
                    "match_reason":  match_reason,
                }

    except Exception as e:
        logger.warning("discovery_sql_failed", error=str(e))

    # ── B. Qdrant vector search — aggregate by doc_id ─────────────────────────
    try:
        client = QdrantClient(url=settings.qdrant_url)

        filter_conditions = []
        if department_filter and "*" not in department_filter:
            filter_conditions.append(
                FieldCondition(key="department", match=MatchAny(any=department_filter))
            )
        if access_level_filter:
            filter_conditions.append(
                FieldCondition(key="access_level", match=MatchAny(any=access_level_filter))
            )

        results = client.query_points(
            collection_name=settings.qdrant_collection_name,
            query=query_embedding,
            limit=60,                # fetch top-60 chunks, aggregate to doc level
            query_filter=Filter(must=filter_conditions) if filter_conditions else None,
        )

        for point in results.points:
            payload  = point.payload or {}
            doc_id   = payload.get("doc_id", "")
            if not doc_id:
                continue

            if doc_id not in scores:
                scores[doc_id] = {
                    "doc_id":        doc_id,
                    "title":         payload.get("doc_name") or payload.get("title", "Unknown"),
                    "department":    payload.get("department", ""),
                    "file_type":     "",
                    "metadata_score": 0.0,
                    "vector_score":  0.0,
                    "match_reason":  "semantic match",
                }

            # Keep max chunk score as the doc-level vector score
            if point.score > scores[doc_id]["vector_score"]:
                scores[doc_id]["vector_score"] = point.score
                if not scores[doc_id]["match_reason"]:
                    scores[doc_id]["match_reason"] = "semantic match"

    except Exception as e:
        logger.warning("discovery_vector_failed", error=str(e))

    if not scores:
        return []

    # ── C. Combine scores and rank ─────────────────────────────────────────────
    # Weight: metadata (title/desc keyword match) outweighs pure vector similarity.
    # Docs with a title/desc match get 0.65/0.35; pure-vector-only docs need a
    # high vector score (>= 0.60) just to pass the minimum threshold.
    MIN_COMBINED_SCORE = min_score  # caller can lower for fallback discovery
    # GAP_RATIO: only reduce to single candidate when the winner is a clear outlier.
    # Raised from 1.6 → 3.0 to prevent a wrong doc (high generic term overlap)
    # from dropping the correct doc when it only scores moderately higher.
    GAP_RATIO = 3.0

    candidates = []
    for doc_id, info in scores.items():
        m = info["metadata_score"]
        v = info["vector_score"]
        if m > 0:
            combined = 0.35 * m + 0.65 * v
        else:
            combined = 0.85 * v   # pure vector - mild penalty only; content can still win
        if combined >= MIN_COMBINED_SCORE:
            candidates.append({**info, "relevance_score": round(combined, 4)})

    candidates.sort(key=lambda x: x["relevance_score"], reverse=True)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # IDENTIFIER POST-FILTERING
    # If the query contains specific identifiers (error codes, ticket IDs, etc.),
    # we must verify that the candidate documents ACTUALLY contain those identifiers.
    # This prevents generic semantic matches from returning irrelevant documents.
    # ═══════════════════════════════════════════════════════════════════════════
    if identifiers and candidates:
        logger.info(
            "identifier_post_filter_start",
            identifiers=identifiers,
            candidate_count=len(candidates),
        )
        
        # Get chunks for candidate documents to verify identifier presence
        try:
            client = QdrantClient(url=settings.qdrant_url)
            verified_doc_ids = set()
            
            # Get doc_ids from candidates
            candidate_doc_ids = [c["doc_id"] for c in candidates]
            
            # Build filter to get chunks from candidate documents
            filter_condition = Filter(
                must=[
                    FieldCondition(
                        key="doc_id",
                        match=MatchAny(any=candidate_doc_ids)
                    )
                ]
            )
            
            # Scroll through chunks of candidate documents
            offset = None
            while True:
                scroll_results = client.scroll(
                    collection_name=settings.qdrant_collection_name,
                    scroll_filter=filter_condition,
                    limit=100,
                    offset=offset,
                    with_payload=True,
                    with_vectors=False,
                )
                
                points = scroll_results[0] if scroll_results else []
                next_offset = scroll_results[1] if len(scroll_results) > 1 else None
                
                if not points:
                    break
                
                for point in points:
                    payload = point.payload or {}
                    chunk_text = (payload.get("text") or "").upper()
                    doc_id = payload.get("doc_id", "")
                    
                    # Check if ANY identifier appears in this chunk
                    for identifier in identifiers:
                        if identifier in chunk_text:
                            verified_doc_ids.add(doc_id)
                            break
                
                offset = next_offset
                if offset is None:
                    break
            
            # Filter candidates to only those with verified identifier matches
            if verified_doc_ids:
                filtered_candidates = [
                    c for c in candidates if c["doc_id"] in verified_doc_ids
                ]
                logger.info(
                    "identifier_post_filter_complete",
                    identifiers=identifiers,
                    original_count=len(candidates),
                    filtered_count=len(filtered_candidates),
                    verified_docs=list(verified_doc_ids),
                )
                candidates = filtered_candidates
            else:
                # NO Qdrant candidates contain the identifier
                # Fall back to searching Excel files directly
                logger.info(
                    "identifier_no_qdrant_match",
                    identifiers=identifiers,
                    message="No Qdrant chunks contain identifier, searching Excel files",
                )
                
                # Search Excel files for the identifier
                excel_matches = _search_excel_files_for_identifiers(
                    db, identifiers, department_filter
                )
                
                if excel_matches:
                    logger.info(
                        "identifier_excel_match_found",
                        identifiers=identifiers,
                        match_count=len(excel_matches),
                    )
                    return excel_matches[:top_n]
                else:
                    # No matches in either Qdrant or Excel
                    logger.info(
                        "identifier_no_content_match",
                        identifiers=identifiers,
                        message="Identifier not found in any indexed documents or Excel files",
                    )
                    return []
                
        except Exception as e:
            logger.warning("identifier_post_filter_failed", error=str(e))
            # On error, don't filter - let the search proceed with all candidates
    
    elif identifiers and not candidates:
        # Query has identifiers but NO Qdrant results at all
        # Try searching Excel files directly
        logger.info(
            "identifier_no_qdrant_candidates",
            identifiers=identifiers,
            message="No Qdrant candidates, searching Excel files for identifier",
        )
        
        excel_matches = _search_excel_files_for_identifiers(
            db, identifiers, department_filter
        )
        
        if excel_matches:
            logger.info(
                "identifier_excel_only_match",
                identifiers=identifiers,
                match_count=len(excel_matches),
            )
            return excel_matches[:top_n]
        else:
            # No matches anywhere
            return []

    # Gap filter: clear winner → return only the top doc
    if len(candidates) >= 2:
        top    = candidates[0]["relevance_score"]
        second = candidates[1]["relevance_score"]
        if second > 0 and top / second >= GAP_RATIO:
            candidates = candidates[:1]

    return candidates[:top_n]


async def get_all_chunks_for_documents(
    doc_ids: list[str],
    max_chunks_per_doc: int = 50,
) -> list[dict]:
    """
    Retrieve ALL chunks for specified documents without similarity filtering.
    
    Used for summary/comparison where we need full document content,
    not just similar chunks.
    
    Args:
        doc_ids: List of document IDs to retrieve chunks from
        max_chunks_per_doc: Maximum chunks to return per document
        
    Returns:
        List of chunk dictionaries with text, doc_id, doc_name, etc.
    """
    from qdrant_client import QdrantClient
    from qdrant_client.models import Filter, FieldCondition, MatchAny
    
    settings = get_settings()
    logger.info("get_all_chunks_for_documents", doc_ids=doc_ids, max_per_doc=max_chunks_per_doc, 
                qdrant_url=settings.qdrant_url, collection=settings.qdrant_collection_name)
    
    if not doc_ids:
        logger.warning("get_all_chunks_called_with_empty_doc_ids")
        return []
    
    try:
        client = QdrantClient(url=settings.qdrant_url)
        collection_name = settings.qdrant_collection_name
        
        # Build filter for document IDs
        filter_condition = Filter(
            must=[
                FieldCondition(
                    key="doc_id",
                    match=MatchAny(any=doc_ids)
                )
            ]
        )
        
        logger.info("scrolling_qdrant", collection=collection_name, filter_doc_ids=doc_ids)
        
        # Scroll through all matching points (no vector similarity)
        all_chunks = []
        offset = None
        max_iterations = 50  # Safety limit to prevent infinite loops
        iteration = 0
        
        while iteration < max_iterations:
            iteration += 1
            results = client.scroll(
                collection_name=collection_name,
                scroll_filter=filter_condition,
                limit=100,
                offset=offset,
                with_payload=True,
                with_vectors=False,  # Don't need vectors for summary
            )
            
            # Extract points and next offset from results
            points, next_offset = results if isinstance(results, tuple) else (results, None)
            
            if not points:
                break  # No more results
            
            # Process each point
            for point in points:
                payload = point.payload or {}
                chunk = {
                    "id": str(point.id),
                    "text": payload.get("text", ""),
                    "doc_id": payload.get("doc_id", ""),
                    "doc_name": payload.get("doc_name", ""),
                    "chunk_index": payload.get("chunk_index", 0),
                    "page_number": payload.get("page_number"),
                    "section": payload.get("section", ""),
                }
                all_chunks.append(chunk)
            
            # Update offset for next iteration
            offset = next_offset
            if offset is None:
                break  # No more pages
        
        # Limit chunks per document if needed
        if max_chunks_per_doc:
            from collections import defaultdict
            chunks_by_doc = defaultdict(list)
            for chunk in all_chunks:
                chunks_by_doc[chunk["doc_id"]].append(chunk)
            
            limited_chunks = []
            for doc_id, chunks in chunks_by_doc.items():
                # Sort by chunk_index and take first N
                sorted_chunks = sorted(chunks, key=lambda x: x.get("chunk_index", 0))
                limited_chunks.extend(sorted_chunks[:max_chunks_per_doc])
            all_chunks = limited_chunks
            
        logger.info("retrieved_all_chunks", total=len(all_chunks), doc_ids=doc_ids)
        return all_chunks
        
    except Exception as e:
        logger.error("get_all_chunks_failed", error=str(e), doc_ids=doc_ids, exc_info=True)
        return []
