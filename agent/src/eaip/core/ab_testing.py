"""
EAIP A/B Testing Framework — Phase 27.

Enables experimentation with different retrieval strategies:
- Define experiments with control and treatment groups
- Randomly assign users to groups
- Track metrics per variant
- Statistical significance calculation
- Experiment management (create, pause, stop, analyze)

Usage:
    from eaip.core.ab_testing import (
        create_experiment,
        get_user_variant,
        record_experiment_event,
        analyze_experiment,
    )
    
    # Create experiment
    exp = create_experiment(
        name="hyde_retrieval_test",
        variants=["control", "hyde_enabled"],
        allocation=[0.5, 0.5],
    )
    
    # Assign user to variant
    variant = get_user_variant(user_id, exp.id)
    
    # Record event
    record_experiment_event(exp.id, variant, "query", {"latency_ms": 150})
"""

import hashlib
import json
import logging
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Optional

from sqlalchemy import func, desc
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS & CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


class ExperimentStatus(str, Enum):
    """Experiment lifecycle status."""
    DRAFT = "draft"  # Not yet active
    RUNNING = "running"  # Actively collecting data
    PAUSED = "paused"  # Temporarily stopped
    COMPLETED = "completed"  # Finished, analyzing results
    ARCHIVED = "archived"  # Historical record


class MetricType(str, Enum):
    """Types of metrics to track."""
    LATENCY = "latency"  # Response time
    QUALITY = "quality"  # Response quality score
    FEEDBACK = "feedback"  # User feedback (thumbs up/down)
    RELEVANCE = "relevance"  # Source relevance
    CONFIDENCE = "confidence"  # Retrieval confidence
    CONVERSION = "conversion"  # Task completion rate
    ERROR = "error"  # Error rate


# Default settings
DEFAULT_MIN_SAMPLE_SIZE = 100
DEFAULT_CONFIDENCE_LEVEL = 0.95
DEFAULT_EXPERIMENT_DURATION_DAYS = 14


# ═══════════════════════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class Variant:
    """Experiment variant configuration."""
    name: str
    allocation: float  # 0-1, proportion of traffic
    config: dict = field(default_factory=dict)  # Variant-specific settings
    is_control: bool = False


@dataclass
class Experiment:
    """Experiment definition."""
    id: str
    name: str
    description: str
    variants: list[Variant]
    status: ExperimentStatus
    created_at: datetime
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    
    # Settings
    target_metric: str = "quality"
    min_sample_size: int = DEFAULT_MIN_SAMPLE_SIZE
    max_duration_days: int = DEFAULT_EXPERIMENT_DURATION_DAYS
    
    # Filters
    user_filter: Optional[dict] = None  # Filter by user attributes
    department_filter: Optional[list[str]] = None


@dataclass
class ExperimentEvent:
    """Single event in an experiment."""
    experiment_id: str
    variant_name: str
    user_id: str
    event_type: str
    metrics: dict[str, float]
    metadata: dict = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class VariantStats:
    """Statistics for a variant."""
    variant_name: str
    sample_size: int
    
    # Metrics
    mean_latency: float
    mean_quality: float
    mean_confidence: float
    positive_feedback_rate: float
    error_rate: float
    
    # Distribution
    latency_p50: float
    latency_p95: float
    quality_std: float


@dataclass
class ExperimentAnalysis:
    """Analysis results for an experiment."""
    experiment_id: str
    experiment_name: str
    status: ExperimentStatus
    duration_days: float
    
    # Per-variant stats
    variant_stats: dict[str, VariantStats]
    
    # Comparisons
    winner: Optional[str]
    winner_confidence: float
    improvement_pct: float
    is_statistically_significant: bool
    p_value: Optional[float]
    
    # Recommendations
    recommendation: str
    should_roll_out: bool


# ═══════════════════════════════════════════════════════════════════════════════
# IN-MEMORY STORAGE (Replace with DB in production)
# ═══════════════════════════════════════════════════════════════════════════════

