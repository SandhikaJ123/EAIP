"""
EAIP Core Module

Contains shared infrastructure:
- LLM client with fallback chain
- Caching service
- Circuit breaker
- Access control (scope resolver)
- Security (injection detection, PII)
- Document processing (chunker, cleaner)
- Query processing (rewriter, decomposer, coreference)
- Retrieval configuration
- Context management (compression, token estimation)
- Observability (Langfuse)
"""

from .llm_client import call_haiku, call_sonnet, LLMMessage
from .scope_resolver import resolve_qdrant_filter, resolve_sql_filter, UserContext
from .cache_service import cache_response, lookup_cache, CacheResult
from .circuit_breaker import CircuitBreaker, get_breaker
from .retrieval_config import get_top_k, needs_retrieval
from .chunk_cleaner import clean_chunk, CleanResult
from .context_manager import (
    ConversationContext,
    estimate_tokens,
    microcompact,
    context_collapse,
    compress_context,
    build_eaip_context,
    extract_reasoning,
)

# Optional imports (may fail if dependencies missing)
try:
    from .chunker import Chunk
except ImportError:
    Chunk = None

try:
    from .citation_parser import parse_citations, CitationRef
except ImportError:
    parse_citations = None
    CitationRef = None

try:
    from .query_rewriter import rewrite_query
except ImportError:
    rewrite_query = None

try:
    from .query_understanding import (
        understand_query, 
        QueryUnderstanding,
        # Enhanced functions
        understand_query_enhanced,
        stream_understand_query,
        # Dataclasses
        ClarificationRequest,
        SlotFillRequest,
        QueryComplexity,
        TemporalContext,
        ConversationMemory,
        SafetyResult,
        DecomposedQuery,
        # Enums
        UnderstandingQuality,
        SafetyClassification,
        # Utilities
        resolve_temporal,
        score_complexity,
        classify_safety,
        detect_missing_slots,
        generate_followup_suggestions,
        get_conversation_memory,
        update_conversation_memory,
        clear_conversation_memory,
        decompose_query as decompose_query_enhanced,
        QueryResult,
    )
except ImportError:
    understand_query = None
    QueryUnderstanding = None
    understand_query_enhanced = None
    stream_understand_query = None
    ClarificationRequest = None
    SlotFillRequest = None
    QueryComplexity = None
    TemporalContext = None
    ConversationMemory = None
    SafetyResult = None
    DecomposedQuery = None
    UnderstandingQuality = None
    SafetyClassification = None
    resolve_temporal = None
    score_complexity = None
    classify_safety = None
    detect_missing_slots = None
    generate_followup_suggestions = None
    get_conversation_memory = None
    update_conversation_memory = None
    clear_conversation_memory = None
    decompose_query_enhanced = None
    QueryResult = None

try:
    from .query_decomposer import decompose_query
except ImportError:
    decompose_query = None

try:
    from .coreference_resolver import resolve_coreferences
except ImportError:
    resolve_coreferences = None

try:
    from .topic_switch_detector import detect_topic_switch
except ImportError:
    detect_topic_switch = None

try:
    from .hyde import embed_with_hyde, should_use_hyde
except ImportError:
    embed_with_hyde = None
    should_use_hyde = None

# Phase 11: Hallucination Detection
try:
    from .hallucination_detection import (
        check_kb_coverage,
        build_i_dont_know_response,
        verify_response_grounding,
        calibrate_confidence,
        add_confidence_indicator,
        add_hallucination_warning,
        KBCoverageResult,
        GroundingResult,
        ConfidenceReport,
    )
except ImportError:
    check_kb_coverage = None
    build_i_dont_know_response = None
    verify_response_grounding = None
    calibrate_confidence = None
    add_confidence_indicator = None
    add_hallucination_warning = None
    KBCoverageResult = None
    GroundingResult = None
    ConfidenceReport = None

# Phase 12: Agentic Multi-Step Reasoning
try:
    from .agentic_reasoning import (
        run_agentic_reasoning,
        should_use_agentic_reasoning,
        analyze_query_complexity,
        create_reasoning_plan,
        execute_tool,
        TOOLS,
        QueryComplexity,
        AgentResult,
    )
except ImportError:
    run_agentic_reasoning = None
    should_use_agentic_reasoning = None
    analyze_query_complexity = None
    create_reasoning_plan = None
    execute_tool = None
    TOOLS = None
    QueryComplexity = None
    AgentResult = None

