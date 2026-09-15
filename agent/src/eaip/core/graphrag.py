"""
GraphRAG - Knowledge Graph over Vector Index (Phase 9)

Implements entity-relationship graph for multi-hop reasoning:
1. Entity extraction at ingest time (people, products, policies, amounts, regulations)
2. NetworkX-based graph storage
3. Relationship linking across documents
4. Graph traversal for augmenting vector search results

Target: Answer multi-hop questions that flat chunk retrieval cannot handle.
Examples:
- "Who approved the policy that mentions X regulation?"
- "What products are mentioned in documents written by Y?"
- "Find all policies related to the same topic as document Z"
"""

import json
import pickle
import structlog
from datetime import datetime
from pathlib import Path
from typing import Optional, Any
from dataclasses import dataclass, field

import networkx as nx

from .llm_client import call_haiku, LLMMessage

logger = structlog.get_logger()

# Graph storage path
GRAPH_DIR = Path("data/graph")
GRAPH_PATH = GRAPH_DIR / "knowledge_graph.pkl"

# Entity types
ENTITY_TYPES = [
    "PERSON",       # People mentioned (authors, approvers, contacts)
    "PRODUCT",      # Products, services, systems
    "POLICY",       # Policies, procedures, guidelines
    "REGULATION",   # Compliance references, RBI guidelines, etc.
    "ORGANIZATION", # Companies, departments, teams
    "AMOUNT",       # Financial amounts, thresholds
    "DATE",         # Important dates, deadlines
    "DOCUMENT",     # Referenced documents
]

# Relationship types
RELATIONSHIP_TYPES = [
    "MENTIONS",           # Document mentions entity
    "AUTHORED_BY",        # Document authored by person
    "APPROVED_BY",        # Document/policy approved by person
    "REFERENCES",         # Entity references another entity
    "PART_OF",            # Entity is part of another
    "RELATED_TO",         # General relationship
    "IMPLEMENTS",         # Policy implements regulation
    "OWNED_BY",           # Product owned by organization
    "HAS_VALUE",          # Entity has numeric value
    "EFFECTIVE_DATE",     # Policy/document has effective date
]


@dataclass
class Entity:
    """Extracted entity from document."""
    id: str
    name: str
    type: str
    doc_id: str
    chunk_id: Optional[str] = None
    context: Optional[str] = None  # Surrounding text
    confidence: float = 0.8
    metadata: dict = field(default_factory=dict)


@dataclass
class Relationship:
    """Relationship between two entities."""
    source_id: str
    target_id: str
    type: str
    doc_id: str
    confidence: float = 0.8
    metadata: dict = field(default_factory=dict)


