"""
EAIP User Personalization System — Phase 25.

Adapts responses based on user profile, role, history, and preferences:
- User profile building from role, department, and query history
- Response personalization based on expertise level
- Context-aware document prioritization
- Personalized query suggestions
- Response verbosity/formality adjustment

Usage:
    from eaip.core.user_personalization import (
        build_user_profile,
        personalize_response,
        get_personalized_context,
        adjust_verbosity,
    )
    
    # Get user profile
    profile = build_user_profile(db, user_id)
    
    # Personalize response
    response = personalize_response(raw_response, profile)
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Optional

from sqlalchemy import func, desc
from sqlalchemy.orm import Session

from ..db.models import (
    User,
    UserMemory,
    QueryLog,
    ConversationTurn,
    Conversation,
    Document,
)

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS & CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


class ExpertiseLevel(str, Enum):
    """User expertise level for response calibration."""
    NOVICE = "novice"  # New user, needs detailed explanations
    INTERMEDIATE = "intermediate"  # Familiar with system, moderate detail
    ADVANCED = "advanced"  # Power user, prefers concise responses
    EXPERT = "expert"  # Domain expert, technical details welcome


class VerbosityLevel(str, Enum):
    """Response verbosity preference."""
    BRIEF = "brief"  # Short, to the point
    NORMAL = "normal"  # Standard detail level
    DETAILED = "detailed"  # Comprehensive explanations
    VERBOSE = "verbose"  # Full details with examples


class FormalityLevel(str, Enum):
    """Response formality level."""
    CASUAL = "casual"
    PROFESSIONAL = "professional"
    FORMAL = "formal"


# Default preferences
DEFAULT_EXPERTISE = ExpertiseLevel.INTERMEDIATE
DEFAULT_VERBOSITY = VerbosityLevel.NORMAL
DEFAULT_FORMALITY = FormalityLevel.PROFESSIONAL

# Expertise thresholds based on query count
QUERY_COUNT_INTERMEDIATE = 10
QUERY_COUNT_ADVANCED = 50
QUERY_COUNT_EXPERT = 200

# Role-based expertise mapping
ROLE_EXPERTISE_MAP = {
    1: ExpertiseLevel.NOVICE,  # Entry level
    2: ExpertiseLevel.INTERMEDIATE,  # Junior
    3: ExpertiseLevel.INTERMEDIATE,  # Mid-level
    4: ExpertiseLevel.ADVANCED,  # Senior
    5: ExpertiseLevel.EXPERT,  # Lead/Manager
}

# Department interest mapping
DEPARTMENT_TOPICS = {
    "IT": ["technical", "systems", "infrastructure", "security", "software"],
    "HR": ["employees", "policies", "leave", "recruitment", "performance"],
    "FINANCE": ["budget", "expenses", "invoices", "revenue", "reports"],
    "OPERATIONS": ["processes", "efficiency", "workflow", "compliance"],
    "MANAGEMENT": ["strategy", "metrics", "performance", "planning"],
    "SALES": ["clients", "targets", "pipeline", "revenue"],
    "LEGAL": ["compliance", "contracts", "regulations", "policies"],
}


# ═══════════════════════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class UserProfile:
    """Comprehensive user profile for personalization."""
    user_id: str
    name: Optional[str] = None
    email: Optional[str] = None
    department: Optional[str] = None
    role_title: Optional[str] = None
    role_level: int = 3
    access_level: str = "L1"
    
    # Computed attributes
    expertise_level: ExpertiseLevel = DEFAULT_EXPERTISE
    verbosity_preference: VerbosityLevel = DEFAULT_VERBOSITY
    formality_preference: FormalityLevel = DEFAULT_FORMALITY
    
    # Usage statistics
    total_queries: int = 0
    queries_last_30_days: int = 0
    avg_query_complexity: float = 0.5
    
    # Preferences learned from history
    preferred_topics: list[str] = field(default_factory=list)
    preferred_doc_types: list[str] = field(default_factory=list)
    known_acronyms: list[str] = field(default_factory=list)
    frequent_intents: dict[str, int] = field(default_factory=dict)
    
    # Memory-based preferences
    memories: list[dict] = field(default_factory=list)
    
    # User-defined settings (from DB)
    custom_settings: dict = field(default_factory=dict)


@dataclass
class PersonalizationContext:
    """Context for personalizing a specific response."""
    profile: UserProfile
    current_query: str
    detected_intent: Optional[str] = None
    
    # Adjustments to apply
    should_simplify: bool = False
    should_add_context: bool = False
    should_use_jargon: bool = True
    include_examples: bool = False
    max_response_length: Optional[int] = None
    
    # Document filtering hints
    prioritize_departments: list[str] = field(default_factory=list)
    boost_doc_types: list[str] = field(default_factory=list)


@dataclass
class PersonalizationResult:
    """Result of personalizing a response."""
    original_response: str
    personalized_response: str
    adjustments_made: list[str]
    profile_used: UserProfile


# ═══════════════════════════════════════════════════════════════════════════════
# PROFILE BUILDING
# ═══════════════════════════════════════════════════════════════════════════════


def build_user_profile(
    db: Session,
    user_id: str,
    include_memories: bool = True,
    include_history: bool = True,
) -> Optional[UserProfile]:
    """
    Build a comprehensive user profile from database.
    
    Args:
        db: Database session
        user_id: User ID
        include_memories: Whether to include memory-based preferences
        include_history: Whether to analyze query history
        
    Returns:
        UserProfile or None if user not found
    """
    # Get base user info
    user = db.query(User).filter(User.id == user_id).first()
    
    if not user:
        return None
    
    profile = UserProfile(
        user_id=user_id,
        name=user.name,
        email=user.email,
        department=user.department,
        role_title=user.role_title,
        role_level=user.role_level,
        access_level=user.access_level,
    )
    
    # Load custom settings
    if user.settings:
        profile.custom_settings = user.settings
        
        # Apply custom preferences
        if "verbosity" in user.settings:
            try:
                profile.verbosity_preference = VerbosityLevel(user.settings["verbosity"])
            except ValueError:
                pass
        
        if "formality" in user.settings:
            try:
                profile.formality_preference = FormalityLevel(user.settings["formality"])
            except ValueError:
                pass
    
    # Analyze query history
    if include_history:
        _enrich_profile_from_history(db, profile)
    
    # Load memories
    if include_memories:
        _enrich_profile_from_memories(db, profile)
    
    # Compute expertise level
    profile.expertise_level = _compute_expertise_level(profile)
    
    # Set department-based topic interests
    if profile.department and profile.department in DEPARTMENT_TOPICS:
        profile.preferred_topics.extend(DEPARTMENT_TOPICS[profile.department])
    
    logger.debug(
        f"Built profile for {user_id}: expertise={profile.expertise_level.value}, "
        f"verbosity={profile.verbosity_preference.value}, queries={profile.total_queries}"
    )
    
    return profile


def _enrich_profile_from_history(
    db: Session,
    profile: UserProfile,
) -> None:
    """Analyze query history to enrich user profile."""
    # Total queries
    profile.total_queries = db.query(QueryLog).filter(
        QueryLog.user_id == profile.user_id
    ).count()
    
    # Queries in last 30 days
    cutoff = datetime.utcnow() - timedelta(days=30)
    profile.queries_last_30_days = db.query(QueryLog).filter(
        QueryLog.user_id == profile.user_id,
        QueryLog.created_at >= cutoff,
    ).count()
    
    # Intent distribution
    intent_counts = db.query(
        QueryLog.intent,
        func.count(QueryLog.id)
    ).filter(
        QueryLog.user_id == profile.user_id,
        QueryLog.intent.isnot(None),
    ).group_by(QueryLog.intent).all()
    
    profile.frequent_intents = {intent: count for intent, count in intent_counts}
    
    # Average query complexity (if agentic flag is tracked)
    complex_count = db.query(QueryLog).filter(
        QueryLog.user_id == profile.user_id,
        QueryLog.used_agentic == True,
    ).count()
    
    if profile.total_queries > 0:
        profile.avg_query_complexity = complex_count / profile.total_queries


def _enrich_profile_from_memories(
    db: Session,
    profile: UserProfile,
) -> None:
    """Load user memories to enrich profile."""
    memories = db.query(UserMemory).filter(
        UserMemory.user_id == profile.user_id,
        UserMemory.confidence >= 0.5,
    ).order_by(
        UserMemory.last_seen.desc()
    ).limit(20).all()
    
    for mem in memories:
        profile.memories.append({
            "topic": mem.topic,
            "fact": mem.fact,
            "confidence": float(mem.confidence),
        })
        
        # Extract specific preferences
        if mem.topic == "terminology":
            # Extract potential acronyms
            words = mem.fact.upper().split()
            for word in words:
                if len(word) <= 5 and word.isalpha():
                    profile.known_acronyms.append(word)
        
        if mem.topic == "document_preference":
            profile.preferred_topics.append(mem.fact)
        
        if mem.topic == "communication_style":
            # Try to infer verbosity preference
            fact_lower = mem.fact.lower()
            if "brief" in fact_lower or "short" in fact_lower or "concise" in fact_lower:
                profile.verbosity_preference = VerbosityLevel.BRIEF
            elif "detailed" in fact_lower or "comprehensive" in fact_lower:
                profile.verbosity_preference = VerbosityLevel.DETAILED


def _compute_expertise_level(profile: UserProfile) -> ExpertiseLevel:
    """Compute expertise level from profile data."""
    # Start with role-based expertise
    base_expertise = ROLE_EXPERTISE_MAP.get(profile.role_level, ExpertiseLevel.INTERMEDIATE)
    
    # Adjust based on query count
    if profile.total_queries >= QUERY_COUNT_EXPERT:
        return ExpertiseLevel.EXPERT
    elif profile.total_queries >= QUERY_COUNT_ADVANCED:
        return max(base_expertise, ExpertiseLevel.ADVANCED, key=lambda x: list(ExpertiseLevel).index(x))
    elif profile.total_queries >= QUERY_COUNT_INTERMEDIATE:
        return max(base_expertise, ExpertiseLevel.INTERMEDIATE, key=lambda x: list(ExpertiseLevel).index(x))
    elif profile.total_queries < 5:
        return ExpertiseLevel.NOVICE
    
    return base_expertise


def get_anonymous_profile(department: Optional[str] = None) -> UserProfile:
    """Get a default profile for anonymous users."""
    profile = UserProfile(
        user_id="anonymous",
        department=department,
        expertise_level=ExpertiseLevel.INTERMEDIATE,
        verbosity_preference=VerbosityLevel.NORMAL,
    )
    
    if department and department in DEPARTMENT_TOPICS:
        profile.preferred_topics.extend(DEPARTMENT_TOPICS[department])
    
    return profile


# ═══════════════════════════════════════════════════════════════════════════════
# PERSONALIZATION
# ═══════════════════════════════════════════════════════════════════════════════


def get_personalized_context(
    profile: UserProfile,
    query: str,
    intent: Optional[str] = None,
) -> PersonalizationContext:
    """
    Build personalization context for a query.
    
    Args:
        profile: User profile
        query: Current query text
        intent: Detected query intent
        
    Returns:
        PersonalizationContext with adjustments to apply
    """
    context = PersonalizationContext(
        profile=profile,
        current_query=query,
        detected_intent=intent,
    )
    
    # Simplify for novice users
    if profile.expertise_level == ExpertiseLevel.NOVICE:
        context.should_simplify = True
        context.should_add_context = True
        context.include_examples = True
        context.should_use_jargon = False
    
    # Expert users get concise responses
    elif profile.expertise_level == ExpertiseLevel.EXPERT:
        context.should_use_jargon = True
        context.should_add_context = False
    
    # Apply verbosity preference
    if profile.verbosity_preference == VerbosityLevel.BRIEF:
        context.max_response_length = 500
        context.include_examples = False
    elif profile.verbosity_preference == VerbosityLevel.VERBOSE:
        context.include_examples = True
        context.should_add_context = True
    
    # Document prioritization
    context.prioritize_departments = [profile.department] if profile.department else []
    
    # Add frequently used doc types
    context.boost_doc_types = profile.preferred_doc_types.copy()
    
    return context


def personalize_response(
    response: str,
    profile: UserProfile,
    context: Optional[PersonalizationContext] = None,
) -> PersonalizationResult:
    """
    Personalize a response based on user profile.
    
    Args:
        response: Original response text
        profile: User profile
        context: Optional personalization context
        
    Returns:
        PersonalizationResult with adjusted response
    """
    adjustments = []
    personalized = response
    
    # Apply verbosity adjustment
    if profile.verbosity_preference == VerbosityLevel.BRIEF:
        personalized = _make_brief(personalized)
        adjustments.append("brevity")
    elif profile.verbosity_preference == VerbosityLevel.DETAILED and len(personalized) < 200:
        adjustments.append("noted:detail_preferred")
    
    # Add context for novice users
    if profile.expertise_level == ExpertiseLevel.NOVICE:
        if not _has_explanation_markers(personalized):
            adjustments.append("noted:novice_may_need_more_context")
    
    # Formality adjustment
    if profile.formality_preference == FormalityLevel.CASUAL:
        personalized = _make_casual(personalized)
        adjustments.append("casual_tone")
    elif profile.formality_preference == FormalityLevel.FORMAL:
        personalized = _make_formal(personalized)
        adjustments.append("formal_tone")
    
    return PersonalizationResult(
        original_response=response,
        personalized_response=personalized,
        adjustments_made=adjustments,
        profile_used=profile,
    )


def _make_brief(text: str) -> str:
    """Make response more brief."""
    # Remove common verbose patterns
    lines = text.split("\n")
    
    # Filter out filler sentences
    filler_starts = [
        "as mentioned",
        "in other words",
        "to elaborate",
        "additionally,",
        "furthermore,",
        "in summary,",
    ]
    
    filtered = []
    for line in lines:
        line_lower = line.lower().strip()
        if not any(line_lower.startswith(f) for f in filler_starts):
            filtered.append(line)
    
    return "\n".join(filtered)


def _make_casual(text: str) -> str:
    """Make response more casual."""
    replacements = [
        ("However,", "But"),
        ("Therefore,", "So"),
        ("Additionally,", "Also,"),
        ("Furthermore,", "Plus,"),
        ("Subsequently,", "Then"),
        ("Please note that", "Just so you know,"),
        ("It is important to", "You should"),
        ("I would recommend", "I'd suggest"),
    ]
    
    result = text
    for old, new in replacements:
        result = result.replace(old, new)
    
    return result


def _make_formal(text: str) -> str:
    """Make response more formal."""
    replacements = [
        ("can't", "cannot"),
        ("won't", "will not"),
        ("didn't", "did not"),
        ("doesn't", "does not"),
        ("I'd", "I would"),
        ("You'd", "You would"),
        ("Here's", "Here is"),
        ("That's", "That is"),
    ]
    
    result = text
    for old, new in replacements:
        result = result.replace(old, new)
    
    return result


def _has_explanation_markers(text: str) -> bool:
    """Check if text already has explanatory content."""
    markers = [
        "this means",
        "in other words",
        "for example",
        "for instance",
        "such as",
        "specifically",
        "explains",
        "refers to",
    ]
    text_lower = text.lower()
    return any(marker in text_lower for marker in markers)


# ═══════════════════════════════════════════════════════════════════════════════
# SYSTEM PROMPT PERSONALIZATION
# ═══════════════════════════════════════════════════════════════════════════════


def build_personalized_system_prompt(
    base_prompt: str,
    profile: UserProfile,
) -> str:
    """
    Add personalization instructions to system prompt.
    
    Args:
        base_prompt: Base system prompt
        profile: User profile
        
    Returns:
        Enhanced system prompt with personalization
    """
    instructions = []
    
    # Expertise-based instructions
    if profile.expertise_level == ExpertiseLevel.NOVICE:
        instructions.extend([
            "The user is new to the system. Provide clear explanations.",
            "Avoid technical jargon or explain acronyms when used.",
            "Include examples when helpful.",
        ])
    elif profile.expertise_level == ExpertiseLevel.EXPERT:
        instructions.extend([
            "The user is an expert. Be concise and technical.",
            "Skip basic explanations unless asked.",
        ])
    
    # Verbosity instructions
    if profile.verbosity_preference == VerbosityLevel.BRIEF:
        instructions.append("Keep responses brief and to the point.")
    elif profile.verbosity_preference == VerbosityLevel.DETAILED:
        instructions.append("Provide detailed explanations with context.")
    
    # Department context
    if profile.department:
        instructions.append(f"The user works in {profile.department} department.")
    
    # Formality
    if profile.formality_preference == FormalityLevel.CASUAL:
        instructions.append("Use a friendly, casual tone.")
    elif profile.formality_preference == FormalityLevel.FORMAL:
        instructions.append("Maintain a formal, professional tone.")
    
    # Add known context from memories
    if profile.memories:
        memory_context = []
        for mem in profile.memories[:5]:  # Top 5 memories
            memory_context.append(f"- {mem['topic']}: {mem['fact']}")
        if memory_context:
            instructions.append("User context:\n" + "\n".join(memory_context))
    
    if not instructions:
        return base_prompt
    
    personalization_block = "\n\n## User Personalization\n" + "\n".join(f"- {i}" for i in instructions)
    
    return base_prompt + personalization_block


def get_personalization_summary(profile: UserProfile) -> str:
    """Get a human-readable summary of personalization settings."""
    lines = [
        f"**User Profile Summary**",
        f"- Name: {profile.name or 'Unknown'}",
        f"- Department: {profile.department or 'Not specified'}",
        f"- Role: {profile.role_title or 'Not specified'} (Level {profile.role_level})",
        f"- Expertise: {profile.expertise_level.value}",
        f"- Verbosity: {profile.verbosity_preference.value}",
        f"- Formality: {profile.formality_preference.value}",
        f"- Total queries: {profile.total_queries}",
        f"- Recent activity: {profile.queries_last_30_days} queries (30 days)",
    ]
    
    if profile.frequent_intents:
        top_intents = sorted(profile.frequent_intents.items(), key=lambda x: -x[1])[:3]
        lines.append(f"- Top intents: {', '.join(i[0] for i in top_intents)}")
    
    if profile.memories:
        lines.append(f"- Learned preferences: {len(profile.memories)} items")
    
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENT BOOSTING
# ═══════════════════════════════════════════════════════════════════════════════


def get_personalized_doc_boost(
    doc_metadata: dict,
    profile: UserProfile,
) -> float:
    """
    Calculate a boost multiplier for a document based on user profile.
    
    Args:
        doc_metadata: Document metadata dict
        profile: User profile
        
    Returns:
        Boost multiplier (0.5 - 1.5)
    """
    boost = 1.0
    
    # Department match
    doc_department = doc_metadata.get("department", "").upper()
    if profile.department and doc_department == profile.department.upper():
        boost *= 1.2
    
    # Access level match (prefer docs at user's level)
    doc_access = doc_metadata.get("access_level", "L1")
    if doc_access == profile.access_level:
        boost *= 1.1
    
    # Topic match with preferences
    doc_tags = doc_metadata.get("tags", "").lower()
    for topic in profile.preferred_topics:
        if topic.lower() in doc_tags:
            boost *= 1.1
            break
    
    # Cap the boost
    return min(max(boost, 0.5), 1.5)


def prioritize_results_for_user(
    results: list[dict],
    profile: UserProfile,
    score_key: str = "score",
) -> list[dict]:
    """
    Re-rank search results based on user profile.
    
    Args:
        results: Search results with metadata
        profile: User profile
        score_key: Key for the score field
        
    Returns:
        Re-ranked results
    """
    if not results or not profile:
        return results
    
    boosted = []
    for result in results:
        boost = get_personalized_doc_boost(result.get("metadata", result), profile)
        result_copy = result.copy()
        original_score = result.get(score_key, 0.0)
        result_copy[score_key] = original_score * boost
        result_copy["_personalization_boost"] = boost
        boosted.append(result_copy)
    
    boosted.sort(key=lambda x: x.get(score_key, 0), reverse=True)
    
    return boosted


# ═══════════════════════════════════════════════════════════════════════════════
# SETTINGS MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════


def update_user_preferences(
    db: Session,
    user_id: str,
    verbosity: Optional[str] = None,
    formality: Optional[str] = None,
    **kwargs,
) -> bool:
    """
    Update user personalization preferences.
    
    Args:
        db: Database session
        user_id: User ID
        verbosity: New verbosity preference
        formality: New formality preference
        **kwargs: Additional preferences
        
    Returns:
        True if successful
    """
    user = db.query(User).filter(User.id == user_id).first()
    
    if not user:
        return False
    
    settings = user.settings or {}
    
    if verbosity:
        try:
            VerbosityLevel(verbosity)  # Validate
            settings["verbosity"] = verbosity
        except ValueError:
            pass
    
    if formality:
        try:
            FormalityLevel(formality)  # Validate
            settings["formality"] = formality
        except ValueError:
            pass
    
    for key, value in kwargs.items():
        if value is not None:
            settings[key] = value
    
    user.settings = settings
    db.commit()
    
    logger.info(f"Updated preferences for user {user_id}: {settings}")
    return True


def get_preference_options() -> dict:
    """Get available personalization options for UI."""
    return {
        "verbosity": [
            {"value": v.value, "label": v.value.title(), "description": _get_verbosity_desc(v)}
            for v in VerbosityLevel
        ],
        "formality": [
            {"value": f.value, "label": f.value.title(), "description": _get_formality_desc(f)}
            for f in FormalityLevel
        ],
        "expertise": [
            {"value": e.value, "label": e.value.title(), "description": _get_expertise_desc(e)}
            for e in ExpertiseLevel
        ],
    }


def _get_verbosity_desc(v: VerbosityLevel) -> str:
    descs = {
        VerbosityLevel.BRIEF: "Short, direct answers",
        VerbosityLevel.NORMAL: "Balanced detail level",
        VerbosityLevel.DETAILED: "Comprehensive explanations",
        VerbosityLevel.VERBOSE: "Maximum detail with examples",
    }
    return descs.get(v, "")


def _get_formality_desc(f: FormalityLevel) -> str:
    descs = {
        FormalityLevel.CASUAL: "Friendly, conversational",
        FormalityLevel.PROFESSIONAL: "Standard business tone",
        FormalityLevel.FORMAL: "Highly formal language",
    }
    return descs.get(f, "")


def _get_expertise_desc(e: ExpertiseLevel) -> str:
    descs = {
        ExpertiseLevel.NOVICE: "New user, needs explanations",
        ExpertiseLevel.INTERMEDIATE: "Familiar with basics",
        ExpertiseLevel.ADVANCED: "Experienced user",
        ExpertiseLevel.EXPERT: "Domain expert",
    }
    return descs.get(e, "")