# Phase 17: Citation Verification & Source Attribution
try:
    from .citation_verification import (
        verify_response,
        quick_grounding_check,
        add_inline_citations,
        Citation,
        VerificationResult,
    )
except ImportError:
    verify_response = None
    quick_grounding_check = None
    add_inline_citations = None
    Citation = None
    VerificationResult = None

# Phase 18: Adaptive Retrieval Strategy
try:
    from .adaptive_retrieval import (
        analyze_and_plan_retrieval,
        detect_query_type,
        estimate_query_complexity,
        generate_retrieval_strategy,
        get_preset_strategy,
        RetrievalStrategy as AdaptiveRetrievalStrategy,
        QueryComplexity as AdaptiveQueryComplexity,
        QueryType as AdaptiveQueryType,
    )
except ImportError:
    analyze_and_plan_retrieval = None
    detect_query_type = None
    estimate_query_complexity = None
    generate_retrieval_strategy = None
    get_preset_strategy = None
    AdaptiveRetrievalStrategy = None
    AdaptiveQueryComplexity = None
    AdaptiveQueryType = None

# Phase 19: Query Suggestions
try:
    from .query_suggestions import (
        get_autocomplete,
        get_popular_queries,
        get_related_queries,
        get_starter_suggestions,
        build_suggestion_index,
        QuerySuggestion,
    )
except ImportError:
    get_autocomplete = None
    get_popular_queries = None
    get_related_queries = None
    get_starter_suggestions = None
    build_suggestion_index = None
    QuerySuggestion = None

# Phase 20: Document Freshness & Staleness Detection
try:
    from .document_freshness import (
        get_document_freshness,
        get_freshness_for_documents,
        get_stale_documents,
        build_freshness_dashboard,
        generate_freshness_alerts,
        get_staleness_warning_for_response,
        classify_freshness,
        format_freshness_for_display,
        format_dashboard_for_display,
        DocumentFreshness,
        FreshnessDashboard,
        FreshnessAlert,
        FreshnessStatus,
    )
except ImportError:
    get_document_freshness = None
    get_freshness_for_documents = None
    get_stale_documents = None
    build_freshness_dashboard = None
    generate_freshness_alerts = None
    get_staleness_warning_for_response = None
    classify_freshness = None
    format_freshness_for_display = None
    format_dashboard_for_display = None
    DocumentFreshness = None
    FreshnessDashboard = None
    FreshnessAlert = None
    FreshnessStatus = None

# Phase 21: Engine Router & Dynamic Engine Selection
try:
    from .engine_router import (
        route_to_engine,
        assess_query_complexity,
        aggregate_engine_results,
        get_fallback_chain,
        should_use_web_search,
        should_use_agentic,
        get_engine_display_name,
        map_intent_to_engine,
        format_routing_decision,
        EngineType,
        RoutingStrategy,
        RoutingDecision,
        EngineMatch,
        EngineResult,
        AggregatedResult,
    )
except ImportError:
    route_to_engine = None
    assess_query_complexity = None
    aggregate_engine_results = None
    get_fallback_chain = None
    should_use_web_search = None
    should_use_agentic = None
    get_engine_display_name = None
    map_intent_to_engine = None
    format_routing_decision = None
    EngineType = None
    RoutingStrategy = None
    RoutingDecision = None
    EngineMatch = None
    EngineResult = None
    AggregatedResult = None

# Phase 22: Response Quality Scoring & Monitoring
try:
    from .response_quality import (
        score_response_quality,
        format_quality_for_display,
        should_alert_low_quality,
        get_quality_alert_message,
        compare_quality_scores,
        get_quality_level_color,
        ResponseQualityScore,
        QualityDimension,
        QualityLevel,
        QualityMetrics,
    )
except ImportError:
    score_response_quality = None
    format_quality_for_display = None
    should_alert_low_quality = None
    get_quality_alert_message = None
    compare_quality_scores = None
    get_quality_level_color = None
    ResponseQualityScore = None
    QualityDimension = None
    QualityLevel = None
    QualityMetrics = None

# Phase 23: Query Expansion & Synonym Handling
try:
    from .query_expansion import (
        expand_query_fast,
        expand_abbreviations_fast,
        add_synonyms_to_query,
        find_synonyms,
        get_search_queries_fast,
        get_synonym_info,
        expand_query_for_retrieval,
        generate_query_variants,
        is_complex_query,
        ABBREVIATIONS,
        ALL_SYNONYMS,
    )