class KnowledgeGraph:
    """
    NetworkX-based knowledge graph for entity-relationship storage.
    
    Provides methods for:
    - Adding entities and relationships
    - Querying entities by type or name
    - Graph traversal for multi-hop queries
    - Persistence to disk
    """
    
    def __init__(self):
        self.graph = nx.MultiDiGraph()  # Directed graph with multiple edges
        self._loaded = False
    
    def load(self) -> bool:
        """Load graph from disk."""
        try:
            if GRAPH_PATH.exists():
                with open(GRAPH_PATH, "rb") as f:
                    data = pickle.load(f)
                    self.graph = data.get("graph", nx.MultiDiGraph())
                    self._loaded = True
                    logger.info(
                        "knowledge_graph_loaded",
                        nodes=self.graph.number_of_nodes(),
                        edges=self.graph.number_of_edges(),
                    )
                    return True
            else:
                self._loaded = True  # Mark as "loaded" even if empty
                return True
        except Exception as e:
            logger.error("knowledge_graph_load_failed", error=str(e))
            self.graph = nx.MultiDiGraph()
            self._loaded = True
            return False
    
    def save(self) -> bool:
        """Save graph to disk."""
        try:
            GRAPH_DIR.mkdir(parents=True, exist_ok=True)
            with open(GRAPH_PATH, "wb") as f:
                pickle.dump({
                    "graph": self.graph,
                    "saved_at": datetime.utcnow().isoformat(),
                }, f)
            logger.info(
                "knowledge_graph_saved",
                nodes=self.graph.number_of_nodes(),
                edges=self.graph.number_of_edges(),
            )
            return True
        except Exception as e:
            logger.error("knowledge_graph_save_failed", error=str(e))
            return False
    
    def add_entity(self, entity: Entity) -> None:
        """Add an entity node to the graph."""
        self.graph.add_node(
            entity.id,
            name=entity.name,
            type=entity.type,
            doc_id=entity.doc_id,
            chunk_id=entity.chunk_id,
            context=entity.context,
            confidence=entity.confidence,
            metadata=entity.metadata,
            node_type="entity",
        )
    
    def add_relationship(self, rel: Relationship) -> None:
        """Add a relationship edge to the graph."""
        self.graph.add_edge(
            rel.source_id,
            rel.target_id,
            rel_type=rel.type,
            doc_id=rel.doc_id,
            confidence=rel.confidence,
            metadata=rel.metadata,
        )
    
    def get_entity(self, entity_id: str) -> Optional[dict]:
        """Get entity by ID."""
        if self.graph.has_node(entity_id):
            return dict(self.graph.nodes[entity_id])
        return None
    
    def find_entities_by_name(
        self,
        name: str,
        entity_type: Optional[str] = None,
        fuzzy: bool = True,
    ) -> list[dict]:
        """
        Find entities by name.
        
        Args:
            name: Entity name to search
            entity_type: Optional filter by type
            fuzzy: Allow partial name matching
            
        Returns:
            List of matching entities
        """
        name_lower = name.lower()
        results = []
        
        for node_id, data in self.graph.nodes(data=True):
            if data.get("node_type") != "entity":
                continue
            
            node_name = data.get("name", "").lower()
            
            # Type filter
            if entity_type and data.get("type") != entity_type:
                continue
            
            # Name matching
            if fuzzy:
                if name_lower in node_name or node_name in name_lower:
                    results.append({"id": node_id, **data})
            else:
                if name_lower == node_name:
                    results.append({"id": node_id, **data})
        
        return results
    
    def get_related_entities(
        self,
        entity_id: str,
        hops: int = 2,
        relationship_types: Optional[list[str]] = None,
    ) -> list[dict]:
        """
        Get entities related to a given entity within N hops.
        
        This enables multi-hop reasoning.
        
        Args:
            entity_id: Starting entity ID
            hops: Maximum traversal depth
            relationship_types: Filter by relationship types
            
        Returns:
            List of related entities with path info
        """
        if not self.graph.has_node(entity_id):
            return []
        
        related = []
        visited = {entity_id}
        
        # BFS traversal
        queue = [(entity_id, 0, [])]  # (node_id, depth, path)
        
        while queue:
            current_id, depth, path = queue.pop(0)
            
            if depth >= hops:
                continue
            
            # Get neighbors (both directions)
            for neighbor in self.graph.neighbors(current_id):
                if neighbor in visited:
                    continue
                
                # Check relationship type filter
                edges = self.graph.get_edge_data(current_id, neighbor)
                if edges:
                    for edge_key, edge_data in edges.items():
                        if relationship_types and edge_data.get("rel_type") not in relationship_types:
                            continue
                        
                        visited.add(neighbor)
                        
                        node_data = dict(self.graph.nodes[neighbor])
                        new_path = path + [{
                            "from": current_id,
                            "to": neighbor,
                            "rel_type": edge_data.get("rel_type"),
                        }]
                        
                        related.append({
                            "id": neighbor,
                            "depth": depth + 1,
                            "path": new_path,
                            **node_data,
                        })
                        
                        queue.append((neighbor, depth + 1, new_path))
            
            # Also check predecessors (incoming edges)
            for predecessor in self.graph.predecessors(current_id):
                if predecessor in visited:
                    continue
                
                edges = self.graph.get_edge_data(predecessor, current_id)
                if edges:
                    for edge_key, edge_data in edges.items():
                        if relationship_types and edge_data.get("rel_type") not in relationship_types:
                            continue
                        
                        visited.add(predecessor)
                        
                        node_data = dict(self.graph.nodes[predecessor])
                        new_path = path + [{
                            "from": predecessor,
                            "to": current_id,
                            "rel_type": edge_data.get("rel_type"),
                        }]
                        
                        related.append({
                            "id": predecessor,
                            "depth": depth + 1,
                            "path": new_path,
                            **node_data,
                        })
                        
                        queue.append((predecessor, depth + 1, new_path))
        
        return related
    
    def get_document_entities(self, doc_id: str) -> list[dict]:
        """Get all entities from a specific document."""
        entities = []
        for node_id, data in self.graph.nodes(data=True):
            if data.get("node_type") == "entity" and data.get("doc_id") == doc_id:
                entities.append({"id": node_id, **data})
        return entities
    
    def get_entity_documents(
        self,
        entity_ids: list[str],
    ) -> list[str]:
        """
        Get document IDs that contain any of the given entities.
        
        Useful for augmenting vector search with graph-related documents.
        """
        doc_ids = set()
        
        for entity_id in entity_ids:
            if self.graph.has_node(entity_id):
                data = self.graph.nodes[entity_id]
                if data.get("doc_id"):
                    doc_ids.add(data["doc_id"])
        
        return list(doc_ids)
    
    def remove_document_entities(self, doc_id: str) -> int:
        """Remove all entities from a document (for re-indexing)."""
        nodes_to_remove = [
            node_id for node_id, data in self.graph.nodes(data=True)
            if data.get("doc_id") == doc_id
        ]
        
        for node_id in nodes_to_remove:
            self.graph.remove_node(node_id)
        
        return len(nodes_to_remove)
    
    def get_stats(self) -> dict:
        """Get graph statistics."""
        entity_counts = {}
        for node_id, data in self.graph.nodes(data=True):
            if data.get("node_type") == "entity":
                entity_type = data.get("type", "UNKNOWN")
                entity_counts[entity_type] = entity_counts.get(entity_type, 0) + 1
        
        return {
            "total_nodes": self.graph.number_of_nodes(),
            "total_edges": self.graph.number_of_edges(),
            "entity_counts": entity_counts,
            "loaded": self._loaded,
        }


