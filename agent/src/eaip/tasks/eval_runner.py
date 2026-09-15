"""
EAIP Automated Evaluation Pipeline

Measures and tracks RAG quality metrics over time using a golden eval set.

Metrics measured:
- Retrieval Recall@K: % of expected sources found in retrieved chunks
- Answer Faithfulness: Using grounding_check module
- Intent Accuracy: Compare predicted vs expected intent
- Latency: p50/p95 response times

Golden Set Format (data/eval/golden_set.jsonl):
    {"question": "...", "expected_answer": "...", "expected_intent": "doc_qa", 
     "expected_sources": ["doc_id_1"], "tags": ["finance", "critical"]}

Results stored in: data/eval/results/YYYY-MM-DD.json

Run manually:
    celery -A tasks.celery_app call tasks.eval_runner.run_evaluation

Or via Python:
    from agent.src.eaip.tasks.eval_runner import run_evaluation_sync
    results = run_evaluation_sync()
"""

import json
import os
import asyncio
import time
from datetime import datetime
from pathlib import Path
from typing import Optional
from statistics import mean, median

import structlog

# Celery is optional - module works without it for testing
try:
    from celery import shared_task
    CELERY_AVAILABLE = True
except ImportError:
    CELERY_AVAILABLE = False
    shared_task = None

from ..config import settings
from ..db.database import SessionLocal
from ..db.models import User
from ..core.scope_resolver import UserContext
from ..core.grounding_check import verify_grounding
from ..engines import process_query

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Paths
EVAL_DATA_DIR = Path("data/eval")
GOLDEN_SET_PATH = EVAL_DATA_DIR / "golden_set.jsonl"
RESULTS_DIR = EVAL_DATA_DIR / "results"

# Retrieval K for recall calculation
RECALL_K_VALUES = [3, 5, 10]

# Faithfulness threshold (below this is considered a failure)
FAITHFULNESS_THRESHOLD = 0.7


# ═══════════════════════════════════════════════════════════════════════════════
# GOLDEN SET MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════


