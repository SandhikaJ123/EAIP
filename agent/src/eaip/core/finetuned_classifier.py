"""
Fine-tuned Intent Classifier (Phase 8)

Fast, local intent classification using TF-IDF + Logistic Regression.
Replaces Pass 2 Haiku LLM call with zero API cost, <5ms latency.

Features:
1. Training data export from audit_log
2. TF-IDF vectorization + LogisticRegression (or DistilBERT if available)
3. Personalized intent biasing based on user's history
4. Dynamic clarification from documents table

Architecture:
- Model is trained offline from audit_log data
- Model file: data/models/intent_classifier.pkl
- Fallback: Rule-based classification if model unavailable
"""

import os
import json
import pickle
import structlog
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session
from sqlalchemy import func

logger = structlog.get_logger()

# Model paths
MODEL_DIR = Path("data/models")
MODEL_PATH = MODEL_DIR / "intent_classifier.pkl"
LABEL_ENCODER_PATH = MODEL_DIR / "intent_label_encoder.pkl"
TRAINING_DATA_PATH = MODEL_DIR / "intent_training_data.jsonl"

# All known intents (specific)
INTENT_LABELS = [
    # Document Intelligence
    "doc_list", "doc_summarise", "doc_compare", "doc_qa", "doc_extract", "doc_gap",
    # Data Analytics
    "data_query", "data_kpi", "data_compare", "data_trend", "data_forecast", "data_ageing", "data_headcount",
    # Content Generation
    "generate_testcases", "generate_testplan", "generate_draft", "generate_checklist",
    # Charts
    "chart_line", "chart_bar", "chart_pie",
    # Special
    "conversational", "followup", "unknown",
    # Broader categories (from existing audit_log data)
    "general", "document", "analytics", "generate", "extract",
]

# Map broader intents to specific ones (for backward compatibility)
INTENT_MAPPING = {
    "general": "doc_qa",
    "document": "doc_qa",
    "analytics": "data_query",
    "generate": "generate_draft",
    "extract": "doc_extract",
}


class IntentClassifierModel:
    """
    Fine-tuned intent classifier using TF-IDF + Logistic Regression.
    
    Can be upgraded to DistilBERT/MiniLM by replacing the model loading.
    """
    
    def __init__(self):
        self.vectorizer = None
        self.classifier = None
        self.label_encoder = None
        self.is_loaded = False
        
    def load(self) -> bool:
        """
        Load trained model from disk.
        
        Returns True if model loaded successfully.
        """
        try:
            if not MODEL_PATH.exists():
                logger.info("intent_model_not_found", path=str(MODEL_PATH))
                return False
            
            with open(MODEL_PATH, "rb") as f:
                model_data = pickle.load(f)
            
            self.vectorizer = model_data["vectorizer"]
            self.classifier = model_data["classifier"]
            self.label_encoder = model_data["label_encoder"]
            self.is_loaded = True
            
            logger.info(
                "intent_model_loaded",
                classes=len(self.label_encoder.classes_),
                path=str(MODEL_PATH),
            )
            return True
            
        except Exception as e:
            logger.error("intent_model_load_failed", error=str(e))
            return False
    
    def predict(self, query: str) -> tuple[str, float]:
        """
        Predict intent for a query.
        
        Args:
            query: User query string
            
        Returns:
            (intent, confidence)
        """
        if not self.is_loaded:
            return "unknown", 0.0
        
        try:
            # Vectorize query
            query_vec = self.vectorizer.transform([query.lower()])
            
            # Get probabilities
            proba = self.classifier.predict_proba(query_vec)[0]
            
            # Get top prediction
            pred_idx = proba.argmax()
            confidence = proba[pred_idx]
            intent = self.label_encoder.inverse_transform([pred_idx])[0]
            
            # Map broader intents to specific ones
            intent = INTENT_MAPPING.get(intent, intent)
            
            return intent, float(confidence)
            
        except Exception as e:
            logger.warning("intent_prediction_failed", error=str(e))
            return "unknown", 0.0
    
    def predict_top_k(self, query: str, k: int = 3) -> list[tuple[str, float]]:
        """
        Get top-k intent predictions with probabilities.
        
        Useful for showing alternatives or biasing.
        """
        if not self.is_loaded:
            return [("unknown", 0.0)]
        
        try:
            query_vec = self.vectorizer.transform([query.lower()])
            proba = self.classifier.predict_proba(query_vec)[0]
            
            # Get top k indices
            top_indices = proba.argsort()[-k:][::-1]
            
            results = []
            for idx in top_indices:
                intent = self.label_encoder.inverse_transform([idx])[0]
                conf = float(proba[idx])
                results.append((intent, conf))
            
            return results
            
        except Exception as e:
            logger.warning("intent_top_k_prediction_failed", error=str(e))
            return [("unknown", 0.0)]