# Global graph instance
_graph: Optional[KnowledgeGraph] = None


def get_knowledge_graph() -> KnowledgeGraph:
    """Get or initialize the global knowledge graph."""
    global _graph
    
    if _graph is None:
        _graph = KnowledgeGraph()
        _graph.load()
    
    return _graph


# ═══════════════════════════════════════════════════════════════════════════════
# ENTITY EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════


async def extract_entities_from_chunk(
    chunk_text: str,
    doc_id: str,
    chunk_id: str,
    doc_title: Optional[str] = None,
) -> tuple[list[Entity], float]:
    """
    Extract entities from a document chunk using LLM.
    
    Args:
        chunk_text: Text chunk to extract from
        doc_id: Document ID
        chunk_id: Chunk ID
        doc_title: Optional document title for context
        
    Returns:
        (list of entities, LLM cost)
    """
    prompt = f"""Extract named entities from this document chunk.

Document: {doc_title or 'Unknown'}
Text:
{chunk_text[:3000]}

Extract entities of these types:
- PERSON: Names of people mentioned (authors, approvers, contacts)
- PRODUCT: Products, services, systems, tools mentioned
- POLICY: Policy names, procedures, guidelines referenced
- REGULATION: Compliance references, RBI guidelines, legal citations
- ORGANIZATION: Company names, departments, teams
- AMOUNT: Significant financial amounts or thresholds
- DATE: Important dates, deadlines, effective dates
- DOCUMENT: Other documents referenced

Return JSON array only. Each entity should have:
- "name": exact text as it appears
- "type": one of the entity types above
- "context": brief context (5-10 words around the entity)

Example output:
[
  {{"name": "John Smith", "type": "PERSON", "context": "approved by John Smith on"}},
  {{"name": "Anti-Money Laundering Policy", "type": "POLICY", "context": "refer to the Anti-Money Laundering Policy section 3"}}
]

Only extract clearly identifiable entities. Skip generic terms.
If no entities found, return: []

JSON array only:"""

    try:
        messages = [LLMMessage(role="user", content=prompt)]
        response, cost = await call_haiku(messages, max_tokens=500, temperature=0.1)
        
        # Parse JSON
        response = response.strip()
        if response.startswith("```"):
            lines = response.split("\n")
            response = "\n".join(lines[1:-1])
        
        raw_entities = json.loads(response)
        
        if not isinstance(raw_entities, list):
            return [], cost
        
        # Convert to Entity objects
        entities = []
        for raw in raw_entities:
            if not isinstance(raw, dict):
                continue
            
            name = raw.get("name", "").strip()
            entity_type = raw.get("type", "").upper()
            
            if not name or entity_type not in ENTITY_TYPES:
                continue
            
            # Create unique ID from name and type
            entity_id = f"{entity_type}:{name.lower().replace(' ', '_')}"
            
            entities.append(Entity(
                id=entity_id,
                name=name,
                type=entity_type,
                doc_id=doc_id,
                chunk_id=chunk_id,
                context=raw.get("context", ""),
                confidence=0.8,
            ))
        
        logger.debug(
            "entities_extracted",
            doc_id=doc_id,
            chunk_id=chunk_id,
            count=len(entities),
        )
        
        return entities, cost
        
    except json.JSONDecodeError as e:
        logger.warning("entity_extraction_json_error", error=str(e))
        return [], 0.0
    except Exception as e:
        logger.error("entity_extraction_failed", error=str(e))
        return [], 0.0