except ImportError:
    expand_query_fast = None
    expand_abbreviations_fast = None
    add_synonyms_to_query = None
    find_synonyms = None
    get_search_queries_fast = None
    get_synonym_info = None
    expand_query_for_retrieval = None
    generate_query_variants = None
    is_complex_query = None
    ABBREVIATIONS = None
    ALL_SYNONYMS = None

# Phase 24: Chunk-Level Feedback
try:
    from .chunk_feedback import (
        record_chunk_feedback,
        update_chunk_quality_score,
        record_chunk_impression,
        get_chunk_boost_scores,
        apply_feedback_boost,
        get_chunk_analytics,
        get_feedback_summary,
        get_flagged_chunks,
        resolve_flagged_chunk,
        format_analytics_for_display,
        format_summary_for_display,
        ChunkBoost,
        ChunkAnalytics,
        FeedbackSummary,
        FeedbackResult,
        FeedbackReason,
    )
except ImportError:
    record_chunk_feedback = None
    update_chunk_quality_score = None
    record_chunk_impression = None
    get_chunk_boost_scores = None
    apply_feedback_boost = None
    get_chunk_analytics = None
    get_feedback_summary = None
    get_flagged_chunks = None
    resolve_flagged_chunk = None
    format_analytics_for_display = None
    format_summary_for_display = None
    ChunkBoost = None
    ChunkAnalytics = None
    FeedbackSummary = None
    FeedbackResult = None
    FeedbackReason = None

# Phase 25: User Personalization
try:
    from .user_personalization import (
        build_user_profile,
        get_anonymous_profile,
        get_personalized_context,
        personalize_response,
        build_personalized_system_prompt,
        get_personalization_summary,
        get_personalized_doc_boost,
        prioritize_results_for_user,
        update_user_preferences,
        get_preference_options,
        UserProfile,
        PersonalizationContext,
        PersonalizationResult,
        ExpertiseLevel,
        VerbosityLevel,
        FormalityLevel,
    )
except ImportError:
    build_user_profile = None
    get_anonymous_profile = None
    get_personalized_context = None
    personalize_response = None
    build_personalized_system_prompt = None
    get_personalization_summary = None
    get_personalized_doc_boost = None
    prioritize_results_for_user = None
    update_user_preferences = None
    get_preference_options = None
    UserProfile = None
    PersonalizationContext = None
    PersonalizationResult = None
    ExpertiseLevel = None
    VerbosityLevel = None
    FormalityLevel = None

# Phase 26: Multi-Language Support
try:
    from .multilingual import (
        detect_language,
        process_multilingual_query,
        translate_response,
        translate_simple,
        translate_with_llm,
        get_supported_languages,
        is_rtl_language,
        get_language_name,
        format_for_rtl,
        detect_and_format_response,
        Language,
        LanguageDetection,
        TranslationResult,
        MultilingualQueryResult,
    )
except ImportError:
    detect_language = None
    process_multilingual_query = None
    translate_response = None
    translate_simple = None
    translate_with_llm = None
    get_supported_languages = None
    is_rtl_language = None
    get_language_name = None
    format_for_rtl = None
    detect_and_format_response = None
    Language = None
    LanguageDetection = None
    TranslationResult = None
    MultilingualQueryResult = None

# Phase 27: A/B Testing Framework
try:
    from .ab_testing import (
        create_experiment,
        start_experiment,
        pause_experiment,
        stop_experiment,
        get_experiment,
        list_experiments,
        get_active_experiments,
        get_user_variant,
        get_variant_config,
        is_in_treatment,
        record_experiment_event,
        record_query_event,
        analyze_experiment,
        format_analysis_for_display,
        get_experiment_summary,
        Experiment,
        Variant,
        ExperimentStatus,
        ExperimentEvent,
        VariantStats,
        ExperimentAnalysis,
    )
except ImportError:
    create_experiment = None
    start_experiment = None
    pause_experiment = None
    stop_experiment = None
    get_experiment = None
    list_experiments = None
    get_active_experiments = None
    get_user_variant = None
    get_variant_config = None
    is_in_treatment = None
    record_experiment_event = None
    record_query_event = None
    analyze_experiment = None
    format_analysis_for_display = None
    get_experiment_summary = None
    Experiment = None
    Variant = None
    ExperimentStatus = None
    ExperimentEvent = None
    VariantStats = None
    ExperimentAnalysis = None