# Global model instance
_model: Optional[IntentClassifierModel] = None


def get_model() -> IntentClassifierModel:
    """Get or initialize the global intent classifier model."""
    global _model
    
    if _model is None:
        _model = IntentClassifierModel()
        _model.load()
    
    return _model


def classify_with_model(query: str) -> tuple[str, float]:
    """
    Classify query using fine-tuned model.
    
    This replaces the Haiku LLM call in Pass 2.
    
    Args:
        query: User query string
        
    Returns:
        (intent, confidence) or ("unknown", 0.0) if model not available
    """
    model = get_model()
    
    if not model.is_loaded:
        return "unknown", 0.0
    
    return model.predict(query)


# ═══════════════════════════════════════════════════════════════════════════════
# PERSONALIZED INTENT BIASING
# ═══════════════════════════════════════════════════════════════════════════════


def get_user_intent_bias(user_id: str, db: Session, days: int = 30) -> dict[str, float]:
    """
    Get personalized intent bias for a user based on recent history.
    
    Looks up user's top-3 most frequent intents from the last N days.
    
    Args:
        user_id: User ID
        db: Database session
        days: Number of days to look back
        
    Returns:
        Dict mapping intent -> bias multiplier (default 1.0, boosted intents 1.2)
    """
    from ..db.models import AuditLog
    
    bias = {intent: 1.0 for intent in INTENT_LABELS}
    
    try:
        cutoff = datetime.utcnow() - timedelta(days=days)
        
        # Get top 3 intents for user
        results = (
            db.query(AuditLog.intent, func.count(AuditLog.id).label("count"))
            .filter(
                AuditLog.user_id == user_id,
                AuditLog.created_at >= cutoff,
                AuditLog.intent.isnot(None),
            )
            .group_by(AuditLog.intent)
            .order_by(func.count(AuditLog.id).desc())
            .limit(3)
            .all()
        )
        
        # Apply boost (1.2x) for frequent intents
        for intent, count in results:
            if intent in bias and count >= 2:  # At least 2 uses
                bias[intent] = 1.2
                logger.debug(
                    "intent_bias_applied",
                    user_id=user_id,
                    intent=intent,
                    count=count,
                    boost=1.2,
                )
        
        return bias
        
    except Exception as e:
        logger.warning("intent_bias_lookup_failed", error=str(e))
        return bias


def apply_intent_bias(
    intent_scores: list[tuple[str, float]],
    bias: dict[str, float],
) -> list[tuple[str, float]]:
    """
    Apply personalized bias to intent scores.
    
    Args:
        intent_scores: List of (intent, confidence) tuples
        bias: Dict mapping intent -> multiplier
        
    Returns:
        Re-sorted list of (intent, adjusted_confidence)
    """
    adjusted = []
    for intent, confidence in intent_scores:
        multiplier = bias.get(intent, 1.0)
        adjusted.append((intent, min(1.0, confidence * multiplier)))
    
    # Sort by adjusted confidence
    adjusted.sort(key=lambda x: x[1], reverse=True)
    
    return adjusted