async def extract_relationships(
    entities: list[Entity],
    chunk_text: str,
    doc_id: str,
) -> tuple[list[Relationship], float]:
    """
    Extract relationships between entities in a chunk.
    
    Args:
        entities: Entities already extracted from the chunk
        chunk_text: Original chunk text
        doc_id: Document ID
        
    Returns:
        (list of relationships, LLM cost)
    """
    if len(entities) < 2:
        return [], 0.0
    
    # Build entity list for prompt
    entity_list = "\n".join([
        f"- {e.name} ({e.type})"
        for e in entities
    ])
    
    prompt = f"""Given these entities extracted from a document:
{entity_list}

And the document text:
{chunk_text[:2000]}

Identify relationships between the entities.

Relationship types:
- AUTHORED_BY: Document/content authored by person
- APPROVED_BY: Document/policy approved by person
- REFERENCES: Entity references another entity
- PART_OF: Entity is part of another
- IMPLEMENTS: Policy implements regulation
- OWNED_BY: Product/system owned by organization
- RELATED_TO: General relationship

Return JSON array only. Each relationship:
- "source": source entity name (exact match from list)
- "target": target entity name (exact match from list)
- "type": relationship type from list above

Example:
[
  {{"source": "John Smith", "target": "Anti-Money Laundering Policy", "type": "APPROVED_BY"}}
]

Only include clear, explicit relationships from the text.
If no relationships found, return: []

JSON array only:"""

    try:
        messages = [LLMMessage(role="user", content=prompt)]
        response, cost = await call_haiku(messages, max_tokens=300, temperature=0.1)
        
        # Parse JSON
        response = response.strip()
        if response.startswith("```"):
            lines = response.split("\n")
            response = "\n".join(lines[1:-1])
        
        raw_rels = json.loads(response)
        
        if not isinstance(raw_rels, list):
            return [], cost
        
        # Build name-to-entity map
        name_to_entity = {e.name.lower(): e for e in entities}
        
        # Convert to Relationship objects
        relationships = []
        for raw in raw_rels:
            if not isinstance(raw, dict):
                continue
            
            source_name = raw.get("source", "").lower()
            target_name = raw.get("target", "").lower()
            rel_type = raw.get("type", "").upper()
            
            # Validate entities and relationship type
            source_entity = name_to_entity.get(source_name)
            target_entity = name_to_entity.get(target_name)
            
            if not source_entity or not target_entity:
                continue
            
            if rel_type not in RELATIONSHIP_TYPES:
                rel_type = "RELATED_TO"
            
            relationships.append(Relationship(
                source_id=source_entity.id,
                target_id=target_entity.id,
                type=rel_type,
                doc_id=doc_id,
                confidence=0.75,
            ))
        
        logger.debug(
            "relationships_extracted",
            doc_id=doc_id,
            count=len(relationships),
        )
        
        return relationships, cost
        
    except json.JSONDecodeError as e:
        logger.warning("relationship_extraction_json_error", error=str(e))
        return [], 0.0
    except Exception as e:
        logger.error("relationship_extraction_failed", error=str(e))
        return [], 0.0


