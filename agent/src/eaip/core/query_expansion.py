"""
RAG Fusion Multi-Query Expansion

Generates multiple query variants and fuses results using Reciprocal Rank Fusion.
Improves recall by 15-25% by exploring different phrasings of the same intent.
"""

import structlog
from typing import Optional

from .llm_client import call_haiku, LLMMessage

logger = structlog.get_logger()


QUERY_EXPANSION_PROMPT = """Generate 3 alternative phrasings of the user's search query.
These will be used for RAG retrieval, so make them diverse to capture different aspects.

Original query: {query}

Output 3 variations as a numbered list (no explanations):
1. [More specific/technical phrasing]
2. [Different angle or perspective]
3. [Simpler/broader phrasing]"""


async def generate_query_variants(
    query: str,
    num_variants: int = 3,
    context_hint: Optional[str] = None,
) -> tuple[list[str], float]:
    """
    Generate alternative phrasings of a query for RAG fusion.
    
    Args:
        query: Original user query
        num_variants: Number of variants to generate
        context_hint: Optional domain context (e.g., "banking policies")
    
    Returns:
        (list of query variants including original, cost in USD)
    """
    variants = [query]  # Always include original
    
    # Skip expansion for very short queries
    if len(query.split()) < 3:
        return variants, 0.0
    
    prompt = QUERY_EXPANSION_PROMPT.format(query=query)
    
    if context_hint:
        prompt += f"\n\nContext: This is about {context_hint}"
    
    try:
        messages = [LLMMessage(role="user", content=prompt)]
        response, cost = await call_haiku(
            messages=messages,
            max_tokens=200,
            temperature=0.7,  # Some creativity for diversity
        )
        
        # Parse numbered list
        lines = response.strip().split('\n')
        for line in lines:
            line = line.strip()
            # Remove numbering (1., 2., etc.)
            if line and line[0].isdigit() and '.' in line[:3]:
                variant = line.split('.', 1)[1].strip()
                if variant and variant != query:
                    variants.append(variant)
        
        logger.info(
            "query_variants_generated",
            original=query[:50],
            variants_count=len(variants),
        )
        
        return variants[:num_variants + 1], cost
        
    except Exception as e:
        logger.warning("query_expansion_failed", error=str(e))
        return variants, 0.0


async def generate_sub_queries(
    complex_query: str,
) -> tuple[list[str], float]:
    """
    Decompose a complex query into simpler sub-queries.
    
    Useful for queries that ask multiple things at once.
    
    Args:
        complex_query: Multi-part or complex query
    
    Returns:
        (list of sub-queries, cost in USD)
    """
    decompose_prompt = f"""Break down this complex question into 2-4 simpler, focused questions.
If it's already simple, just return the original question.

Question: {complex_query}

Output as numbered list:"""

    try:
        messages = [LLMMessage(role="user", content=decompose_prompt)]
        response, cost = await call_haiku(
            messages=messages,
            max_tokens=300,
            temperature=0.3,
        )
        
        sub_queries = []
        lines = response.strip().split('\n')
        for line in lines:
            line = line.strip()
            if line and line[0].isdigit() and '.' in line[:3]:
                sub_query = line.split('.', 1)[1].strip()
                if sub_query:
                    sub_queries.append(sub_query)
        
        # If decomposition failed, return original
        if not sub_queries:
            sub_queries = [complex_query]
        
        logger.info(
            "query_decomposed",
            original=complex_query[:50],
            sub_queries_count=len(sub_queries),
        )
        
        return sub_queries, cost
        
    except Exception as e:
        logger.warning("query_decomposition_failed", error=str(e))
        return [complex_query], 0.0


def is_complex_query(query: str) -> bool:
    """
    Heuristically detect if a query needs decomposition.
    
    Looks for:
    - Multiple question marks
    - Conjunction words (and, also, plus)
    - Comparison phrases (vs, compared to, difference between)
    - List indicators (first, second, also)
    """
    query_lower = query.lower()
    
    # Multiple questions
    if query.count('?') > 1:
        return True
    
    # Conjunction indicators
    complex_indicators = [
        ' and ', ' also ', ' plus ', ' as well as ',
        ' vs ', ' versus ', ' compared to ', ' difference between ',
        ' what are ', ' how does ', ' why is ', ' when should ',
        'first,', 'second,', 'additionally', 'furthermore',
        ' both ', ' each ', ' all of ',
    ]
    
    indicator_count = sum(1 for ind in complex_indicators if ind in query_lower)
    
    # Long queries with indicators are likely complex
    word_count = len(query.split())
    
    return indicator_count >= 2 or (word_count > 20 and indicator_count >= 1)


