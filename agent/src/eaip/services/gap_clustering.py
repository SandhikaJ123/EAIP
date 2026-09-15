"""
Gap Clustering Service

From AGENT.md §19 P7:
- Weekly Celery task
- Cluster training_queue.query_raw with embeddings
- Surface common gaps to admin dashboard

Helps identify patterns in queries that EAIP struggles to answer.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import uuid4

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..db.models import TrainingQueue
from tasks.celery_app import app

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class QueryCluster(BaseModel):
    """A cluster of similar queries."""
    
    cluster_id: str
    label: str  # Auto-generated or admin-assigned label
    representative_query: str  # Most central query in cluster
    query_count: int
    queries: list[str]
    avg_confidence: float
    departments: list[str]
    created_at: datetime


class GapAnalysisResult(BaseModel):
    """Result of gap clustering analysis."""
    
    period_start: datetime
    period_end: datetime
    total_gaps: int
    clusters: list[QueryCluster]
    unclustered_count: int
    recommended_actions: list[str]


# ═══════════════════════════════════════════════════════════════════════════════
# EMBEDDING AND CLUSTERING
# ═══════════════════════════════════════════════════════════════════════════════


async def embed_queries(queries: list[str]) -> list[list[float]]:
    """
    Embed queries using Cohere.
    
    Uses search_query mode for query embeddings.
    """
    import cohere
    
    if not queries:
        return []
    
    try:
        co = cohere.Client(settings.cohere_api_key)
        
        response = co.embed(
            texts=queries,
            model=settings.cohere_embed_model,
            input_type="search_query",
        )
        
        return response.embeddings
    
    except Exception as e:
        logger.error("embedding_failed", error=str(e))
        return []


def cluster_embeddings(
    embeddings: list[list[float]],
    queries: list[str],
    n_clusters: int = 10,
    min_cluster_size: int = 3,
) -> list[list[int]]:
    """
    Cluster embeddings using K-means or HDBSCAN.
    
    Returns list of cluster assignments.
    """
    import numpy as np
    
    if len(embeddings) < min_cluster_size:
        return [[i] for i in range(len(embeddings))]
    
    try:
        from sklearn.cluster import KMeans
        
        # Adjust n_clusters based on data size
        n_clusters = min(n_clusters, len(embeddings) // min_cluster_size)
        n_clusters = max(n_clusters, 1)
        
        embeddings_array = np.array(embeddings)
        
        kmeans = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
        labels = kmeans.fit_predict(embeddings_array)
        
        # Group queries by cluster
        clusters = [[] for _ in range(n_clusters)]
        for idx, label in enumerate(labels):
            clusters[label].append(idx)
        
        # Filter out small clusters
        clusters = [c for c in clusters if len(c) >= min_cluster_size]
        
        return clusters
    
    except ImportError:
        logger.warning("sklearn_not_available_for_clustering")
        # Fall back to no clustering
        return [[i] for i in range(len(embeddings))]
    except Exception as e:
        logger.error("clustering_failed", error=str(e))
        return [[i] for i in range(len(embeddings))]


def find_representative_query(
    cluster_indices: list[int],
    embeddings: list[list[float]],
    queries: list[str],
) -> str:
    """
    Find the most representative query in a cluster.
    
    Uses the query closest to the cluster centroid.
    """
    import numpy as np
    
    if len(cluster_indices) == 1:
        return queries[cluster_indices[0]]
    
    cluster_embeddings = np.array([embeddings[i] for i in cluster_indices])
    centroid = np.mean(cluster_embeddings, axis=0)
    
    # Find closest to centroid
    distances = np.linalg.norm(cluster_embeddings - centroid, axis=1)
    closest_idx = cluster_indices[np.argmin(distances)]
    
    return queries[closest_idx]


def generate_cluster_label(queries: list[str]) -> str:
    """
    Generate a label for a cluster based on common words.
    
    Simple approach: find most common meaningful words.
    """
    import re
    from collections import Counter
    
    # Tokenize and count words
    words = []
    stop_words = {"the", "a", "an", "is", "are", "was", "were", "what", "how", "why",
                  "when", "where", "who", "which", "this", "that", "these", "those",
                  "can", "could", "should", "would", "will", "do", "does", "did",
                  "for", "to", "from", "in", "on", "at", "by", "with", "about", "of"}
    
    for query in queries:
        tokens = re.findall(r'\b[a-z]+\b', query.lower())
        words.extend([t for t in tokens if t not in stop_words and len(t) > 2])
    
    # Get most common words
    counter = Counter(words)
    top_words = [word for word, _ in counter.most_common(3)]
    
    if top_words:
        return " ".join(top_words).title()
    else:
        return "Miscellaneous"


# ═══════════════════════════════════════════════════════════════════════════════
# GAP CLUSTERING SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class GapClusteringService:
    """
    Service for clustering knowledge gaps.
    
    Analyzes training_queue to identify patterns in failed queries.
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    async def analyze_gaps(
        self,
        days_back: int = 30,
        min_cluster_size: int = 3,
        max_clusters: int = 15,
    ) -> GapAnalysisResult:
        """
        Analyze and cluster knowledge gaps.
        
        Returns clusters of similar queries that EAIP couldn't answer well.
        """
        end_date = datetime.now(timezone.utc)
        start_date = end_date - timedelta(days=days_back)
        
        # Get gap queries from training queue
        gaps = self.db.query(TrainingQueue).filter(
            TrainingQueue.timestamp >= start_date,
            TrainingQueue.status.in_(["pending", "feedback_negative"]),
        ).all()
        
        queries = [g.query_raw for g in gaps]
        confidences = [g.confidence for g in gaps]
        departments = [g.department for g in gaps]
        
        logger.info("gap_clustering_started", total_gaps=len(queries))
        
        if len(queries) < min_cluster_size:
            return GapAnalysisResult(
                period_start=start_date,
                period_end=end_date,
                total_gaps=len(queries),
                clusters=[],
                unclustered_count=len(queries),
                recommended_actions=["Collect more data for meaningful clustering"],
            )
        
        # Embed queries
        embeddings = await embed_queries(queries)
        
        if not embeddings:
            return GapAnalysisResult(
                period_start=start_date,
                period_end=end_date,
                total_gaps=len(queries),
                clusters=[],
                unclustered_count=len(queries),
                recommended_actions=["Embedding failed - check Cohere API"],
            )
        
        # Cluster
        cluster_assignments = cluster_embeddings(
            embeddings,
            queries,
            n_clusters=max_clusters,
            min_cluster_size=min_cluster_size,
        )
        
        # Build cluster objects
        clusters = []
        clustered_count = 0
        
        for i, indices in enumerate(cluster_assignments):
            if len(indices) < min_cluster_size:
                continue
            
            cluster_queries = [queries[idx] for idx in indices]
            cluster_depts = list(set(departments[idx] for idx in indices if departments[idx]))
            avg_conf = sum(confidences[idx] for idx in indices) / len(indices)
            
            representative = find_representative_query(indices, embeddings, queries)
            label = generate_cluster_label(cluster_queries)
            
            clusters.append(QueryCluster(
                cluster_id=str(uuid4()),
                label=label,
                representative_query=representative,
                query_count=len(indices),
                queries=cluster_queries[:10],  # Limit for display
                avg_confidence=round(avg_conf, 3),
                departments=cluster_depts,
                created_at=datetime.now(timezone.utc),
            ))
            
            clustered_count += len(indices)
        
        # Sort by query count (largest first)
        clusters.sort(key=lambda c: c.query_count, reverse=True)
        
        # Generate recommendations
        recommendations = self._generate_recommendations(clusters)
        
        logger.info(
            "gap_clustering_completed",
            clusters=len(clusters),
            clustered=clustered_count,
            unclustered=len(queries) - clustered_count,
        )
        
        return GapAnalysisResult(
            period_start=start_date,
            period_end=end_date,
            total_gaps=len(queries),
            clusters=clusters,
            unclustered_count=len(queries) - clustered_count,
            recommended_actions=recommendations,
        )
    
    def _generate_recommendations(
        self,
        clusters: list[QueryCluster],
    ) -> list[str]:
        """Generate actionable recommendations based on clusters."""
        recommendations = []
        
        if not clusters:
            recommendations.append("No significant query patterns detected")
            return recommendations
        
        # Recommend content for top clusters
        for i, cluster in enumerate(clusters[:3], 1):
            recommendations.append(
                f"Priority {i}: Create content for '{cluster.label}' "
                f"({cluster.query_count} queries, avg confidence: {cluster.avg_confidence:.1%})"
            )
        
        # Check for department-specific patterns
        dept_counts = {}
        for cluster in clusters:
            for dept in cluster.departments:
                dept_counts[dept] = dept_counts.get(dept, 0) + cluster.query_count
        
        if dept_counts:
            top_dept = max(dept_counts.items(), key=lambda x: x[1])
            recommendations.append(
                f"Department '{top_dept[0]}' has most gaps ({top_dept[1]} queries) - "
                "consider targeted content creation"
            )
        
        # Check for low confidence clusters
        low_conf_clusters = [c for c in clusters if c.avg_confidence < 0.3]
        if low_conf_clusters:
            recommendations.append(
                f"{len(low_conf_clusters)} clusters have very low confidence (<30%) - "
                "likely missing documents"
            )
        
        return recommendations