# Simple in-memory storage for experiments
_experiments: dict[str, Experiment] = {}
_events: list[ExperimentEvent] = []
_user_assignments: dict[str, dict[str, str]] = {}  # user_id -> {exp_id: variant}


# ═══════════════════════════════════════════════════════════════════════════════
# EXPERIMENT MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════


def create_experiment(
    name: str,
    description: str = "",
    variants: Optional[list[dict]] = None,
    target_metric: str = "quality",
    min_sample_size: int = DEFAULT_MIN_SAMPLE_SIZE,
    max_duration_days: int = DEFAULT_EXPERIMENT_DURATION_DAYS,
    department_filter: Optional[list[str]] = None,
) -> Experiment:
    """
    Create a new experiment.
    
    Args:
        name: Experiment name
        description: Description of what's being tested
        variants: List of variant configs [{"name": "control", "allocation": 0.5}, ...]
        target_metric: Primary metric to optimize
        min_sample_size: Minimum samples per variant
        max_duration_days: Maximum experiment duration
        department_filter: Limit to specific departments
        
    Returns:
        Created Experiment
    """
    # Generate ID
    exp_id = hashlib.md5(f"{name}:{datetime.utcnow().isoformat()}".encode()).hexdigest()[:12]
    
    # Default variants: 50/50 control vs treatment
    if not variants:
        variants = [
            {"name": "control", "allocation": 0.5, "is_control": True},
            {"name": "treatment", "allocation": 0.5},
        ]
    
    # Parse variants
    parsed_variants = []
    total_allocation = 0
    for v in variants:
        variant = Variant(
            name=v.get("name", f"variant_{len(parsed_variants)}"),
            allocation=v.get("allocation", 1.0 / len(variants)),
            config=v.get("config", {}),
            is_control=v.get("is_control", False),
        )
        parsed_variants.append(variant)
        total_allocation += variant.allocation
    
    # Normalize allocations if needed
    if abs(total_allocation - 1.0) > 0.01:
        for v in parsed_variants:
            v.allocation = v.allocation / total_allocation
    
    experiment = Experiment(
        id=exp_id,
        name=name,
        description=description,
        variants=parsed_variants,
        status=ExperimentStatus.DRAFT,
        created_at=datetime.utcnow(),
        target_metric=target_metric,
        min_sample_size=min_sample_size,
        max_duration_days=max_duration_days,
        department_filter=department_filter,
    )
    
    _experiments[exp_id] = experiment
    
    logger.info(f"Created experiment: {name} ({exp_id})")
    return experiment


def start_experiment(experiment_id: str) -> bool:
    """Start an experiment (begin collecting data)."""
    exp = _experiments.get(experiment_id)
    if not exp:
        return False
    
    if exp.status not in [ExperimentStatus.DRAFT, ExperimentStatus.PAUSED]:
        return False
    
    exp.status = ExperimentStatus.RUNNING
    exp.started_at = datetime.utcnow()
    
    logger.info(f"Started experiment: {exp.name} ({experiment_id})")
    return True


def pause_experiment(experiment_id: str) -> bool:
    """Pause an experiment."""
    exp = _experiments.get(experiment_id)
    if not exp or exp.status != ExperimentStatus.RUNNING:
        return False
    
    exp.status = ExperimentStatus.PAUSED
    logger.info(f"Paused experiment: {exp.name}")
    return True


def stop_experiment(experiment_id: str) -> bool:
    """Stop an experiment permanently."""
    exp = _experiments.get(experiment_id)
    if not exp:
        return False
    
    exp.status = ExperimentStatus.COMPLETED
    exp.ended_at = datetime.utcnow()
    
    logger.info(f"Stopped experiment: {exp.name}")
    return True


def get_experiment(experiment_id: str) -> Optional[Experiment]:
    """Get experiment by ID."""
    return _experiments.get(experiment_id)


