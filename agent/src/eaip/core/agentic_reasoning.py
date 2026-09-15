"""
Agentic Multi-Step Reasoning Module

Phase 12: Enables EAIP to handle complex queries requiring:
- Multi-step planning
- Iterative retrieval and reasoning
- Tool invocation (calculators, date parsing, lookups)
- Self-verification and refinement

This transforms EAIP from a simple RAG system into an intelligent agent
capable of reasoning through complex, multi-part questions.

Architecture:
┌─────────────────────────────────────────────────────────────────┐
│                      Complex Query                               │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Query Analyzer                                │
│  - Detects if multi-step reasoning is needed                    │
│  - Classifies query complexity                                   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Step Planner                                  │
│  - Breaks query into sub-tasks                                  │
│  - Determines dependencies between steps                         │
│  - Identifies required tools                                     │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Reasoning Loop                                │
│  For each step:                                                 │
│    1. Retrieve relevant context                                 │
│    2. Execute tool if needed                                    │
│    3. Generate intermediate answer                              │
│    4. Verify and refine                                         │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Answer Synthesizer                            │
│  - Combines intermediate results                                │
│  - Generates final coherent answer                              │
│  - Adds citations and confidence                                │
└─────────────────────────────────────────────────────────────────┘

References:
- Yao et al., "ReAct: Synergizing Reasoning and Acting in Language Models" (2023)
- Wei et al., "Chain-of-Thought Prompting" (2022)
"""

import re
import json
import math
from typing import Optional, Callable, Any
from dataclasses import dataclass, field
from enum import Enum
import structlog

from .llm_client import call_haiku, call_sonnet, LLMMessage
from ..config import get_settings

logger = structlog.get_logger()


# ─────────────────────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────────────────────

MAX_REASONING_STEPS = 5  # Maximum iterations in reasoning loop
ENABLE_TOOL_USE = True
ENABLE_SELF_VERIFICATION = True
MIN_QUERY_LENGTH_FOR_AGENT = 15  # Minimum query length to consider agentic


class QueryComplexity(Enum):
    SIMPLE = "simple"           # Single fact retrieval
    MODERATE = "moderate"       # Multiple related facts
    COMPLEX = "complex"         # Multi-hop reasoning required
    COMPUTATIONAL = "computational"  # Requires calculations


class StepType(Enum):
    RETRIEVE = "retrieve"       # Retrieve information from KB
    REASON = "reason"           # Logical reasoning over retrieved info
    COMPUTE = "compute"         # Mathematical computation
    COMPARE = "compare"         # Compare multiple items
    SYNTHESIZE = "synthesize"   # Combine information


# ─────────────────────────────────────────────────────────────────────────────
# Data Structures
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ReasoningStep:
    """A single step in the reasoning plan."""
    step_number: int
    step_type: StepType
    description: str
    query: str  # Query/action for this step
    depends_on: list[int] = field(default_factory=list)  # Prior step dependencies
    tool_name: Optional[str] = None
    result: Optional[str] = None
    confidence: float = 0.0
    completed: bool = False


@dataclass
class ReasoningPlan:
    """Full plan for multi-step reasoning."""
    original_query: str
    complexity: QueryComplexity
    steps: list[ReasoningStep]
    final_synthesis_prompt: str
    estimated_cost: float = 0.0


@dataclass
class AgentResult:
    """Result from agentic reasoning."""
    answer: str
    reasoning_trace: list[dict]  # Step-by-step reasoning
    tools_used: list[str]
    confidence: float
    steps_taken: int
    cost_usd: float
    plan: Optional[ReasoningPlan] = None


# ─────────────────────────────────────────────────────────────────────────────
# Built-in Tools
# ─────────────────────────────────────────────────────────────────────────────