# ═══════════════════════════════════════════════════════════════════════════════
# CELERY TASK
# ═══════════════════════════════════════════════════════════════════════════════


@app.task(
    name="tasks.gap_clustering.analyze",
    bind=True,
    max_retries=3,
    default_retry_delay=300,
)
def analyze_gaps_task(self, days_back: int = 30) -> dict:
    """
    Weekly task to analyze and cluster knowledge gaps.
    
    Scheduled for Monday 05:00.
    """
    import asyncio
    from ..db.database import get_db_session
    
    log = logger.bind(task_id=self.request.id)
    log.info("gap_clustering_task_started")
    
    try:
        with get_db_session() as db:
            service = GapClusteringService(db)
            
            # Run async analysis
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            try:
                result = loop.run_until_complete(
                    service.analyze_gaps(days_back=days_back)
                )
            finally:
                loop.close()
        
        log.info(
            "gap_clustering_task_completed",
            total_gaps=result.total_gaps,
            clusters=len(result.clusters),
        )
        
        return {
            "status": "success",
            "total_gaps": result.total_gaps,
            "clusters": len(result.clusters),
            "top_clusters": [
                {
                    "label": c.label,
                    "count": c.query_count,
                    "representative": c.representative_query[:100],
                }
                for c in result.clusters[:5]
            ],
            "recommendations": result.recommended_actions,
        }
    
    except Exception as exc:
        log.error("gap_clustering_task_failed", error=str(exc))
        raise self.retry(exc=exc)


# ═══════════════════════════════════════════════════════════════════════════════
# API INTEGRATION
# ═══════════════════════════════════════════════════════════════════════════════


async def get_gap_clusters(
    db: Session,
    days_back: int = 30,
) -> GapAnalysisResult:
    """
    Get gap clusters for admin dashboard.
    
    Called from admin API endpoint.
    """
    service = GapClusteringService(db)
    return await service.analyze_gaps(days_back=days_back)