def load_golden_set() -> list[dict]:
    """
    Load golden evaluation set from JSONL file.
    
    Each line should be a JSON object with:
    - question: str (required)
    - expected_answer: str (optional, for faithfulness reference)
    - expected_intent: str (required for intent accuracy)
    - expected_sources: list[str] (doc_ids for recall calculation)
    - tags: list[str] (optional categorization)
    """
    if not GOLDEN_SET_PATH.exists():
        logger.warning("golden_set_not_found", path=str(GOLDEN_SET_PATH))
        return []
    
    eval_items = []
    with open(GOLDEN_SET_PATH, 'r', encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            try:
                item = json.loads(line)
                if 'question' not in item:
                    logger.warning("invalid_eval_item", line=line_num, error="missing question")
                    continue
                eval_items.append(item)
            except json.JSONDecodeError as e:
                logger.warning("invalid_json_in_golden_set", line=line_num, error=str(e))
    
    logger.info("golden_set_loaded", count=len(eval_items))
    return eval_items


def create_sample_golden_set():
    """Create a sample golden set file if none exists."""
    EVAL_DATA_DIR.mkdir(parents=True, exist_ok=True)
    
    sample_items = [
        {
            "question": "What is the solution for SME login slowness?",
            "expected_intent": "doc_qa",
            "expected_sources": [],
            "tags": ["support", "performance"]
        },
        {
            "question": "How do I reset my password?",
            "expected_intent": "doc_qa",
            "expected_sources": [],
            "tags": ["support", "auth"]
        },
        {
            "question": "What is the leave policy for employees?",
            "expected_intent": "doc_qa",
            "expected_sources": [],
            "tags": ["hr", "policy"]
        },
    ]
    
    with open(GOLDEN_SET_PATH, 'w', encoding='utf-8') as f:
        for item in sample_items:
            f.write(json.dumps(item) + '\n')
    
    logger.info("sample_golden_set_created", path=str(GOLDEN_SET_PATH))


# ═══════════════════════════════════════════════════════════════════════════════
# EVALUATION METRICS
# ═══════════════════════════════════════════════════════════════════════════════


def calculate_recall_at_k(
    expected_sources: list[str],
    retrieved_sources: list[dict],
    k: int
) -> float:
    """
    Calculate recall@k: fraction of expected sources found in top-k retrieved.
    
    Args:
        expected_sources: List of expected doc_ids
        retrieved_sources: List of source dicts with 'doc_id'
        k: Number of top results to consider
    
    Returns:
        Recall score between 0.0 and 1.0
    """
    if not expected_sources:
        return 1.0  # No expected sources = trivially satisfied
    
    top_k_doc_ids = {s.get('doc_id') for s in retrieved_sources[:k]}
    hits = sum(1 for doc_id in expected_sources if doc_id in top_k_doc_ids)
    
    return hits / len(expected_sources)


async def evaluate_single_item(
    item: dict,
    test_user: UserContext,
    db,
) -> dict:
    """
    Evaluate a single golden set item.
    
    Returns metrics for this item:
    - latency_ms
    - intent_correct
    - recall_at_k (for each k)
    - faithfulness_score
    """
    question = item.get("question", "")
    expected_intent = item.get("expected_intent")
    expected_sources = item.get("expected_sources", [])
    
    result = {
        "question": question,
        "latency_ms": 0,
        "intent_correct": None,
        "faithfulness_score": None,
        "error": None,
    }
    
    # Add recall placeholders
    for k in RECALL_K_VALUES:
        result[f"recall_at_{k}"] = None
    
    try:
        # Time the query
        start_time = time.time()
        
        response = await process_query(
            query=question,
            user=test_user,
            db=db,
            conversation_history=[],
        )
        
        end_time = time.time()
        result["latency_ms"] = round((end_time - start_time) * 1000, 2)
        
        # Extract results
        predicted_intent = response.get("intent")
        sources = response.get("sources", [])
        answer = response.get("answer", "")
        
        # Intent accuracy
        if expected_intent:
            result["intent_correct"] = (predicted_intent == expected_intent)
        
        # Recall@k
        if expected_sources:
            for k in RECALL_K_VALUES:
                result[f"recall_at_{k}"] = calculate_recall_at_k(
                    expected_sources, sources, k
                )
        
        # Faithfulness (if we have an answer)
        if answer and len(answer) > 50:
            grounding_result = await verify_grounding(
                answer=answer,
                sources=sources[:5],
                threshold=FAITHFULNESS_THRESHOLD,
            )
            result["faithfulness_score"] = grounding_result.get("confidence", 0.0)
        
    except Exception as e:
        result["error"] = str(e)
        logger.warning("eval_item_failed", question=question[:50], error=str(e))
    
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# AGGREGATION & REPORTING
# ═══════════════════════════════════════════════════════════════════════════════


def aggregate_results(item_results: list[dict]) -> dict:
    """
    Aggregate individual item results into summary metrics.
    """
    if not item_results:
        return {"error": "no_results"}
    
    # Filter out errors
    valid_results = [r for r in item_results if not r.get("error")]
    error_count = len(item_results) - len(valid_results)
    
    metrics = {
        "total_items": len(item_results),
        "successful_items": len(valid_results),
        "error_count": error_count,
    }
    
    if not valid_results:
        return metrics
    
    # Latency metrics
    latencies = [r["latency_ms"] for r in valid_results if r.get("latency_ms")]
    if latencies:
        metrics["latency_p50_ms"] = round(median(latencies), 2)
        metrics["latency_p95_ms"] = round(sorted(latencies)[int(len(latencies) * 0.95)], 2)
        metrics["latency_mean_ms"] = round(mean(latencies), 2)
    
    # Intent accuracy
    intent_results = [r["intent_correct"] for r in valid_results if r.get("intent_correct") is not None]
    if intent_results:
        metrics["intent_accuracy"] = round(sum(intent_results) / len(intent_results), 4)
    
    # Recall@k
    for k in RECALL_K_VALUES:
        key = f"recall_at_{k}"
        recalls = [r[key] for r in valid_results if r.get(key) is not None]
        if recalls:
            metrics[f"mean_{key}"] = round(mean(recalls), 4)
    
    # Faithfulness
    faithfulness_scores = [r["faithfulness_score"] for r in valid_results if r.get("faithfulness_score") is not None]
    if faithfulness_scores:
        metrics["mean_faithfulness"] = round(mean(faithfulness_scores), 4)
        metrics["faithfulness_pass_rate"] = round(
            sum(1 for s in faithfulness_scores if s >= FAITHFULNESS_THRESHOLD) / len(faithfulness_scores),
            4
        )
    
    return metrics


def save_results(summary: dict, item_results: list[dict]):
    """Save evaluation results to dated JSON file."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    
    date_str = datetime.now().strftime("%Y-%m-%d")
    result_path = RESULTS_DIR / f"{date_str}.json"
    
    full_results = {
        "timestamp": datetime.now().isoformat(),
        "summary": summary,
        "items": item_results,
    }
    
    with open(result_path, 'w', encoding='utf-8') as f:
        json.dump(full_results, f, indent=2)
    
    logger.info("eval_results_saved", path=str(result_path))
    return result_path


def get_historical_trends(days: int = 30) -> list[dict]:
    """Load historical results for trend analysis."""
    if not RESULTS_DIR.exists():
        return []
    
    trends = []
    result_files = sorted(RESULTS_DIR.glob("*.json"), reverse=True)[:days]
    
    for path in result_files:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                trends.append({
                    "date": path.stem,
                    "summary": data.get("summary", {}),
                })
        except Exception as e:
            logger.warning("failed_to_load_result", path=str(path), error=str(e))
    
    return list(reversed(trends))


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN EVALUATION RUNNER
# ═══════════════════════════════════════════════════════════════════════════════


async def run_evaluation_async(
    limit: Optional[int] = None,
    tags: Optional[list[str]] = None,
) -> dict:
    """
    Run the full evaluation pipeline.
    
    Args:
        limit: Max number of items to evaluate (None = all)
        tags: Only evaluate items with these tags (None = all)
    
    Returns:
        Summary metrics dict
    """
    logger.info("evaluation_starting", limit=limit, tags=tags)
    
    # Ensure eval directories exist
    EVAL_DATA_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    
    # Load golden set
    golden_set = load_golden_set()
    
    if not golden_set:
        logger.warning("no_golden_set_creating_sample")
        create_sample_golden_set()
        golden_set = load_golden_set()
    
    # Filter by tags if specified
    if tags:
        golden_set = [
            item for item in golden_set 
            if any(t in item.get("tags", []) for t in tags)
        ]
    
    # Apply limit
    if limit:
        golden_set = golden_set[:limit]
    
    if not golden_set:
        return {"error": "no_eval_items", "total_items": 0}
    
    logger.info("evaluating_items", count=len(golden_set))
    
    # Create test user context (admin access for evaluation)
    test_user = UserContext(
        user_id="eval_runner",
        email="eval@system.internal",
        role="admin",
        department="System",
        permitted_departments=["All"],
        permitted_levels=["L1", "L2", "L3", "L4"],
    )
    
    # Run evaluations
    db = SessionLocal()
    item_results = []
    
    try:
        for i, item in enumerate(golden_set):
            logger.debug("evaluating_item", index=i, question=item.get("question", "")[:50])
            result = await evaluate_single_item(item, test_user, db)
            item_results.append(result)
            
            # Brief pause to avoid rate limits
            if i < len(golden_set) - 1:
                await asyncio.sleep(0.5)
    finally:
        db.close()
    
    # Aggregate and save
    summary = aggregate_results(item_results)
    result_path = save_results(summary, item_results)
    
    summary["result_file"] = str(result_path)
    
    logger.info(
        "evaluation_complete",
        total=summary.get("total_items"),
        successful=summary.get("successful_items"),
        intent_accuracy=summary.get("intent_accuracy"),
        mean_faithfulness=summary.get("mean_faithfulness"),
    )
    
    return summary


def run_evaluation_sync(limit: Optional[int] = None, tags: Optional[list[str]] = None) -> dict:
    """Synchronous wrapper for evaluation runner."""
    return asyncio.run(run_evaluation_async(limit=limit, tags=tags))


# ═══════════════════════════════════════════════════════════════════════════════
# CELERY TASK (optional - only registered if Celery is available)
# ═══════════════════════════════════════════════════════════════════════════════


def _run_evaluation_task(self, limit: Optional[int] = None, tags: Optional[list[str]] = None) -> dict:
    """
    Celery task implementation to run the evaluation pipeline.
    
    Scheduled nightly via Celery Beat to track quality trends.
    
    Args:
        limit: Max items to evaluate
        tags: Filter by tags
    """
    log = logger.bind(task_id=self.request.id if hasattr(self, 'request') else 'manual')
    log.info("eval_task_starting")
    
    try:
        result = run_evaluation_sync(limit=limit, tags=tags)
        log.info("eval_task_complete", result=result)
        return result
    except Exception as e:
        log.error("eval_task_failed", error=str(e))
        if hasattr(self, 'retry'):
            raise self.retry(exc=e)
        raise


# Register as Celery task only if Celery is available
if CELERY_AVAILABLE and shared_task:
    run_evaluation = shared_task(
        name="tasks.eval_runner.run_evaluation",
        bind=True,
        max_retries=2,
        default_retry_delay=600,
        acks_late=True,
    )(_run_evaluation_task)
else:
    # Fallback: regular function for testing without Celery
    run_evaluation = lambda limit=None, tags=None: run_evaluation_sync(limit=limit, tags=tags)