# ═══════════════════════════════════════════════════════════════════════════════
# DYNAMIC CLARIFICATION OPTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def generate_dynamic_clarification(
    query: str,
    user_department: str,
    user_access_level: int,
    db: Session,
) -> list[str]:
    """
    Generate clarification options dynamically from actual data.
    
    Instead of hardcoded strings, pulls from:
    - Document titles available to the user
    - Known data tables/categories
    
    Args:
        query: Original user query
        user_department: User's department filter
        user_access_level: User's access level (1-4)
        db: Database session
        
    Returns:
        List of 2-4 clarification option strings
    """
    from ..db.models import Document
    
    options = []
    query_lower = query.lower()
    
    try:
        # Get relevant document titles
        docs = (
            db.query(Document.title)
            .filter(
                Document.department.in_([user_department, "GENERAL"]),
                Document.access_level <= f"L{user_access_level}",
                Document.status == "indexed",
            )
            .order_by(Document.updated_at.desc())
            .limit(10)
            .all()
        )
        
        doc_titles = [d.title for d in docs]
        
        # Match query terms to documents
        matching_docs = []
        query_words = set(query_lower.split())
        for title in doc_titles:
            title_words = set(title.lower().split())
            if query_words & title_words:  # Any overlap
                matching_docs.append(title)
        
        # Generate document-based options
        if matching_docs:
            for title in matching_docs[:2]:
                options.append(f'Search in "{title}"')
        elif doc_titles:
            # Suggest top recent documents
            options.append(f'Search in "{doc_titles[0]}"')
        
        # Add analytics options if query mentions data terms
        data_terms = {"invoice", "revenue", "expense", "p&l", "report", "data", "count", "total"}
        if query_words & data_terms:
            options.append("Show financial data dashboard")
            options.append("List invoices this month")
        
        # Add document listing if asking about documents
        doc_terms = {"document", "file", "policy", "procedure", "documents", "files"}
        if query_words & doc_terms:
            options.append(f"List all {user_department} documents")
        
        # Fallback generic options
        if len(options) < 2:
            options.extend([
                "Search all documents",
                "What can EAIP help with?",
            ])
        
        return options[:4]  # Max 4 options
        
    except Exception as e:
        logger.warning("dynamic_clarification_failed", error=str(e))
        return [
            "Search documents",
            "Query financial data",
            "What can EAIP help with?",
        ]


# ═══════════════════════════════════════════════════════════════════════════════
# TRAINING DATA EXPORT
# ═══════════════════════════════════════════════════════════════════════════════


def export_training_data(db: Session, output_path: Optional[Path] = None) -> int:
    """
    Export (query, intent) pairs from audit_log as training data.
    
    Output format: JSONL with {"text": query, "label": intent}
    
    Args:
        db: Database session
        output_path: Where to save (default: MODEL_DIR/intent_training_data.jsonl)
        
    Returns:
        Number of records exported
    """
    from ..db.models import AuditLog
    
    if output_path is None:
        output_path = TRAINING_DATA_PATH
    
    # Ensure directory exists
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    try:
        # Get all query/intent pairs with valid intents
        records = (
            db.query(AuditLog.query, AuditLog.intent)
            .filter(
                AuditLog.query.isnot(None),
                AuditLog.intent.isnot(None),
                AuditLog.intent.in_(INTENT_LABELS),
            )
            .all()
        )
        
        # Write to JSONL
        count = 0
        with open(output_path, "w", encoding="utf-8") as f:
            for query, intent in records:
                if query and intent:
                    f.write(json.dumps({
                        "text": query.strip(),
                        "label": intent,
                    }) + "\n")
                    count += 1
        
        logger.info(
            "training_data_exported",
            count=count,
            path=str(output_path),
        )
        
        return count
        
    except Exception as e:
        logger.error("training_data_export_failed", error=str(e))
        return 0