# Phase 28: Automated KB Maintenance
try:
    from .kb_maintenance import (
        run_maintenance_check,
        get_maintenance_issues,
        resolve_issue,
        defer_issue,
        generate_maintenance_report,
        format_report_for_display,
        get_maintenance_schedule,
        update_maintenance_schedule,
        should_run_maintenance,
        get_issue_count_by_doc,
        get_doc_health_status,
        clear_resolved_issues,
        detect_stale_content,
        detect_low_quality_content,
        detect_orphaned_content,
        detect_content_gaps,
        detect_duplicate_content,
        MaintenanceIssue,
        MaintenanceReport,
        MaintenanceSchedule,
        IssueType,
        IssueSeverity,
        IssueStatus,
    )
except ImportError:
    run_maintenance_check = None
    get_maintenance_issues = None
    resolve_issue = None
    defer_issue = None
    generate_maintenance_report = None
    format_report_for_display = None
    get_maintenance_schedule = None
    update_maintenance_schedule = None
    should_run_maintenance = None
    get_issue_count_by_doc = None
    get_doc_health_status = None
    clear_resolved_issues = None
    detect_stale_content = None
    detect_low_quality_content = None
    detect_orphaned_content = None
    detect_content_gaps = None
    detect_duplicate_content = None
    MaintenanceIssue = None
    MaintenanceReport = None
    MaintenanceSchedule = None
    IssueType = None
    IssueSeverity = None
    IssueStatus = None