class BuiltInTools:
    """Collection of tools the agent can use."""
    
    @staticmethod
    def calculate(expression: str) -> dict:
        """
        Evaluate a mathematical expression safely.
        
        Supports: +, -, *, /, %, **, sqrt, sin, cos, log
        
        Args:
            expression: Math expression like "50000 * 0.085" or "sqrt(144)"
        
        Returns:
            {"result": value, "formatted": "formatted string"}
        """
        try:
            # Clean expression
            expr = expression.strip()
            
            # Replace common terms
            expr = expr.replace("^", "**")
            expr = expr.replace("sqrt", "math.sqrt")
            expr = expr.replace("sin", "math.sin")
            expr = expr.replace("cos", "math.cos")
            expr = expr.replace("log", "math.log10")
            expr = expr.replace("ln", "math.log")
            expr = expr.replace("lakhs", "* 100000")
            expr = expr.replace("lakh", "* 100000")
            expr = expr.replace("crores", "* 10000000")
            expr = expr.replace("crore", "* 10000000")
            
            # Safe evaluation (only math operations)
            allowed_names = {
                "math": math,
                "abs": abs,
                "round": round,
                "min": min,
                "max": max,
                "sum": sum,
            }
            
            result = eval(expr, {"__builtins__": {}}, allowed_names)
            
            # Format result
            if isinstance(result, float):
                if result >= 10000000:
                    formatted = f"{result/10000000:.2f} crores"
                elif result >= 100000:
                    formatted = f"{result/100000:.2f} lakhs"
                elif result == int(result):
                    formatted = str(int(result))
                else:
                    formatted = f"{result:.2f}"
            else:
                formatted = str(result)
            
            return {"result": result, "formatted": formatted, "error": None}
        
        except Exception as e:
            return {"result": None, "formatted": None, "error": str(e)}
    
    @staticmethod
    def emi_calculator(
        principal: float,
        annual_rate: float,
        tenure_months: int,
    ) -> dict:
        """
        Calculate EMI (Equated Monthly Installment).
        
        EMI = P * r * (1+r)^n / ((1+r)^n - 1)
        
        Args:
            principal: Loan principal amount
            annual_rate: Annual interest rate (percentage, e.g., 8.5 for 8.5%)
            tenure_months: Loan tenure in months
        
        Returns:
            {"emi": monthly EMI, "total_payment": total, "total_interest": interest}
        """
        try:
            r = annual_rate / (12 * 100)  # Monthly rate
            n = tenure_months
            
            if r == 0:
                emi = principal / n
            else:
                emi = principal * r * math.pow(1 + r, n) / (math.pow(1 + r, n) - 1)
            
            total_payment = emi * n
            total_interest = total_payment - principal
            
            return {
                "emi": round(emi, 2),
                "total_payment": round(total_payment, 2),
                "total_interest": round(total_interest, 2),
                "monthly_rate": round(r * 100, 4),
                "error": None,
            }
        except Exception as e:
            return {"emi": None, "error": str(e)}
    
    @staticmethod
    def date_calculator(operation: str, date_str: str, days: int = 0) -> dict:
        """
        Perform date calculations.
        
        Args:
            operation: "add_days", "subtract_days", "days_between", "format"
            date_str: Date in various formats
            days: Number of days for add/subtract operations
        
        Returns:
            {"result": calculated date or days count}
        """
        from datetime import datetime, timedelta
        
        try:
            # Parse date
            formats = [
                "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d",
                "%d %b %Y", "%d %B %Y", "%B %d, %Y",
            ]
            
            dt = None
            for fmt in formats:
                try:
                    dt = datetime.strptime(date_str.strip(), fmt)
                    break
                except ValueError:
                    continue
            
            if dt is None:
                return {"result": None, "error": f"Could not parse date: {date_str}"}
            
            if operation == "add_days":
                result_dt = dt + timedelta(days=days)
                return {"result": result_dt.strftime("%d %B %Y"), "error": None}
            
            elif operation == "subtract_days":
                result_dt = dt - timedelta(days=days)
                return {"result": result_dt.strftime("%d %B %Y"), "error": None}
            
            elif operation == "format":
                return {"result": dt.strftime("%d %B %Y"), "error": None}
            
            else:
                return {"result": None, "error": f"Unknown operation: {operation}"}
        
        except Exception as e:
            return {"result": None, "error": str(e)}
    
    @staticmethod
    def compare_values(values: list[dict], compare_field: str) -> dict:
        """
        Compare multiple values and determine max/min/average.
        
        Args:
            values: List of {"name": str, "value": number} dicts
            compare_field: "value" field to compare
        
        Returns:
            {"max": highest, "min": lowest, "average": avg, "comparison_table": str}
        """
        try:
            if not values:
                return {"error": "No values provided"}
            
            nums = [v.get(compare_field, 0) for v in values if isinstance(v.get(compare_field), (int, float))]
            
            if not nums:
                return {"error": "No numeric values found"}
            
            max_val = max(nums)
            min_val = min(nums)
            avg_val = sum(nums) / len(nums)
            
            # Find names for max/min
            max_item = next((v for v in values if v.get(compare_field) == max_val), {})
            min_item = next((v for v in values if v.get(compare_field) == min_val), {})
            
            # Build comparison table
            table_rows = []
            for v in sorted(values, key=lambda x: x.get(compare_field, 0), reverse=True):
                name = v.get("name", "Unknown")
                val = v.get(compare_field, "N/A")
                table_rows.append(f"| {name} | {val} |")
            
            table = "| Item | Value |\n|------|-------|\n" + "\n".join(table_rows)
            
            return {
                "max": {"name": max_item.get("name"), "value": max_val},
                "min": {"name": min_item.get("name"), "value": min_val},
                "average": round(avg_val, 2),
                "comparison_table": table,
                "error": None,
            }
        
        except Exception as e:
            return {"error": str(e)}