def list_experiments(
    status: Optional[ExperimentStatus] = None,
) -> list[Experiment]:
    """List all experiments, optionally filtered by status."""
    experiments = list(_experiments.values())
    
    if status:
        experiments = [e for e in experiments if e.status == status]
    
    return sorted(experiments, key=lambda e: e.created_at, reverse=True)


def get_active_experiments() -> list[Experiment]:
    """Get all currently running experiments."""
    return [e for e in _experiments.values() if e.status == ExperimentStatus.RUNNING]


# ═══════════════════════════════════════════════════════════════════════════════
# USER ASSIGNMENT
# ═══════════════════════════════════════════════════════════════════════════════


def get_user_variant(
    user_id: str,
    experiment_id: str,
    user_department: Optional[str] = None,
) -> Optional[str]:
    """
    Get the variant assigned to a user for an experiment.
    
    Uses consistent hashing so users always get the same variant.
    
    Args:
        user_id: User ID
        experiment_id: Experiment ID
        user_department: User's department for filtering
        
    Returns:
        Variant name or None if not in experiment
    """
    exp = _experiments.get(experiment_id)
    if not exp or exp.status != ExperimentStatus.RUNNING:
        return None
    
    # Check department filter
    if exp.department_filter and user_department:
        if user_department not in exp.department_filter:
            return None
    
    # Check existing assignment
    user_key = f"{user_id}:{experiment_id}"
    if user_id in _user_assignments and experiment_id in _user_assignments[user_id]:
        return _user_assignments[user_id][experiment_id]
    
    # Consistent hashing for assignment
    hash_input = f"{user_id}:{experiment_id}:{exp.created_at.isoformat()}"
    hash_value = int(hashlib.md5(hash_input.encode()).hexdigest(), 16)
    bucket = (hash_value % 1000) / 1000  # 0.000 - 0.999
    
    # Assign to variant based on allocation
    cumulative = 0.0
    variant_name = exp.variants[0].name  # Default to first
    
    for variant in exp.variants:
        cumulative += variant.allocation
        if bucket < cumulative:
            variant_name = variant.name
            break
    
    # Store assignment
    if user_id not in _user_assignments:
        _user_assignments[user_id] = {}
    _user_assignments[user_id][experiment_id] = variant_name
    
    return variant_name


def get_variant_config(
    user_id: str,
    experiment_id: str,
) -> Optional[dict]:
    """
    Get the configuration for user's assigned variant.
    
    Returns:
        Variant config dict or None
    """
    variant_name = get_user_variant(user_id, experiment_id)
    if not variant_name:
        return None
    
    exp = _experiments.get(experiment_id)
    if not exp:
        return None
    
    for variant in exp.variants:
        if variant.name == variant_name:
            return variant.config
    
    return None


def is_in_treatment(
    user_id: str,
    experiment_id: str,
) -> bool:
    """Check if user is in any non-control variant."""
    variant_name = get_user_variant(user_id, experiment_id)
    if not variant_name:
        return False
    
    exp = _experiments.get(experiment_id)
    if not exp:
        return False
    
    for variant in exp.variants:
        if variant.name == variant_name:
            return not variant.is_control
    
    return False


# ═══════════════════════════════════════════════════════════════════════════════
# EVENT RECORDING
# ═══════════════════════════════════════════════════════════════════════════════


def record_experiment_event(
    experiment_id: str,
    user_id: str,
    event_type: str,
    metrics: dict[str, float],
    metadata: Optional[dict] = None,
) -> bool:
    """
    Record an event for an experiment.
    
    Args:
        experiment_id: Experiment ID
        user_id: User ID
        event_type: Type of event (query, feedback, etc.)
        metrics: Metrics to record (latency_ms, quality, etc.)
        metadata: Additional metadata
        
    Returns:
        True if recorded successfully
    """
    exp = _experiments.get(experiment_id)
    if not exp or exp.status != ExperimentStatus.RUNNING:
        return False
    
    variant_name = get_user_variant(user_id, experiment_id)
    if not variant_name:
        return False
    
    event = ExperimentEvent(
        experiment_id=experiment_id,
        variant_name=variant_name,
        user_id=user_id,
        event_type=event_type,
        metrics=metrics,
        metadata=metadata or {},
        timestamp=datetime.utcnow(),
    )
    
    _events.append(event)
    
    logger.debug(f"Recorded event for {experiment_id}: {event_type} ({variant_name})")
    return True


