"""
EAIP Document Relationships — Phase 10

Builds and queries document relationship graphs.
Finds related documents based on content similarity and references.
"""

from typing import Optional
import structlog
import networkx as nx
from sqlalchemy.orm import Session

logger = structlog.get_logger()


class DocumentGraph:
    """In-memory document relationship graph."""
    
    def __init__(self):
        self.graph = nx.Graph()
        self.nodes = set()
        self.edges = []
    
    def add_document(self, doc_id: str, metadata: dict = None):
        """Add a document node."""
        self.graph.add_node(doc_id, **(metadata or {}))
        self.nodes.add(doc_id)
    
    def add_relationship(self, doc1: str, doc2: str, relationship_type: str, weight: float = 1.0):
        """Add relationship between documents."""
        self.graph.add_edge(doc1, doc2, type=relationship_type, weight=weight)
        self.edges.append((doc1, doc2, relationship_type))
    
    def get_related(self, doc_id: str, max_depth: int = 2) -> list[dict]:
        """Get documents related to the given document."""
        if doc_id not in self.graph:
            return []
        
        related = []
        visited = {doc_id}
        
        # BFS to find related documents
        current_level = [doc_id]
        for depth in range(max_depth):
            next_level = []
            for node in current_level:
                for neighbor in self.graph.neighbors(node):
                    if neighbor not in visited:
                        visited.add(neighbor)
                        edge_data = self.graph.edges[node, neighbor]
                        related.append({
                            "doc_id": neighbor,
                            "relationship": edge_data.get("type", "related"),
                            "depth": depth + 1,
                            "weight": edge_data.get("weight", 1.0),
                        })
                        next_level.append(neighbor)
            current_level = next_level
        
        return sorted(related, key=lambda x: (-x["weight"], x["depth"]))


# Global graph instance
_document_graph: Optional[DocumentGraph] = None


def get_document_graph() -> DocumentGraph:
    """Get or create the document graph."""
    global _document_graph
    if _document_graph is None:
        _document_graph = DocumentGraph()
    return _document_graph


def build_document_graph(db: Session) -> DocumentGraph:
    """
    Build document relationship graph from database.
    
    Relationships are based on:
    - Same department/category
    - Similar content (via embeddings)
    - Explicit references
    """
    from ..db.models import Document
    
    graph = get_document_graph()
    
    try:
        documents = db.query(Document).filter(Document.status == "indexed").all()
        
        # Add all documents as nodes
        for doc in documents:
            graph.add_document(doc.doc_id, {
                "title": doc.title,
                "department": doc.department,
                "category": doc.category,
            })
        
        # Create relationships based on department/category
        for i, doc1 in enumerate(documents):
            for doc2 in documents[i+1:]:
                weight = 0.0
                rel_type = None
                
                # Same department
                if doc1.department and doc1.department == doc2.department:
                    weight += 0.5
                    rel_type = "same_department"
                
                # Same category
                if doc1.category and doc1.category == doc2.category:
                    weight += 0.3
                    rel_type = rel_type or "same_category"
                
                if weight > 0:
                    graph.add_relationship(doc1.doc_id, doc2.doc_id, rel_type, weight)
        
        logger.info("document_graph_built", nodes=len(graph.nodes), edges=len(graph.edges))
        return graph
        
    except Exception as e:
        logger.error("document_graph_build_failed", error=str(e))
        return graph


def get_related_documents(db: Session, doc_id: str, limit: int = 5) -> list[dict]:
    """
    Get documents related to the given document.
    
    Args:
        db: Database session
        doc_id: Document ID to find relations for
        limit: Maximum number of results
        
    Returns:
        List of related document info
    """
    graph = get_document_graph()
    
    # Build graph if empty
    if not graph.nodes:
        build_document_graph(db)
    
    related = graph.get_related(doc_id, max_depth=2)
    
    # Enrich with document titles
    from ..db.models import Document
    
    result = []
    for rel in related[:limit]:
        doc = db.query(Document).filter(Document.doc_id == rel["doc_id"]).first()
        if doc:
            result.append({
                "doc_id": rel["doc_id"],
                "title": doc.title,
                "relationship": rel["relationship"],
                "weight": rel["weight"],
            })
    
    return result