async def process_document_for_graph(
    doc_id: str,
    doc_title: str,
    chunks: list[dict],
    max_chunks: int = 20,
) -> tuple[int, int, float]:
    """
    Process a document to extract entities and relationships for the graph.
    
    This should be called during document ingestion.
    
    Args:
        doc_id: Document ID
        doc_title: Document title
        chunks: List of chunk dicts with 'text' and 'id' keys
        max_chunks: Maximum chunks to process (cost control)
        
    Returns:
        (entities_added, relationships_added, total_cost)
    """
    graph = get_knowledge_graph()
    
    # Remove existing entities for this document (re-indexing)
    graph.remove_document_entities(doc_id)
    
    # Add document node
    doc_entity = Entity(
        id=f"DOC:{doc_id}",
        name=doc_title,
        type="DOCUMENT",
        doc_id=doc_id,
        confidence=1.0,
    )
    graph.add_entity(doc_entity)
    
    total_entities = 0
    total_relationships = 0
    total_cost = 0.0
    
    # Process chunks
    for chunk in chunks[:max_chunks]:
        chunk_text = chunk.get("text", "")
        chunk_id = chunk.get("id", "")
        
        if not chunk_text or len(chunk_text) < 50:
            continue
        
        # Extract entities
        entities, entity_cost = await extract_entities_from_chunk(
            chunk_text=chunk_text,
            doc_id=doc_id,
            chunk_id=chunk_id,
            doc_title=doc_title,
        )
        total_cost += entity_cost
        
        # Add entities to graph
        for entity in entities:
            graph.add_entity(entity)
            
            # Link entity to document
            graph.add_relationship(Relationship(
                source_id=doc_entity.id,
                target_id=entity.id,
                type="MENTIONS",
                doc_id=doc_id,
            ))
            total_entities += 1
        
        # Extract relationships between entities
        if len(entities) >= 2:
            relationships, rel_cost = await extract_relationships(
                entities=entities,
                chunk_text=chunk_text,
                doc_id=doc_id,
            )
            total_cost += rel_cost
            
            for rel in relationships:
                graph.add_relationship(rel)
                total_relationships += 1
    
    # Save graph
    graph.save()
    
    logger.info(
        "document_graph_processed",
        doc_id=doc_id,
        entities=total_entities,
        relationships=total_relationships,
        cost=total_cost,
    )
    
    return total_entities, total_relationships, total_cost


# ═══════════════════════════════════════════════════════════════════════════════
# GRAPH-AUGMENTED SEARCH
# ═══════════════════════════════════════════════════════════════════════════════


async def resolve_query_entities(query: str) -> tuple[list[str], float]:
    """
    Resolve entities mentioned in a query.
    
    Args:
        query: User query
        
    Returns:
        (list of entity IDs found, LLM cost)
    """
    prompt = f"""Extract entity names from this query that might be in a knowledge base.

Query: {query}

Look for:
- Person names
- Product/system names
- Policy names
- Organization names
- Specific document names

Return JSON array of entity names only. Example: ["John Smith", "AML Policy"]
If no specific entities found, return: []

JSON array only:"""

    try:
        messages = [LLMMessage(role="user", content=prompt)]
        response, cost = await call_haiku(messages, max_tokens=100, temperature=0.1)
        
        # Parse JSON
        response = response.strip()
        if response.startswith("```"):
            lines = response.split("\n")
            response = "\n".join(lines[1:-1])
        
        entity_names = json.loads(response)
        
        if not isinstance(entity_names, list):
            return [], cost
        
        # Find matching entities in graph
        graph = get_knowledge_graph()
        found_ids = []
        
        for name in entity_names:
            if not isinstance(name, str):
                continue
            
            matches = graph.find_entities_by_name(name, fuzzy=True)
            for match in matches:
                if match.get("id"):
                    found_ids.append(match["id"])
        
        logger.debug(
            "query_entities_resolved",
            query=query[:50],
            entity_names=entity_names,
            found_ids=found_ids,
        )
        
        return found_ids, cost
        
    except Exception as e:
        logger.warning("query_entity_resolution_failed", error=str(e))
        return [], 0.0