__all__ = [
    # LLM
    "call_haiku",
    "call_sonnet",
    "LLMMessage",
    # Access Control
    "resolve_qdrant_filter",
    "resolve_sql_filter",
    "UserContext",
    # Caching
    "cache_response",
    "lookup_cache",
    "CacheResult",
    # Resilience
    "CircuitBreaker",
    "get_breaker",
    # Retrieval
    "get_top_k",
    "needs_retrieval",
    # Chunking
    "Chunk",
    "clean_chunk",
    "CleanResult",
    # Citations
    "parse_citations",
    "CitationRef",
    # Query Processing
    "rewrite_query",
    "understand_query",
    "QueryUnderstanding",
    "decompose_query",
    "resolve_coreferences",
    "detect_topic_switch",
    # Enhanced Query Understanding (Phase 1-5)
    "understand_query_enhanced",
    "stream_understand_query",
    "ClarificationRequest",
    "SlotFillRequest",
    "TemporalContext",
    "ConversationMemory",
    "SafetyResult",
    "DecomposedQuery",
    "UnderstandingQuality",
    "SafetyClassification",
    "resolve_temporal",
    "score_complexity",
    "classify_safety",
    "detect_missing_slots",
    "generate_followup_suggestions",
    "get_conversation_memory",
    "update_conversation_memory",
    "clear_conversation_memory",
    "decompose_query_enhanced",
    "QueryResult",
    # HyDE
    "embed_with_hyde",
    "should_use_hyde",
    # Phase 11: Hallucination Detection
    "check_kb_coverage",
    "build_i_dont_know_response",
    "verify_response_grounding",
    "calibrate_confidence",
    "add_confidence_indicator",
    "add_hallucination_warning",
    "KBCoverageResult",
    "GroundingResult",
    "ConfidenceReport",
    # Phase 12: Agentic Reasoning
    "run_agentic_reasoning",
    "should_use_agentic_reasoning",
    "analyze_query_complexity",
    "create_reasoning_plan",
    "execute_tool",
    "TOOLS",
    "QueryComplexity",
    "AgentResult",
    # Phase 17: Citation Verification
    "verify_response",
    "quick_grounding_check",
    "add_inline_citations",
    "Citation",
    "VerificationResult",
    # Phase 18: Adaptive Retrieval
    "analyze_and_plan_retrieval",
    "detect_query_type",
    "estimate_query_complexity",
    "generate_retrieval_strategy",
    "get_preset_strategy",
    "AdaptiveRetrievalStrategy",
    "AdaptiveQueryComplexity",
    "AdaptiveQueryType",
    # Phase 19: Query Suggestions
    "get_autocomplete",
    "get_popular_queries",
    "get_related_queries",
    "get_starter_suggestions",
    "build_suggestion_index",
    "QuerySuggestion",
    # Phase 20: Document Freshness & Staleness Detection
    "get_document_freshness",
    "get_freshness_for_documents",
    "get_stale_documents",
    "build_freshness_dashboard",
    "generate_freshness_alerts",
    "get_staleness_warning_for_response",
    "classify_freshness",
    "format_freshness_for_display",
    "format_dashboard_for_display",
    "DocumentFreshness",
    "FreshnessDashboard",
    "FreshnessAlert",
    "FreshnessStatus",
    # Phase 21: Engine Router & Dynamic Engine Selection
    "route_to_engine",
    "assess_query_complexity",
    "aggregate_engine_results",
    "get_fallback_chain",
    "should_use_web_search",
    "should_use_agentic",
    "get_engine_display_name",
    "map_intent_to_engine",
    "format_routing_decision",
    "EngineType",
    "RoutingStrategy",
    "RoutingDecision",
    "EngineMatch",
    "EngineResult",
    "AggregatedResult",
    # Phase 22: Response Quality Scoring & Monitoring
    "score_response_quality",
    "format_quality_for_display",
    "should_alert_low_quality",
    "get_quality_alert_message",
    "compare_quality_scores",
    "get_quality_level_color",
    "ResponseQualityScore",
    "QualityDimension",
    "QualityLevel",
    "QualityMetrics",
    # Phase 23: Query Expansion & Synonym Handling
    "expand_query_fast",
    "expand_abbreviations_fast",
    "add_synonyms_to_query",
    "find_synonyms",
    "get_search_queries_fast",
    "get_synonym_info",
    "expand_query_for_retrieval",
    "generate_query_variants",
    "is_complex_query",
    "ABBREVIATIONS",
    "ALL_SYNONYMS",
    # Phase 24: Chunk-Level Feedback
    "record_chunk_feedback",
    "update_chunk_quality_score",
    "record_chunk_impression",
    "get_chunk_boost_scores",
    "apply_feedback_boost",
    "get_chunk_analytics",
    "get_feedback_summary",
    "get_flagged_chunks",
    "resolve_flagged_chunk",
    "format_analytics_for_display",
    "format_summary_for_display",
    "ChunkBoost",
    "ChunkAnalytics",
    "FeedbackSummary",
    "FeedbackResult",
    "FeedbackReason",
    # Phase 25: User Personalization
    "build_user_profile",
    "get_anonymous_profile",
    "get_personalized_context",
    "personalize_response",
    "build_personalized_system_prompt",
    "get_personalization_summary",
    "get_personalized_doc_boost",
    "prioritize_results_for_user",
    "update_user_preferences",
    "get_preference_options",
    "UserProfile",
    "PersonalizationContext",
    "PersonalizationResult",
    "ExpertiseLevel",
    "VerbosityLevel",
    "FormalityLevel",
    # Phase 26: Multi-Language Support
    "detect_language",
    "process_multilingual_query",
    "translate_response",
    "translate_simple",
    "translate_with_llm",
    "get_supported_languages",
    "is_rtl_language",
    "get_language_name",
    "format_for_rtl",
    "detect_and_format_response",
    "Language",
    "LanguageDetection",
    "TranslationResult",
    "MultilingualQueryResult",
    # Phase 27: A/B Testing Framework
    "create_experiment",
    "start_experiment",
    "pause_experiment",
    "stop_experiment",
    "get_experiment",
    "list_experiments",
    "get_active_experiments",
    "get_user_variant",
    "get_variant_config",
    "is_in_treatment",
    "record_experiment_event",
    "record_query_event",
    "analyze_experiment",
    "format_analysis_for_display",
    "get_experiment_summary",
    "Experiment",
    "Variant",
    "ExperimentStatus",
    "ExperimentEvent",
    "VariantStats",
    "ExperimentAnalysis",
    # Phase 28: Automated KB Maintenance
    "run_maintenance_check",
    "get_maintenance_issues",
    "resolve_issue",
    "defer_issue",
    "generate_maintenance_report",
    "format_report_for_display",
    "get_maintenance_schedule",
    "update_maintenance_schedule",
    "should_run_maintenance",
    "get_issue_count_by_doc",
    "get_doc_health_status",
    "clear_resolved_issues",
    "detect_stale_content",
    "detect_low_quality_content",
    "detect_orphaned_content",
    "detect_content_gaps",
    "detect_duplicate_content",
    "MaintenanceIssue",
    "MaintenanceReport",
    "MaintenanceSchedule",
    "IssueType",
    "IssueSeverity",
    "IssueStatus",
    # Context Management
    "ConversationContext",
    "estimate_tokens",
    "microcompact",
    "context_collapse",
    "compress_context",
    "build_eaip_context",
    "extract_reasoning",
]