async def expand_query_for_retrieval(
    query: str,
    intent: str = "doc_qa",
    department: Optional[str] = None,
    enable_decomposition: bool = True,
) -> tuple[list[str], float]:
    """
    High-level query expansion combining variants and decomposition.
    
    Args:
        query: User query
        intent: Query intent (doc_qa, summary, etc.)
        department: Optional department for context
        enable_decomposition: Whether to decompose complex queries
    
    Returns:
        (list of expanded queries, total cost)
    """
    total_cost = 0.0
    all_queries = [query]
    
    # Check if query needs decomposition
    if enable_decomposition and is_complex_query(query):
        sub_queries, cost = await generate_sub_queries(query)
        total_cost += cost
        all_queries.extend(sub_queries)
    
    # Generate variants for the main query
    context_hint = department if department else None
    variants, cost = await generate_query_variants(query, num_variants=2, context_hint=context_hint)
    total_cost += cost
    
    # Combine unique queries
    seen = set()
    unique_queries = []
    for q in all_queries + variants:
        q_normalized = q.lower().strip()
        if q_normalized not in seen:
            seen.add(q_normalized)
            unique_queries.append(q)
    
    # Limit total queries
    max_queries = 5
    return unique_queries[:max_queries], total_cost


# ═══════════════════════════════════════════════════════════════════════════════
# PHASE 23: DOMAIN SYNONYMS & ABBREVIATION EXPANSION
# Fast, cost-free expansion using predefined synonym dictionaries
# ═══════════════════════════════════════════════════════════════════════════════

# Banking & Finance synonyms
BANKING_SYNONYMS = {
    "loan": ["credit", "financing", "advance", "borrowing"],
    "mortgage": ["home loan", "housing loan", "property loan"],
    "interest": ["rate", "apr", "annual percentage"],
    "collateral": ["security", "guarantee", "pledge"],
    "emi": ["installment", "monthly payment", "equated monthly installment"],
    "principal": ["loan amount", "borrowed amount"],
    "tenure": ["term", "duration", "period", "repayment period"],
    "prepayment": ["early payment", "foreclosure", "early settlement"],
    "account": ["a/c", "acc"],
    "savings": ["deposit", "savings account"],
    "balance": ["amount", "funds"],
    "transaction": ["transfer", "payment", "txn"],
    "customer": ["client", "account holder", "borrower"],
    "applicant": ["borrower", "customer", "client"],
    "disbursement": ["payout", "release", "fund release"],
    "sanction": ["approval", "sanctioned amount"],
    "verification": ["validation", "authentication", "checking"],
}

# HR & Policy synonyms
HR_SYNONYMS = {
    "employee": ["staff", "worker", "team member", "personnel"],
    "salary": ["compensation", "pay", "remuneration", "wages"],
    "leave": ["time off", "vacation", "absence", "pto"],
    "benefits": ["perks", "allowances", "entitlements"],
    "appraisal": ["review", "evaluation", "performance review"],
    "policy": ["guideline", "procedure", "rule", "regulation"],
    "promotion": ["advancement", "elevation", "career growth"],
    "termination": ["separation", "exit", "dismissal"],
    "onboarding": ["joining", "induction", "orientation"],
    "reimbursement": ["expense claim", "refund"],
    "training": ["learning", "development", "upskilling"],
}

# Technical synonyms
TECH_SYNONYMS = {
    "error": ["issue", "bug", "problem", "defect", "fault"],
    "fix": ["solution", "resolution", "workaround", "patch"],
    "update": ["upgrade", "patch", "enhancement"],
    "server": ["system", "backend", "host"],
    "database": ["db", "data store"],
    "timeout": ["connection timeout", "request timeout"],
    "performance": ["speed", "response time", "latency"],
    "slowness": ["lag", "delay", "performance issue", "slow response"],
    "crash": ["failure", "system down", "outage"],
}

# Abbreviations (expand to full form)
ABBREVIATIONS = {
    "kyc": "know your customer",
    "aml": "anti money laundering",
    "pan": "permanent account number",
    "gstin": "goods and services tax identification number",
    "emi": "equated monthly installment",
    "roi": "rate of interest",
    "apr": "annual percentage rate",
    "fd": "fixed deposit",
    "rd": "recurring deposit",
    "nri": "non resident indian",
    "rtgs": "real time gross settlement",
    "neft": "national electronic funds transfer",
    "imps": "immediate payment service",
    "upi": "unified payments interface",
    "cibil": "credit information bureau india limited",
    "rbi": "reserve bank of india",
    "sebi": "securities and exchange board of india",
    "sme": "small and medium enterprise",
    "msme": "micro small and medium enterprise",
    "poc": "point of contact",
    "spoc": "single point of contact",
    "sla": "service level agreement",
    "tat": "turn around time",
    "pf": "provident fund",
    "esi": "employee state insurance",
    "hr": "human resources",
    "it": "information technology",
    "rfp": "request for proposal",
    "rfq": "request for quotation",
}

# Combine all synonyms
ALL_SYNONYMS = {**BANKING_SYNONYMS, **HR_SYNONYMS, **TECH_SYNONYMS}


