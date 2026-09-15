"""
EAIP Temporal Awareness — Phase 23

Understands and filters by time references in queries.
"Show me issues from last week" -> filters by date range.
"""

from typing import Optional, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass
import re
import structlog

logger = structlog.get_logger()


@dataclass
class TemporalContext:
    """Extracted temporal context from a query."""
    has_temporal: bool = False
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    relative_period: Optional[str] = None  # "last_week", "this_month", etc.
    temporal_phrase: Optional[str] = None  # Original phrase detected


def extract_temporal_context(query: str) -> TemporalContext:
    """
    Extract temporal references from a query.
    
    Handles:
    - Relative: "last week", "this month", "past 7 days"
    - Absolute: "in January", "on 2024-01-15"
    - Ranges: "between Jan and March"
    
    Args:
        query: User query
        
    Returns:
        TemporalContext with extracted time information
    """
    query_lower = query.lower()
    now = datetime.utcnow()
    
    # Relative time patterns
    relative_patterns = [
        # Days
        (r"today", "today", 0, 0),
        (r"yesterday", "yesterday", 1, 1),
        (r"last (\d+) days?", "last_n_days", None, None),
        (r"past (\d+) days?", "past_n_days", None, None),
        
        # Weeks
        (r"this week", "this_week", now.weekday(), 0),
        (r"last week", "last_week", 7 + now.weekday(), 7 - (6 - now.weekday())),
        (r"past week", "past_week", 7, 0),
        
        # Months
        (r"this month", "this_month", now.day - 1, 0),
        (r"last month", "last_month", None, None),
        (r"past month", "past_month", 30, 0),
        (r"past (\d+) months?", "past_n_months", None, None),
        
        # Years
        (r"this year", "this_year", None, None),
        (r"last year", "last_year", None, None),
        
        # Recent
        (r"recent(?:ly)?", "recent", 7, 0),
        (r"latest", "latest", 7, 0),
    ]
    
    for pattern, period_name, days_back, days_forward in relative_patterns:
        match = re.search(pattern, query_lower)
        if match:
            start, end = _calculate_date_range(period_name, match, now)
            return TemporalContext(
                has_temporal=True,
                start_date=start,
                end_date=end,
                relative_period=period_name,
                temporal_phrase=match.group(0),
            )
    
    # Absolute date patterns
    # YYYY-MM-DD
    date_match = re.search(r"(\d{4})-(\d{2})-(\d{2})", query)
    if date_match:
        try:
            date = datetime(
                int(date_match.group(1)),
                int(date_match.group(2)),
                int(date_match.group(3))
            )
            return TemporalContext(
                has_temporal=True,
                start_date=date,
                end_date=date + timedelta(days=1),
                temporal_phrase=date_match.group(0),
            )
        except ValueError:
            pass
    
    # Month names
    months = {
        "january": 1, "february": 2, "march": 3, "april": 4,
        "may": 5, "june": 6, "july": 7, "august": 8,
        "september": 9, "october": 10, "november": 11, "december": 12,
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    }
    
    for month_name, month_num in months.items():
        if month_name in query_lower:
            year = now.year if month_num <= now.month else now.year - 1
            start = datetime(year, month_num, 1)
            if month_num == 12:
                end = datetime(year + 1, 1, 1)
            else:
                end = datetime(year, month_num + 1, 1)
            
            return TemporalContext(
                has_temporal=True,
                start_date=start,
                end_date=end,
                temporal_phrase=month_name,
            )
    
    return TemporalContext(has_temporal=False)


def _calculate_date_range(
    period_name: str,
    match: re.Match,
    now: datetime,
) -> Tuple[datetime, datetime]:
    """Calculate start and end dates for a relative period."""
    
    if period_name == "today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = now
    
    elif period_name == "yesterday":
        start = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        end = now.replace(hour=0, minute=0, second=0, microsecond=0)
    
    elif period_name in ["last_n_days", "past_n_days"]:
        n = int(match.group(1))
        start = now - timedelta(days=n)
        end = now
    
    elif period_name == "this_week":
        start = now - timedelta(days=now.weekday())
        start = start.replace(hour=0, minute=0, second=0, microsecond=0)
        end = now
    
    elif period_name == "last_week":
        end = now - timedelta(days=now.weekday())
        end = end.replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=7)
    
    elif period_name in ["past_week", "recent", "latest"]:
        start = now - timedelta(days=7)
        end = now
    
    elif period_name == "this_month":
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end = now
    
    elif period_name == "last_month":
        first_of_month = now.replace(day=1)
        end = first_of_month
        start = (first_of_month - timedelta(days=1)).replace(day=1)
    
    elif period_name == "past_month":
        start = now - timedelta(days=30)
        end = now
    
    elif period_name == "past_n_months":
        n = int(match.group(1))
        start = now - timedelta(days=30 * n)
        end = now
    
    elif period_name == "this_year":
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        end = now
    
    elif period_name == "last_year":
        start = datetime(now.year - 1, 1, 1)
        end = datetime(now.year, 1, 1)
    
    else:
        start = now - timedelta(days=30)
        end = now
    
    return start, end


def apply_temporal_filter(
    results: list[dict],
    temporal: TemporalContext,
    date_field: str = "created_at",
) -> list[dict]:
    """
    Filter results by temporal context.
    
    Args:
        results: List of result dicts
        temporal: Extracted temporal context
        date_field: Field name containing the date
        
    Returns:
        Filtered results
    """
    if not temporal.has_temporal or not temporal.start_date:
        return results
    
    filtered = []
    for result in results:
        doc_date = result.get(date_field)
        
        if doc_date is None:
            # Include if no date (assume current)
            filtered.append(result)
            continue
        
        # Parse date if string
        if isinstance(doc_date, str):
            try:
                doc_date = datetime.fromisoformat(doc_date.replace("Z", "+00:00"))
            except ValueError:
                filtered.append(result)
                continue
        
        # Check if in range
        if temporal.start_date <= doc_date:
            if temporal.end_date is None or doc_date <= temporal.end_date:
                filtered.append(result)
    
    logger.info(
        "temporal_filter_applied",
        original_count=len(results),
        filtered_count=len(filtered),
        period=temporal.relative_period,
    )
    
    return filtered


def boost_by_recency(results: list[dict], date_field: str = "updated_at") -> list[dict]:
    """
    Boost scores of more recent documents.
    
    Args:
        results: List of result dicts with 'score' field
        date_field: Field containing the date
        
    Returns:
        Results with adjusted scores
    """
    now = datetime.utcnow()
    
    for result in results:
        doc_date = result.get(date_field)
        if doc_date is None:
            continue
        
        if isinstance(doc_date, str):
            try:
                doc_date = datetime.fromisoformat(doc_date.replace("Z", "+00:00"))
            except ValueError:
                continue
        
        # Calculate age in days
        age_days = (now - doc_date).days
        
        # Recency boost: up to 10% for very recent docs
        if age_days <= 7:
            boost = 0.10
        elif age_days <= 30:
            boost = 0.05
        elif age_days <= 90:
            boost = 0.02
        else:
            boost = 0.0
        
        original_score = result.get("score", 0.5)
        result["score"] = min(original_score + boost, 1.0)
        result["recency_boost"] = boost
    
    return results
