"""
Feedback Loop Service

From AGENT.md §19 P7:
- Thumbs down events → update Cohere reranker fine-tuning queue
- Collects negative feedback for model improvement
- Exports training data for Cohere reranker

Enables continuous improvement of retrieval quality.
"""

import json
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import uuid4

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..db.models import ConversationTurn, TrainingQueue

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class FeedbackEvent(BaseModel):
    """A feedback event from user."""
    
    turn_id: str
    user_id: str
    feedback_value: int  # -1 (thumbs down), 0 (neutral), 1 (thumbs up)
    feedback_reason: Optional[str] = None
    timestamp: datetime


class RerankerTrainingExample(BaseModel):
    """Training example for Cohere reranker fine-tuning."""
    
    query: str
    relevant_docs: list[str]  # Doc IDs that should rank higher
    irrelevant_docs: list[str]  # Doc IDs that should rank lower
    feedback_type: str  # negative, positive
    user_id: str
    turn_id: str
    created_at: datetime


class FeedbackStats(BaseModel):
    """Feedback statistics for a period."""
    
    period_start: datetime
    period_end: datetime
    total_feedback: int
    thumbs_up: int
    thumbs_down: int
    neutral: int
    feedback_rate: float  # Percentage of queries with feedback
    satisfaction_score: float  # (thumbs_up - thumbs_down) / total


# ═══════════════════════════════════════════════════════════════════════════════
# FEEDBACK COLLECTION
# ═══════════════════════════════════════════════════════════════════════════════