def get_graph_augmented_chunks(
    entity_ids: list[str],
    hops: int = 2,
) -> list[dict]:
    """
    Get chunks related to entities via graph traversal.
    
    This augments vector search results with graph-connected chunks.
    
    Args:
        entity_ids: Entity IDs to expand from
        hops: Maximum traversal depth
        
    Returns:
        List of chunk metadata dicts with 'doc_id', 'chunk_id', 'graph_path'
    """
    if not entity_ids:
        return []
    
    graph = get_knowledge_graph()
    augmented = []
    seen_chunks = set()
    
    for entity_id in entity_ids:
        # Get related entities
        related = graph.get_related_entities(entity_id, hops=hops)
        
        for rel_entity in related:
            chunk_id = rel_entity.get("chunk_id")
            doc_id = rel_entity.get("doc_id")
            
            if not doc_id:
                continue
            
            # Track unique chunks
            chunk_key = f"{doc_id}:{chunk_id}" if chunk_id else doc_id
            if chunk_key in seen_chunks:
                continue
            seen_chunks.add(chunk_key)
            
            augmented.append({
                "doc_id": doc_id,
                "chunk_id": chunk_id,
                "entity_id": rel_entity.get("id"),
                "entity_name": rel_entity.get("name"),
                "entity_type": rel_entity.get("type"),
                "graph_depth": rel_entity.get("depth", 1),
                "graph_path": rel_entity.get("path", []),
                "from_graph": True,
            })
    
    logger.debug(
        "graph_augmented_chunks",
        entity_count=len(entity_ids),
        augmented_count=len(augmented),
    )
    
    return augmented


async def augment_search_with_graph(
    query: str,
    vector_results: list[dict],
    hops: int = 2,
) -> tuple[list[dict], float]:
    """
    Augment vector search results with graph-connected chunks.
    
    This is the main integration point with hybrid_search.py
    
    Args:
        query: Original query
        vector_results: Results from vector search
        hops: Graph traversal depth
        
    Returns:
        (augmented results list, LLM cost)
    """
    # Resolve entities in query
    entity_ids, cost = await resolve_query_entities(query)
    
    if not entity_ids:
        return vector_results, cost
    
    # Get graph-connected chunks
    graph_chunks = get_graph_augmented_chunks(entity_ids, hops=hops)
    
    if not graph_chunks:
        return vector_results, cost
    
    # Merge with vector results (avoid duplicates)
    existing_doc_chunks = {
        (r.get("doc_id"), r.get("chunk_id"))
        for r in vector_results
    }
    
    augmented = list(vector_results)
    
    for gc in graph_chunks:
        key = (gc.get("doc_id"), gc.get("chunk_id"))
        if key not in existing_doc_chunks:
            # Add with lower score since it's graph-based
            gc["vector_score"] = 0.5  # Base score for graph results
            gc["rrf_score"] = 0.3
            augmented.append(gc)
            existing_doc_chunks.add(key)
    
    logger.info(
        "search_augmented_with_graph",
        original_count=len(vector_results),
        graph_count=len(graph_chunks),
        final_count=len(augmented),
    )
    
    return augmented, cost


def get_graph_stats() -> dict:
    """Get knowledge graph statistics."""
    graph = get_knowledge_graph()
    return graph.get_stats()
