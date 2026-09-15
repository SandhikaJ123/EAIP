#!/usr/bin/env python3
"""
GraphRAG Knowledge Graph Builder

Extracts entities and relationships from all indexed documents
and builds the knowledge graph.

Usage:
    python scripts/build_knowledge_graph.py [--doc-id DOC_ID] [--max-chunks N]

Options:
    --doc-id: Process only a specific document
    --max-chunks: Maximum chunks per document (default: 15)
    --stats: Just show graph statistics
"""

import argparse
import asyncio
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent / "agent" / "src"))

from eaip.db.database import SessionLocal
from eaip.db.models import Document
from eaip.core.graphrag import (
    get_knowledge_graph,
    get_graph_stats,
    process_document_for_graph,
)


async def build_graph(doc_id: str = None, max_chunks: int = 15):
    """Build knowledge graph by processing documents."""
    db = SessionLocal()
    
    try:
        # Get documents to process
        query = db.query(Document).filter(Document.status == "indexed")
        
        if doc_id:
            query = query.filter(Document.doc_id == doc_id)
        
        documents = query.all()
        
        if not documents:
            print("No indexed documents found.")
            return
        
        print(f"Processing {len(documents)} documents...")
        print("-" * 60)
        
        total_entities = 0
        total_relationships = 0
        total_cost = 0.0
        
        for i, doc in enumerate(documents, 1):
            print(f"\n[{i}/{len(documents)}] {doc.title[:50]}...")
            
            # Get chunks from Qdrant
            from qdrant_client import QdrantClient
            from eaip.config import get_settings
            
            settings = get_settings()
            client = QdrantClient(url=settings.qdrant_url)
            
            # Scroll through document chunks
            chunks = []
            offset = None
            while True:
                results = client.scroll(
                    collection_name=settings.qdrant_collection_name,
                    scroll_filter={
                        "must": [
                            {"key": "doc_id", "match": {"value": doc.doc_id}}
                        ]
                    },
                    limit=100,
                    offset=offset,
                    with_payload=True,
                )
                
                points, offset = results
                if not points:
                    break
                
                for point in points:
                    chunks.append({
                        "text": point.payload.get("text", ""),
                        "id": str(point.id),
                    })
            
            if not chunks:
                print(f"  No chunks found, skipping...")
                continue
            
            print(f"  Found {len(chunks)} chunks")
            
            # Process document
            entities, relationships, cost = await process_document_for_graph(
                doc_id=doc.doc_id,
                doc_title=doc.title,
                chunks=chunks,
                max_chunks=max_chunks,
            )
            
            total_entities += entities
            total_relationships += relationships
            total_cost += cost
            
            print(f"  Extracted: {entities} entities, {relationships} relationships")
        
        print("\n" + "=" * 60)
        print("Graph Building Complete!")
        print("=" * 60)
        print(f"Total entities:      {total_entities}")
        print(f"Total relationships: {total_relationships}")
        print(f"Total cost:          ${total_cost:.4f}")
        
        # Show final stats
        stats = get_graph_stats()
        print(f"\nGraph Statistics:")
        print(f"  Total nodes: {stats['total_nodes']}")
        print(f"  Total edges: {stats['total_edges']}")
        print(f"  Entity types: {stats['entity_counts']}")
        
    finally:
        db.close()


def show_stats():
    """Show current graph statistics."""
    stats = get_graph_stats()
    
    print("=" * 60)
    print("Knowledge Graph Statistics")
    print("=" * 60)
    print(f"Total nodes:   {stats['total_nodes']}")
    print(f"Total edges:   {stats['total_edges']}")
    print(f"Loaded:        {stats['loaded']}")
    
    if stats['entity_counts']:
        print("\nEntity type breakdown:")
        for entity_type, count in sorted(stats['entity_counts'].items()):
            print(f"  {entity_type}: {count}")
    else:
        print("\nNo entities in graph yet.")


def main():
    parser = argparse.ArgumentParser(
        description="Build knowledge graph from indexed documents"
    )
    parser.add_argument(
        "--doc-id",
        type=str,
        help="Process only a specific document",
    )
    parser.add_argument(
        "--max-chunks",
        type=int,
        default=15,
        help="Maximum chunks per document (default: 15)",
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="Just show graph statistics",
    )
    
    args = parser.parse_args()
    
    if args.stats:
        show_stats()
        return 0
    
    print("=" * 60)
    print("Phase 9: GraphRAG Knowledge Graph Builder")
    print("=" * 60)
    
    asyncio.run(build_graph(doc_id=args.doc_id, max_chunks=args.max_chunks))
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