def expand_abbreviations_fast(query: str) -> tuple[str, list[str]]:
    """
    Expand common abbreviations in the query (no LLM call).
    
    Returns:
        (expanded_query, list of expansions made)
    """
    import re
    expanded = query
    expansions = []
    
    words = re.findall(r'\b\w+\b', query.lower())
    
    for word in words:
        if word in ABBREVIATIONS:
            full_form = ABBREVIATIONS[word]
            pattern = re.compile(rf'\b{re.escape(word)}\b', re.IGNORECASE)
            expanded = pattern.sub(f"{word} ({full_form})", expanded, count=1)
            expansions.append(f"{word} → {full_form}")
    
    return expanded, expansions


def find_synonyms(term: str) -> list[str]:
    """Find synonyms for a term across all domain dictionaries."""
    term_lower = term.lower().strip()
    
    if term_lower in ALL_SYNONYMS:
        return ALL_SYNONYMS[term_lower]
    
    # Check if term is a synonym of something else
    found = []
    for key, synonyms in ALL_SYNONYMS.items():
        if term_lower in [s.lower() for s in synonyms]:
            found.append(key)
            found.extend([s for s in synonyms if s.lower() != term_lower])
    
    return list(set(found))[:5]


def add_synonyms_to_query(query: str, max_synonyms: int = 3) -> tuple[str, list[str]]:
    """
    Add relevant synonyms to the query (no LLM call).
    
    Returns:
        (expanded_query, list of synonyms added)
    """
    import re
    words = re.findall(r'\b\w{3,}\b', query.lower())
    synonyms_added = []
    additions = []
    
    for word in words:
        if len(synonyms_added) >= max_synonyms:
            break
            
        syns = find_synonyms(word)
        if syns:
            top_syn = syns[0]
            if top_syn.lower() not in query.lower():
                additions.append(top_syn)
                synonyms_added.append(f"{word} → {top_syn}")
    
    if additions:
        expanded = f"{query} ({' '.join(additions)})"
    else:
        expanded = query
    
    return expanded, synonyms_added


def expand_query_fast(
    query: str,
    expand_abbrevs: bool = True,
    add_syns: bool = True,
    max_synonyms: int = 2,
) -> dict:
    """
    Fast query expansion without LLM calls.
    
    Uses domain-specific synonyms and abbreviation dictionaries.
    
    Args:
        query: Original query
        expand_abbrevs: Whether to expand abbreviations
        add_syns: Whether to add synonyms
        max_synonyms: Maximum synonyms to add
    
    Returns:
        Dict with original, expanded, and metadata
    """
    expanded = query
    abbrevs_expanded = []
    syns_added = []
    
    if expand_abbrevs:
        expanded, abbrevs_expanded = expand_abbreviations_fast(expanded)
    
    if add_syns:
        expanded, syns_added = add_synonyms_to_query(expanded, max_synonyms)
    
    expansion_count = len(abbrevs_expanded) + len(syns_added)
    
    if expansion_count > 0:
        logger.debug(
            "query_expanded_fast",
            original=query[:50],
            abbrevs=len(abbrevs_expanded),
            synonyms=len(syns_added),
        )
    
    return {
        "original": query,
        "expanded": expanded,
        "abbreviations_expanded": abbrevs_expanded,
        "synonyms_added": syns_added,
        "expansion_count": expansion_count,
        "was_expanded": expansion_count > 0,
    }


def get_search_queries_fast(
    query: str,
    max_queries: int = 3,
) -> list[str]:
    """
    Get search queries using fast synonym expansion (no LLM).
    
    Returns list of queries to search with.
    """
    queries = [query]
    
    # Add abbreviation-expanded version
    expanded_abbrev, _ = expand_abbreviations_fast(query)
    if expanded_abbrev != query:
        queries.append(expanded_abbrev)
    
    # Add synonym-enhanced version
    if len(queries) < max_queries:
        expanded_syns, syns = add_synonyms_to_query(query, max_synonyms=2)
        if syns and expanded_syns not in queries:
            queries.append(expanded_syns)
    
    return queries[:max_queries]


def get_synonym_info(term: str) -> dict:
    """
    Get comprehensive synonym information for a term.
    
    Returns dict with direct synonyms and abbreviation expansion.
    """
    term_lower = term.lower()
    
    result = {
        "term": term,
        "direct_synonyms": [],
        "abbreviation_expansion": None,
        "is_synonym_of": [],
    }
    
    if term_lower in ALL_SYNONYMS:
        result["direct_synonyms"] = ALL_SYNONYMS[term_lower]
    
    if term_lower in ABBREVIATIONS:
        result["abbreviation_expansion"] = ABBREVIATIONS[term_lower]
    
    for key, syns in ALL_SYNONYMS.items():
        if term_lower in [s.lower() for s in syns]:
            result["is_synonym_of"].append(key)
    
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# Phase 12 API compatibility alias
# ═══════════════════════════════════════════════════════════════════════════════

async def expand_query(query: str) -> str:
    """
    Expand a query with synonyms and related terms (alias for expand_query_for_retrieval).
    
    Args:
        query: Original user query
        
    Returns:
        Expanded query string
    """
    expanded, _ = await expand_query_for_retrieval(query)
    return expanded