# Tool registry
TOOLS = {
    "calculate": {
        "function": BuiltInTools.calculate,
        "description": "Evaluate mathematical expressions. Usage: calculate('50000 * 0.085')",
        "parameters": ["expression"],
    },
    "emi_calculator": {
        "function": BuiltInTools.emi_calculator,
        "description": "Calculate EMI for loans. Usage: emi_calculator(principal, annual_rate_percent, tenure_months)",
        "parameters": ["principal", "annual_rate", "tenure_months"],
    },
    "date_calculator": {
        "function": BuiltInTools.date_calculator,
        "description": "Perform date calculations. Operations: add_days, subtract_days, format",
        "parameters": ["operation", "date_str", "days"],
    },
    "compare_values": {
        "function": BuiltInTools.compare_values,
        "description": "Compare multiple numeric values to find max, min, average",
        "parameters": ["values", "compare_field"],
    },
}


def execute_tool(tool_name: str, **kwargs) -> dict:
    """Execute a registered tool."""
    if tool_name not in TOOLS:
        return {"error": f"Unknown tool: {tool_name}"}
    
    try:
        tool = TOOLS[tool_name]
        return tool["function"](**kwargs)
    except Exception as e:
        return {"error": f"Tool execution failed: {str(e)}"}


# ─────────────────────────────────────────────────────────────────────────────
# Query Complexity Analysis
# ─────────────────────────────────────────────────────────────────────────────

COMPLEXITY_ANALYSIS_PROMPT = """Analyze this query and determine its complexity level.

Query: {query}

Complexity Levels:
- SIMPLE: Single fact lookup (e.g., "What is the loan limit?")
- MODERATE: Multiple related facts needed (e.g., "What documents are needed for a loan?")
- COMPLEX: Multi-hop reasoning required (e.g., "Compare loan products and recommend the best one for my situation")
- COMPUTATIONAL: Requires calculations (e.g., "Calculate EMI for 50 lakhs at 8.5% for 20 years")

Also identify:
1. Does this query require comparing multiple items?
2. Does this query need mathematical calculations?
3. Does this query involve multiple sub-questions?
4. Does this query require information from multiple documents?

Output JSON:
{{
  "complexity": "SIMPLE/MODERATE/COMPLEX/COMPUTATIONAL",
  "requires_comparison": true/false,
  "requires_calculation": true/false,
  "sub_questions": ["list of implicit sub-questions"],
  "reasoning": "brief explanation"
}}"""