def train_model(
    training_data_path: Optional[Path] = None,
    min_samples: int = 50,
) -> bool:
    """
    Train the intent classifier model from exported data.
    
    Uses TF-IDF + Logistic Regression (can be upgraded to DistilBERT).
    
    Args:
        training_data_path: Path to JSONL training data
        min_samples: Minimum samples required to train
        
    Returns:
        True if training succeeded
    """
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.preprocessing import LabelEncoder
        from sklearn.model_selection import train_test_split
        from sklearn.metrics import classification_report
    except ImportError:
        logger.error("sklearn_not_installed")
        return False
    
    if training_data_path is None:
        training_data_path = TRAINING_DATA_PATH
    
    if not training_data_path.exists():
        logger.error("training_data_not_found", path=str(training_data_path))
        return False
    
    try:
        # Load training data
        texts = []
        labels = []
        
        with open(training_data_path, "r", encoding="utf-8") as f:
            for line in f:
                record = json.loads(line)
                texts.append(record["text"].lower())
                labels.append(record["label"])
        
        if len(texts) < min_samples:
            logger.warning(
                "insufficient_training_data",
                count=len(texts),
                required=min_samples,
            )
            return False
        
        # Filter out labels with too few samples (need at least 2 for stratified split)
        from collections import Counter
        label_counts = Counter(labels)
        valid_labels = {label for label, count in label_counts.items() if count >= 2}
        
        if len(valid_labels) < 2:
            logger.error("insufficient_label_variety", valid_labels=len(valid_labels))
            return False
        
        # Filter data to only include valid labels
        filtered_texts = []
        filtered_labels = []
        for text, label in zip(texts, labels):
            if label in valid_labels:
                filtered_texts.append(text)
                filtered_labels.append(label)
        
        texts = filtered_texts
        labels = filtered_labels
        
        logger.info(
            "training_started",
            samples=len(texts),
            unique_labels=len(set(labels)),
            filtered_out=min_samples - len(texts) if len(texts) < min_samples else 0,
        )
        
        # Encode labels - fit only on labels in the data
        label_encoder = LabelEncoder()
        label_encoder.fit(labels)  # Fit on labels in training data only
        y = label_encoder.transform(labels)
        
        # TF-IDF vectorization
        vectorizer = TfidfVectorizer(
            max_features=5000,
            ngram_range=(1, 2),
            min_df=1,  # Lowered from 2 for smaller datasets
            max_df=0.95,
        )
        X = vectorizer.fit_transform(texts)
        
        # Split data - use stratify only if enough samples per class
        try:
            X_train, X_test, y_train, y_test = train_test_split(
                X, y, test_size=0.2, random_state=42, stratify=y
            )
        except ValueError:
            # Fallback to non-stratified split
            logger.warning("stratified_split_failed_using_random")
            X_train, X_test, y_train, y_test = train_test_split(
                X, y, test_size=0.2, random_state=42
            )
        
        # Train logistic regression
        # Note: multi_class parameter removed in sklearn 1.8+ (now default)
        classifier = LogisticRegression(
            solver="lbfgs",
            max_iter=1000,
            class_weight="balanced",
        )
        classifier.fit(X_train, y_train)
        
        # Evaluate
        y_pred = classifier.predict(X_test)
        
        # Get labels that appear in test set for proper classification report
        test_labels_present = list(set(y_test))
        report = classification_report(
            y_test, y_pred,
            labels=test_labels_present,
            target_names=[label_encoder.classes_[i] for i in test_labels_present],
            output_dict=True,
            zero_division=0,
        )
        accuracy = report["accuracy"]
        
        logger.info(
            "training_completed",
            accuracy=f"{accuracy:.2%}",
            test_samples=len(y_test),
        )
        
        # Save model
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        
        model_data = {
            "vectorizer": vectorizer,
            "classifier": classifier,
            "label_encoder": label_encoder,
            "accuracy": accuracy,
            "trained_at": datetime.utcnow().isoformat(),
            "sample_count": len(texts),
        }
        
        with open(MODEL_PATH, "wb") as f:
            pickle.dump(model_data, f)
        
        logger.info("model_saved", path=str(MODEL_PATH))
        
        # Reload the global model
        global _model
        _model = None
        get_model()
        
        return True
        
    except Exception as e:
        logger.error("training_failed", error=str(e))
        return False


# ═══════════════════════════════════════════════════════════════════════════════
# MODEL STATUS
# ═══════════════════════════════════════════════════════════════════════════════


def get_model_status() -> dict:
    """
    Get status of the fine-tuned model.
    
    Returns dict with model availability and metadata.
    """
    model = get_model()
    
    if not model.is_loaded:
        return {
            "available": False,
            "reason": "Model not trained yet",
            "path": str(MODEL_PATH),
        }
    
    try:
        with open(MODEL_PATH, "rb") as f:
            model_data = pickle.load(f)
        
        return {
            "available": True,
            "accuracy": model_data.get("accuracy"),
            "trained_at": model_data.get("trained_at"),
            "sample_count": model_data.get("sample_count"),
            "classes": len(model_data["label_encoder"].classes_),
            "path": str(MODEL_PATH),
        }
        
    except Exception as e:
        return {
            "available": model.is_loaded,
            "error": str(e),
        }