class FeedbackLoopService:
    """
    Service for collecting and processing user feedback.
    
    Negative feedback is used to improve retrieval via reranker fine-tuning.
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    def process_feedback(
        self,
        turn_id: str,
        user_id: str,
        feedback_value: int,
        feedback_reason: Optional[str] = None,
    ) -> dict:
        """
        Process a feedback event.
        
        Negative feedback (-1) triggers reranker training data generation.
        """
        log = logger.bind(turn_id=turn_id, feedback=feedback_value)
        
        # Get the turn
        turn = self.db.query(ConversationTurn).filter(
            ConversationTurn.id == turn_id
        ).first()
        
        if not turn:
            log.warning("turn_not_found_for_feedback")
            return {"status": "error", "message": "Turn not found"}
        
        # Update turn feedback
        turn.feedback = feedback_value
        self.db.commit()
        
        log.info("feedback_recorded")
        
        # For negative feedback, generate training data
        if feedback_value == -1:
            self._generate_reranker_training_data(turn, user_id, feedback_reason)
            
            # Also add to training queue for review
            self._add_to_training_queue(turn, feedback_reason)
        
        return {"status": "ok", "message": "Feedback recorded"}
    
    def _generate_reranker_training_data(
        self,
        turn: ConversationTurn,
        user_id: str,
        feedback_reason: Optional[str],
    ) -> Optional[RerankerTrainingExample]:
        """
        Generate training example from negative feedback.
        
        The sources used for a bad answer should rank lower.
        """
        if not turn.sources:
            return None
        
        try:
            sources = json.loads(turn.sources)
        except json.JSONDecodeError:
            return None
        
        if not sources:
            return None
        
        # Get the query from the previous turn (user's question)
        # Assuming alternating user/assistant turns
        user_turn = self.db.query(ConversationTurn).filter(
            ConversationTurn.conversation_id == turn.conversation_id,
            ConversationTurn.role == "user",
            ConversationTurn.created_at < turn.created_at,
        ).order_by(ConversationTurn.created_at.desc()).first()
        
        if not user_turn:
            return None
        
        query = user_turn.content
        
        # The sources used in bad answer should be marked as irrelevant
        irrelevant_docs = [s.get("doc_id") for s in sources if s.get("doc_id")]
        
        example = RerankerTrainingExample(
            query=query,
            relevant_docs=[],  # We don't know what the relevant docs are
            irrelevant_docs=irrelevant_docs,
            feedback_type="negative",
            user_id=user_id,
            turn_id=turn.id,
            created_at=datetime.now(timezone.utc),
        )
        
        # Store for later export
        self._store_training_example(example, feedback_reason)
        
        logger.info(
            "reranker_training_data_generated",
            turn_id=turn.id,
            irrelevant_docs=len(irrelevant_docs),
        )
        
        return example
    
    def _store_training_example(
        self,
        example: RerankerTrainingExample,
        feedback_reason: Optional[str],
    ) -> None:
        """Store training example in training queue."""
        # Use training_queue table to store negative examples
        # status = "reranker_training"
        training_item = TrainingQueue(
            gap_id=str(uuid4()),
            timestamp=example.created_at,
            query_raw=example.query,
            department="",  # Not department-specific for reranker
            confidence=0.0,  # Not applicable
            status="reranker_training",
        )
        
        self.db.add(training_item)
        self.db.commit()
    
    def _add_to_training_queue(
        self,
        turn: ConversationTurn,
        feedback_reason: Optional[str],
    ) -> None:
        """Add to general training queue for review."""
        # Get the user query
        user_turn = self.db.query(ConversationTurn).filter(
            ConversationTurn.conversation_id == turn.conversation_id,
            ConversationTurn.role == "user",
            ConversationTurn.created_at < turn.created_at,
        ).order_by(ConversationTurn.created_at.desc()).first()
        
        if user_turn:
            training_item = TrainingQueue(
                gap_id=str(uuid4()),
                timestamp=datetime.now(timezone.utc),
                query_raw=user_turn.content,
                department=turn.intent or "",
                confidence=0.0,
                status="feedback_negative",
            )
            
            self.db.add(training_item)
            self.db.commit()
    
    def get_feedback_stats(
        self,
        days_back: int = 30,
    ) -> FeedbackStats:
        """Get feedback statistics for a period."""
        end_date = datetime.now(timezone.utc)
        start_date = end_date - timedelta(days=days_back)
        
        # Count feedback by value
        thumbs_up = self.db.query(ConversationTurn).filter(
            ConversationTurn.created_at >= start_date,
            ConversationTurn.feedback == 1,
        ).count()
        
        thumbs_down = self.db.query(ConversationTurn).filter(
            ConversationTurn.created_at >= start_date,
            ConversationTurn.feedback == -1,
        ).count()
        
        neutral = self.db.query(ConversationTurn).filter(
            ConversationTurn.created_at >= start_date,
            ConversationTurn.feedback == 0,
        ).count()
        
        total_feedback = thumbs_up + thumbs_down + neutral
        
        # Total responses
        total_responses = self.db.query(ConversationTurn).filter(
            ConversationTurn.created_at >= start_date,
            ConversationTurn.role == "assistant",
        ).count()
        
        feedback_rate = (total_feedback / total_responses * 100) if total_responses else 0
        
        # Satisfaction score
        if total_feedback > 0:
            satisfaction = (thumbs_up - thumbs_down) / total_feedback
        else:
            satisfaction = 0.0
        
        return FeedbackStats(
            period_start=start_date,
            period_end=end_date,
            total_feedback=total_feedback,
            thumbs_up=thumbs_up,
            thumbs_down=thumbs_down,
            neutral=neutral,
            feedback_rate=feedback_rate,
            satisfaction_score=satisfaction,
        )
    
    def export_reranker_training_data(
        self,
        since: Optional[datetime] = None,
    ) -> list[dict]:
        """
        Export training data for Cohere reranker fine-tuning.
        
        Returns list of training examples in Cohere format.
        """
        query = self.db.query(TrainingQueue).filter(
            TrainingQueue.status == "reranker_training",
        )
        
        if since:
            query = query.filter(TrainingQueue.timestamp >= since)
        
        items = query.all()
        
        # Format for Cohere
        # https://docs.cohere.com/docs/rerank-starting-guide#fine-tuning
        training_data = []
        
        for item in items:
            training_data.append({
                "query": item.query_raw,
                "relevant_passages": [],  # Would need to be filled manually
                "hard_negatives": [],  # The documents that led to bad answers
            })
        
        logger.info("reranker_training_data_exported", count=len(training_data))
        
        return training_data


# ═══════════════════════════════════════════════════════════════════════════════
# INTEGRATION
# ═══════════════════════════════════════════════════════════════════════════════


def record_user_feedback(
    db: Session,
    turn_id: str,
    user_id: str,
    feedback_value: int,
    feedback_reason: Optional[str] = None,
) -> dict:
    """
    Record user feedback for a turn.
    
    Called from the feedback API endpoint.
    """
    service = FeedbackLoopService(db)
    return service.process_feedback(turn_id, user_id, feedback_value, feedback_reason)