def record_query_event(
    experiment_id: str,
    user_id: str,
    latency_ms: int,
    quality_score: Optional[float] = None,
    confidence: Optional[float] = None,
    feedback: Optional[int] = None,  # 1 or -1
    error: bool = False,
) -> bool:
    """
    Convenience function to record a query event.
    
    Args:
        experiment_id: Experiment ID
        user_id: User ID
        latency_ms: Response latency in milliseconds
        quality_score: Response quality score (0-1)
        confidence: Retrieval confidence (0-1)
        feedback: User feedback (1=positive, -1=negative)
        error: Whether an error occurred
        
    Returns:
        True if recorded
    """
    metrics = {
        "latency_ms": float(latency_ms),
    }
    
    if quality_score is not None:
        metrics["quality"] = quality_score
    if confidence is not None:
        metrics["confidence"] = confidence
    if feedback is not None:
        metrics["feedback"] = float(feedback)
    if error:
        metrics["error"] = 1.0
    
    return record_experiment_event(
        experiment_id=experiment_id,
        user_id=user_id,
        event_type="query",
        metrics=metrics,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ANALYSIS
# ═══════════════════════════════════════════════════════════════════════════════


def _calculate_stats(events: list[ExperimentEvent]) -> VariantStats:
    """Calculate statistics from a list of events."""
    if not events:
        return VariantStats(
            variant_name="",
            sample_size=0,
            mean_latency=0,
            mean_quality=0,
            mean_confidence=0,
            positive_feedback_rate=0,
            error_rate=0,
            latency_p50=0,
            latency_p95=0,
            quality_std=0,
        )
    
    latencies = [e.metrics.get("latency_ms", 0) for e in events if "latency_ms" in e.metrics]
    qualities = [e.metrics.get("quality", 0) for e in events if "quality" in e.metrics]
    confidences = [e.metrics.get("confidence", 0) for e in events if "confidence" in e.metrics]
    feedbacks = [e.metrics.get("feedback", 0) for e in events if "feedback" in e.metrics]
    errors = [e.metrics.get("error", 0) for e in events]
    
    # Calculate means
    mean_latency = sum(latencies) / len(latencies) if latencies else 0
    mean_quality = sum(qualities) / len(qualities) if qualities else 0
    mean_confidence = sum(confidences) / len(confidences) if confidences else 0
    
    # Feedback rate
    positive_feedback = sum(1 for f in feedbacks if f > 0)
    positive_feedback_rate = positive_feedback / len(feedbacks) if feedbacks else 0
    
    # Error rate
    error_rate = sum(errors) / len(events) if events else 0
    
    # Percentiles
    sorted_latencies = sorted(latencies) if latencies else [0]
    latency_p50 = sorted_latencies[len(sorted_latencies) // 2]
    latency_p95 = sorted_latencies[int(len(sorted_latencies) * 0.95)] if len(sorted_latencies) > 1 else sorted_latencies[0]
    
    # Standard deviation
    if len(qualities) > 1:
        variance = sum((q - mean_quality) ** 2 for q in qualities) / (len(qualities) - 1)
        quality_std = math.sqrt(variance)
    else:
        quality_std = 0
    
    return VariantStats(
        variant_name=events[0].variant_name if events else "",
        sample_size=len(events),
        mean_latency=mean_latency,
        mean_quality=mean_quality,
        mean_confidence=mean_confidence,
        positive_feedback_rate=positive_feedback_rate,
        error_rate=error_rate,
        latency_p50=latency_p50,
        latency_p95=latency_p95,
        quality_std=quality_std,
    )


def _calculate_p_value(
    control_stats: VariantStats,
    treatment_stats: VariantStats,
    metric: str = "quality",
) -> Optional[float]:
    """
    Calculate p-value using two-sample t-test approximation.
    
    Returns None if insufficient data.
    """
    n1 = control_stats.sample_size
    n2 = treatment_stats.sample_size
    
    if n1 < 2 or n2 < 2:
        return None
    
    # Get means based on metric
    if metric == "quality":
        mean1 = control_stats.mean_quality
        mean2 = treatment_stats.mean_quality
        std1 = control_stats.quality_std or 0.1
        std2 = treatment_stats.quality_std or 0.1
    elif metric == "latency":
        mean1 = control_stats.mean_latency
        mean2 = treatment_stats.mean_latency
        std1 = std2 = 100  # Approximate
    else:
        return None
    
    # Welch's t-test
    if std1 == 0 and std2 == 0:
        return 1.0 if mean1 == mean2 else 0.001
    
    se = math.sqrt((std1**2 / n1) + (std2**2 / n2))
    if se == 0:
        return 1.0
    
    t_stat = abs(mean2 - mean1) / se
    
    # Approximate p-value using normal distribution
    # For proper implementation, use scipy.stats.t.sf()
    if t_stat > 3.5:
        return 0.001
    elif t_stat > 2.5:
        return 0.01
    elif t_stat > 2.0:
        return 0.05
    elif t_stat > 1.5:
        return 0.1
    else:
        return 0.5


def analyze_experiment(experiment_id: str) -> Optional[ExperimentAnalysis]:
    """
    Analyze experiment results.
    
    Args:
        experiment_id: Experiment ID
        
    Returns:
        ExperimentAnalysis with results and recommendations
    """
    exp = _experiments.get(experiment_id)
    if not exp:
        return None
    
    # Get events for this experiment
    exp_events = [e for e in _events if e.experiment_id == experiment_id]
    
    if not exp_events:
        return ExperimentAnalysis(
            experiment_id=experiment_id,
            experiment_name=exp.name,
            status=exp.status,
            duration_days=0,
            variant_stats={},
            winner=None,
            winner_confidence=0,
            improvement_pct=0,
            is_statistically_significant=False,
            p_value=None,
            recommendation="Insufficient data to analyze",
            should_roll_out=False,
        )
    
    # Calculate duration
    if exp.started_at:
        duration = (exp.ended_at or datetime.utcnow()) - exp.started_at
        duration_days = duration.total_seconds() / (24 * 3600)
    else:
        duration_days = 0
    
    # Group events by variant
    variant_events = {}
    for variant in exp.variants:
        variant_events[variant.name] = [
            e for e in exp_events if e.variant_name == variant.name
        ]
    
    # Calculate stats per variant
    variant_stats = {}
    for name, events in variant_events.items():
        stats = _calculate_stats(events)
        stats.variant_name = name
        variant_stats[name] = stats
    
    # Find control and treatment
    control_name = next((v.name for v in exp.variants if v.is_control), exp.variants[0].name)
    treatment_names = [v.name for v in exp.variants if not v.is_control]
    
    if not treatment_names:
        treatment_names = [v.name for v in exp.variants if v.name != control_name]
    
    control_stats = variant_stats.get(control_name)
    
    # Compare treatments to control
    winner = None
    winner_improvement = 0
    best_p_value = 1.0
    
    for treatment_name in treatment_names:
        treatment_stats = variant_stats.get(treatment_name)
        if not treatment_stats or not control_stats:
            continue
        
        # Calculate improvement
        if exp.target_metric == "quality":
            control_value = control_stats.mean_quality
            treatment_value = treatment_stats.mean_quality
        elif exp.target_metric == "latency":
            control_value = control_stats.mean_latency
            treatment_value = -treatment_stats.mean_latency  # Lower is better
            control_value = -control_value
        else:
            control_value = control_stats.mean_quality
            treatment_value = treatment_stats.mean_quality
        
        if control_value > 0:
            improvement = ((treatment_value - control_value) / control_value) * 100
        else:
            improvement = 0
        
        if improvement > winner_improvement:
            winner = treatment_name
            winner_improvement = improvement
            best_p_value = _calculate_p_value(control_stats, treatment_stats, exp.target_metric) or 1.0
    
    # Determine statistical significance
    is_significant = best_p_value < 0.05 if best_p_value else False
    
    # Check sample size
    min_samples_met = all(
        stats.sample_size >= exp.min_sample_size
        for stats in variant_stats.values()
    )
    
    # Generate recommendation
    if not min_samples_met:
        recommendation = f"Need more data. Current samples: {', '.join(f'{n}={s.sample_size}' for n, s in variant_stats.items())}"
        should_roll_out = False
    elif not is_significant:
        recommendation = f"No statistically significant difference detected (p={best_p_value:.3f})"
        should_roll_out = False
    elif winner and winner_improvement > 0:
        recommendation = f"'{winner}' shows {winner_improvement:.1f}% improvement. Consider rolling out."
        should_roll_out = True
    else:
        recommendation = "Control performs better or equal. Keep current implementation."
        should_roll_out = False
    
    # Winner confidence
    winner_confidence = 0.0
    if is_significant and best_p_value:
        winner_confidence = 1 - best_p_value
    
    return ExperimentAnalysis(
        experiment_id=experiment_id,
        experiment_name=exp.name,
        status=exp.status,
        duration_days=duration_days,
        variant_stats=variant_stats,
        winner=winner,
        winner_confidence=winner_confidence,
        improvement_pct=winner_improvement,
        is_statistically_significant=is_significant,
        p_value=best_p_value,
        recommendation=recommendation,
        should_roll_out=should_roll_out,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def format_analysis_for_display(analysis: ExperimentAnalysis) -> str:
    """Format experiment analysis for display."""
    lines = [
        f"## Experiment: {analysis.experiment_name}",
        f"Status: {analysis.status.value}",
        f"Duration: {analysis.duration_days:.1f} days",
        "",
        "### Variant Performance",
    ]
    
    for name, stats in analysis.variant_stats.items():
        lines.extend([
            f"**{name}** (n={stats.sample_size})",
            f"  - Quality: {stats.mean_quality:.3f} (±{stats.quality_std:.3f})",
            f"  - Latency: {stats.mean_latency:.0f}ms (p50={stats.latency_p50:.0f}, p95={stats.latency_p95:.0f})",
            f"  - Feedback: {stats.positive_feedback_rate:.1%} positive",
            f"  - Errors: {stats.error_rate:.1%}",
        ])
    
    lines.extend([
        "",
        "### Results",
        f"Winner: {analysis.winner or 'None'}",
        f"Improvement: {analysis.improvement_pct:+.1f}%",
        f"Confidence: {analysis.winner_confidence:.1%}",
        f"P-value: {analysis.p_value:.4f}" if analysis.p_value else "P-value: N/A",
        f"Significant: {'Yes' if analysis.is_statistically_significant else 'No'}",
        "",
        f"**Recommendation:** {analysis.recommendation}",
    ])
    
    return "\n".join(lines)


def get_experiment_summary(experiment_id: str) -> Optional[dict]:
    """Get a summary of experiment status for UI."""
    exp = _experiments.get(experiment_id)
    if not exp:
        return None
    
    exp_events = [e for e in _events if e.experiment_id == experiment_id]
    
    # Count per variant
    variant_counts = {}
    for v in exp.variants:
        variant_counts[v.name] = sum(1 for e in exp_events if e.variant_name == v.name)
    
    return {
        "id": exp.id,
        "name": exp.name,
        "status": exp.status.value,
        "variants": [{"name": v.name, "allocation": v.allocation, "count": variant_counts.get(v.name, 0)} for v in exp.variants],
        "total_events": len(exp_events),
        "created_at": exp.created_at.isoformat(),
        "started_at": exp.started_at.isoformat() if exp.started_at else None,
    }