async def analyze_query_complexity(query: str) -> tuple[QueryComplexity, dict]:
    """
    Analyze query to determine if agentic reasoning is needed.
    
    Returns:
        Tuple of (QueryComplexity, analysis_details)
    """
    # Fast heuristic checks first
    query_lower = query.lower()
    
    # Check for calculation keywords
    calc_keywords = [
        "calculate", "emi", "interest", "compute", "how much",
        "total", "sum", "average", "percentage", "% ", "what is the cost",
    ]
    has_calc = any(kw in query_lower for kw in calc_keywords)
    
    # Check for comparison keywords
    compare_keywords = [
        "compare", "difference", "vs", "versus", "better", "best",
        "which one", "recommend", "between",
    ]
    has_compare = any(kw in query_lower for kw in compare_keywords)
    
    # Check for multi-hop indicators
    multihop_keywords = [
        "and also", "as well as", "in addition", "furthermore",
        "then", "after that", "based on", "considering",
    ]
    has_multihop = any(kw in query_lower for kw in multihop_keywords)
    
    # Quick classification for obvious cases
    if has_calc and ("emi" in query_lower or "interest" in query_lower):
        return QueryComplexity.COMPUTATIONAL, {
            "requires_comparison": False,
            "requires_calculation": True,
            "sub_questions": [],
            "reasoning": "Contains EMI/interest calculation request",
        }
    
    if len(query.split()) < 5 and not has_compare and not has_multihop:
        return QueryComplexity.SIMPLE, {
            "requires_comparison": False,
            "requires_calculation": False,
            "sub_questions": [],
            "reasoning": "Short, simple query",
        }
    
    # For ambiguous cases, use LLM
    try:
        messages = [
            LLMMessage(role="user", content=COMPLEXITY_ANALYSIS_PROMPT.format(query=query))
        ]
        
        response, _ = await call_haiku(
            messages=messages,
            max_tokens=300,
            temperature=0.1,
        )
        
        # Parse response
        match = re.search(r'\{[\s\S]*\}', response)
        if match:
            analysis = json.loads(match.group())
            
            complexity_str = analysis.get("complexity", "MODERATE").upper()
            complexity = QueryComplexity[complexity_str] if complexity_str in QueryComplexity.__members__ else QueryComplexity.MODERATE
            
            return complexity, analysis
    
    except Exception as e:
        logger.warning("complexity_analysis_failed", error=str(e))
    
    # Fallback based on heuristics
    if has_compare:
        return QueryComplexity.COMPLEX, {
            "requires_comparison": True,
            "requires_calculation": has_calc,
            "sub_questions": [],
            "reasoning": "Contains comparison keywords",
        }
    elif has_multihop:
        return QueryComplexity.MODERATE, {
            "requires_comparison": False,
            "requires_calculation": has_calc,
            "sub_questions": [],
            "reasoning": "Contains multi-hop indicators",
        }
    else:
        return QueryComplexity.SIMPLE, {
            "requires_comparison": False,
            "requires_calculation": False,
            "sub_questions": [],
            "reasoning": "Default classification",
        }


# ─────────────────────────────────────────────────────────────────────────────
# Step Planning
# ─────────────────────────────────────────────────────────────────────────────

PLAN_GENERATION_PROMPT = """You are a planning assistant. Create a step-by-step plan to answer this complex query.

Query: {query}

Analysis:
- Complexity: {complexity}
- Requires comparison: {requires_comparison}
- Requires calculation: {requires_calculation}

Available tools:
- RETRIEVE: Search the knowledge base for information
- REASON: Analyze and reason about retrieved information
- COMPUTE: Use calculator for math operations
- COMPARE: Compare multiple items systematically
- SYNTHESIZE: Combine findings into final answer

Create a plan with 2-5 steps. Each step should be:
1. Independent enough to be executable
2. Have clear output that feeds into next step

Output JSON:
{{
  "steps": [
    {{
      "step_number": 1,
      "step_type": "RETRIEVE/REASON/COMPUTE/COMPARE/SYNTHESIZE",
      "description": "What this step accomplishes",
      "query": "Specific query or action for this step",
      "depends_on": [],
      "tool_name": null or "tool_name"
    }}
  ],
  "final_synthesis_prompt": "How to combine all step results into final answer"
}}"""


async def create_reasoning_plan(
    query: str,
    complexity: QueryComplexity,
    analysis: dict,
) -> ReasoningPlan:
    """
    Create a multi-step reasoning plan for a complex query.
    
    Args:
        query: Original user query
        complexity: Detected complexity level
        analysis: Analysis details from complexity check
    
    Returns:
        ReasoningPlan with steps to execute
    """
    # For simple queries, create single-step plan
    if complexity == QueryComplexity.SIMPLE:
        return ReasoningPlan(
            original_query=query,
            complexity=complexity,
            steps=[
                ReasoningStep(
                    step_number=1,
                    step_type=StepType.RETRIEVE,
                    description="Retrieve relevant information from knowledge base",
                    query=query,
                )
            ],
            final_synthesis_prompt="Use the retrieved information to answer the query directly.",
        )
    
    # For computational queries, add calculation step
    if complexity == QueryComplexity.COMPUTATIONAL:
        return ReasoningPlan(
            original_query=query,
            complexity=complexity,
            steps=[
                ReasoningStep(
                    step_number=1,
                    step_type=StepType.RETRIEVE,
                    description="Retrieve any relevant policy or parameter information",
                    query=query,
                ),
                ReasoningStep(
                    step_number=2,
                    step_type=StepType.COMPUTE,
                    description="Perform required calculations",
                    query="Extract numbers and perform calculation",
                    depends_on=[1],
                    tool_name="calculate",
                ),
                ReasoningStep(
                    step_number=3,
                    step_type=StepType.SYNTHESIZE,
                    description="Combine retrieved info with calculation results",
                    query="Format final answer with calculation results",
                    depends_on=[1, 2],
                ),
            ],
            final_synthesis_prompt="Present the calculation results with context from the knowledge base.",
        )
    
    # For complex queries, use LLM to generate plan
    try:
        messages = [
            LLMMessage(role="user", content=PLAN_GENERATION_PROMPT.format(
                query=query,
                complexity=complexity.value,
                requires_comparison=analysis.get("requires_comparison", False),
                requires_calculation=analysis.get("requires_calculation", False),
            ))
        ]
        
        response, _ = await call_haiku(
            messages=messages,
            max_tokens=600,
            temperature=0.2,
        )
        
        # Parse plan
        match = re.search(r'\{[\s\S]*\}', response)
        if match:
            plan_data = json.loads(match.group())
            
            steps = []
            for step_data in plan_data.get("steps", []):
                step_type_str = step_data.get("step_type", "RETRIEVE").upper()
                step_type = StepType[step_type_str] if step_type_str in StepType.__members__ else StepType.RETRIEVE
                
                steps.append(ReasoningStep(
                    step_number=step_data.get("step_number", len(steps) + 1),
                    step_type=step_type,
                    description=step_data.get("description", ""),
                    query=step_data.get("query", query),
                    depends_on=step_data.get("depends_on", []),
                    tool_name=step_data.get("tool_name"),
                ))
            
            if steps:
                return ReasoningPlan(
                    original_query=query,
                    complexity=complexity,
                    steps=steps,
                    final_synthesis_prompt=plan_data.get("final_synthesis_prompt", "Synthesize all findings."),
                )
    
    except Exception as e:
        logger.warning("plan_generation_failed", error=str(e))
    
    # Fallback: Generic multi-step plan
    return ReasoningPlan(
        original_query=query,
        complexity=complexity,
        steps=[
            ReasoningStep(
                step_number=1,
                step_type=StepType.RETRIEVE,
                description="Gather relevant information",
                query=query,
            ),
            ReasoningStep(
                step_number=2,
                step_type=StepType.REASON,
                description="Analyze and reason about findings",
                query="Analyze the retrieved information",
                depends_on=[1],
            ),
            ReasoningStep(
                step_number=3,
                step_type=StepType.SYNTHESIZE,
                description="Create comprehensive answer",
                query="Synthesize final answer",
                depends_on=[1, 2],
            ),
        ],
        final_synthesis_prompt="Combine all analysis into a comprehensive, well-structured answer.",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Reasoning Execution
# ─────────────────────────────────────────────────────────────────────────────

STEP_EXECUTION_PROMPT = """You are executing step {step_number} of a multi-step reasoning process.

Original Query: {original_query}

Current Step:
- Type: {step_type}
- Description: {description}
- Query: {step_query}

Previous step results:
{previous_results}

Retrieved Context (if any):
{context}

Execute this step and provide your output. Be concise but thorough."""


async def execute_reasoning_step(
    step: ReasoningStep,
    plan: ReasoningPlan,
    previous_results: dict[int, str],
    context: str,
    search_fn: Optional[Callable] = None,
) -> tuple[str, float]:
    """
    Execute a single reasoning step.
    
    Args:
        step: The step to execute
        plan: The full reasoning plan
        previous_results: Results from previous steps
        context: Retrieved context for this step
        search_fn: Optional function to search KB
    
    Returns:
        Tuple of (step result, confidence)
    """
    # Build previous results summary
    prev_summary = ""
    for dep_num in step.depends_on:
        if dep_num in previous_results:
            prev_summary += f"\nStep {dep_num} result: {previous_results[dep_num][:500]}"
    
    if not prev_summary:
        prev_summary = "No previous steps."
    
    # Handle tool execution
    if step.tool_name and step.tool_name in TOOLS:
        try:
            # Extract parameters from context or previous results
            # This is simplified - in production, you'd use more sophisticated extraction
            if step.tool_name == "calculate":
                # Try to find expression in query or context
                expr_match = re.search(r'[\d\.\+\-\*\/\(\)\s\^\%]+', step.query + " " + context)
                if expr_match:
                    result = execute_tool("calculate", expression=expr_match.group())
                    if result.get("formatted"):
                        return f"Calculation result: {result['formatted']}", 0.95
            
            elif step.tool_name == "emi_calculator":
                # Try to extract EMI parameters
                # Look for principal, rate, tenure in context
                principal_match = re.search(r'(\d+(?:\.\d+)?)\s*(?:lakhs?|crores?|\s)', context.lower())
                rate_match = re.search(r'(\d+(?:\.\d+)?)\s*%', context)
                tenure_match = re.search(r'(\d+)\s*(?:years?|months?)', context.lower())
                
                if principal_match and rate_match and tenure_match:
                    principal = float(principal_match.group(1))
                    if "lakh" in context.lower():
                        principal *= 100000
                    elif "crore" in context.lower():
                        principal *= 10000000
                    
                    rate = float(rate_match.group(1))
                    
                    tenure = int(tenure_match.group(1))
                    if "year" in context.lower():
                        tenure *= 12
                    
                    result = execute_tool("emi_calculator", 
                                         principal=principal, 
                                         annual_rate=rate, 
                                         tenure_months=tenure)
                    
                    if result.get("emi"):
                        return (
                            f"EMI Calculation:\n"
                            f"- Principal: ₹{principal:,.0f}\n"
                            f"- Interest Rate: {rate}% p.a.\n"
                            f"- Tenure: {tenure} months\n"
                            f"- Monthly EMI: ₹{result['emi']:,.2f}\n"
                            f"- Total Payment: ₹{result['total_payment']:,.2f}\n"
                            f"- Total Interest: ₹{result['total_interest']:,.2f}"
                        ), 0.95
        
        except Exception as e:
            logger.warning("tool_execution_failed", tool=step.tool_name, error=str(e))
    
    # LLM-based step execution
    messages = [
        LLMMessage(role="user", content=STEP_EXECUTION_PROMPT.format(
            step_number=step.step_number,
            original_query=plan.original_query,
            step_type=step.step_type.value,
            description=step.description,
            step_query=step.query,
            previous_results=prev_summary,
            context=context[:2000] if context else "No additional context.",
        ))
    ]
    
    response, _ = await call_haiku(
        messages=messages,
        max_tokens=500,
        temperature=0.3,
    )
    
    return response.strip(), 0.8


# ─────────────────────────────────────────────────────────────────────────────
# Main Agent Interface
# ─────────────────────────────────────────────────────────────────────────────

async def run_agentic_reasoning(
    query: str,
    search_fn: Callable,
    context_chunks: list[dict] = None,
) -> AgentResult:
    """
    Run agentic multi-step reasoning for a complex query.
    
    Args:
        query: User's complex query
        search_fn: Async function to search KB (query) -> list[chunks]
        context_chunks: Optional pre-retrieved context chunks
    
    Returns:
        AgentResult with answer, reasoning trace, and metadata
    """
    logger.info("agentic_reasoning_start", query=query[:100])
    
    cost = 0.0
    reasoning_trace = []
    tools_used = []
    
    # Step 1: Analyze query complexity
    complexity, analysis = await analyze_query_complexity(query)
    
    reasoning_trace.append({
        "phase": "complexity_analysis",
        "complexity": complexity.value,
        "analysis": analysis,
    })
    
    logger.info("complexity_analyzed", complexity=complexity.value)
    
    # Step 2: Create reasoning plan
    plan = await create_reasoning_plan(query, complexity, analysis)
    
    reasoning_trace.append({
        "phase": "planning",
        "steps": [
            {
                "number": s.step_number,
                "type": s.step_type.value,
                "description": s.description,
            }
            for s in plan.steps
        ],
    })
    
    logger.info("plan_created", step_count=len(plan.steps))
    
    # Step 3: Execute reasoning steps
    step_results = {}
    
    for step in plan.steps:
        # Get context for this step
        if step.step_type == StepType.RETRIEVE:
            # Search KB
            if search_fn:
                try:
                    chunks = await search_fn(step.query)
                    context = "\n\n".join([c.get("text", "")[:500] for c in chunks[:5]])
                except Exception as e:
                    context = ""
                    logger.warning("step_search_failed", step=step.step_number, error=str(e))
            elif context_chunks:
                context = "\n\n".join([c.get("text", "")[:500] for c in context_chunks[:5]])
            else:
                context = ""
        else:
            # Use previous results as context
            context = "\n".join([step_results.get(d, "") for d in step.depends_on])
        
        # Execute step
        result, confidence = await execute_reasoning_step(
            step=step,
            plan=plan,
            previous_results=step_results,
            context=context,
            search_fn=search_fn,
        )
        
        step_results[step.step_number] = result
        step.result = result
        step.confidence = confidence
        step.completed = True
        
        if step.tool_name:
            tools_used.append(step.tool_name)
        
        reasoning_trace.append({
            "phase": f"step_{step.step_number}",
            "type": step.step_type.value,
            "description": step.description,
            "result_preview": result[:200] if result else None,
            "confidence": confidence,
        })
        
        logger.debug("step_completed", step=step.step_number, confidence=confidence)
    
    # Step 4: Synthesize final answer
    synthesis_context = "\n\n".join([
        f"**Step {num} ({plan.steps[num-1].step_type.value}):**\n{result}"
        for num, result in step_results.items()
    ])
    
    synthesis_prompt = f"""Based on the multi-step analysis below, provide a comprehensive answer to the original query.

Original Query: {query}

Analysis Results:
{synthesis_context}

Instructions: {plan.final_synthesis_prompt}

Provide a clear, well-structured answer that synthesizes all the findings. Use markdown formatting for clarity."""
    
    messages = [LLMMessage(role="user", content=synthesis_prompt)]
    
    final_answer, _ = await call_sonnet(
        messages=messages,
        max_tokens=1000,
        temperature=0.4,
    )
    
    # Calculate overall confidence
    step_confidences = [s.confidence for s in plan.steps if s.confidence > 0]
    overall_confidence = sum(step_confidences) / len(step_confidences) if step_confidences else 0.7
    
    reasoning_trace.append({
        "phase": "synthesis",
        "confidence": overall_confidence,
    })
    
    logger.info(
        "agentic_reasoning_complete",
        steps=len(plan.steps),
        tools_used=tools_used,
        confidence=overall_confidence,
    )
    
    return AgentResult(
        answer=final_answer.strip(),
        reasoning_trace=reasoning_trace,
        tools_used=list(set(tools_used)),
        confidence=overall_confidence,
        steps_taken=len(plan.steps),
        cost_usd=cost,
        plan=plan,
    )


def should_use_agentic_reasoning(
    query: str,
    intent: str = None,
) -> bool:
    """
    Determine if a query should use agentic multi-step reasoning.
    
    Returns True for complex queries that benefit from planning and tool use.
    """
    if len(query) < MIN_QUERY_LENGTH_FOR_AGENT:
        return False
    
    query_lower = query.lower()
    
    # Strong indicators for agentic reasoning
    strong_indicators = [
        "calculate", "compute", "emi", "interest rate",
        "compare and", "recommend", "which is better",
        "step by step", "how do i",
        "based on", "considering", "taking into account",
    ]
    
    if any(ind in query_lower for ind in strong_indicators):
        return True
    
    # Check for complexity signals
    words = query.split()
    if len(words) > 20:  # Long, likely complex query
        return True
    
    # Check for multiple question marks or "and"
    if query.count("?") > 1 or query_lower.count(" and ") >= 2:
        return True
    
    return False
