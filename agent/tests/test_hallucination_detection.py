"""
Tests for EAIP Anti-Hallucination Features.

These tests verify the enterprise-grade hallucination detection and prevention
mechanisms that ensure ChatGPT/Claude/Copilot level quality.

Test categories:
1. KB Coverage Threshold - ensures low-relevance queries are handled correctly
2. Grounding Verification - ensures responses are grounded in source documents
3. "I Don't Know" Responses - ensures appropriate refusals for out-of-scope queries
4. Confidence Scoring - ensures accurate confidence calibration
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from dataclasses import dataclass

# Import the modules we're testing
import sys
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')


# ---------------------------------------------------------------------------
# Test Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_chunks_high_relevance():
    """High-relevance chunks that should pass grounding checks."""
    return [
        {
            "text": "The leave policy allows employees 25 days of annual leave. Medical leave is separate.",
            "doc_name": "HR_Policy_2024.pdf",
            "rerank_score": 0.85,
            "doc_id": "doc-001",
        },
        {
            "text": "Annual leave can be carried forward up to 5 days to the next year.",
            "doc_name": "HR_Policy_2024.pdf", 
            "rerank_score": 0.78,
            "doc_id": "doc-001",
        },
    ]


@pytest.fixture
def sample_chunks_low_relevance():
    """Low-relevance chunks that should trigger warnings."""
    return [
        {
            "text": "The company was founded in 1990.",
            "doc_name": "About_Us.pdf",
            "rerank_score": 0.15,
            "doc_id": "doc-002",
        },
    ]


@pytest.fixture
def sample_chunks_empty():
    """Empty chunks - KB has no relevant content."""
    return []


# ---------------------------------------------------------------------------
# KB Coverage Tests
# ---------------------------------------------------------------------------

class TestKBCoverage:
    """Tests for KB coverage threshold behavior."""

    def test_high_relevance_passes(self, sample_chunks_high_relevance):
        """High relevance scores should indicate KB has coverage."""
        from eaip.core.hallucination_detection import check_kb_coverage, REFUSE_THRESHOLD
        
        result = check_kb_coverage("What is the leave policy?", sample_chunks_high_relevance)
        
        assert result.has_coverage is True
        assert result.coverage_score >= 0.5
        assert result.best_match_score > REFUSE_THRESHOLD
        assert result.should_refuse is False

    def test_low_relevance_triggers_warning(self, sample_chunks_low_relevance):
        """Low relevance scores should trigger warnings/refusals."""
        from eaip.core.hallucination_detection import check_kb_coverage, REFUSE_THRESHOLD
        
        result = check_kb_coverage("What is the leave policy?", sample_chunks_low_relevance)
        
        # With 0.15 score, should be below REFUSE_THRESHOLD (0.20)
        assert result.best_match_score < REFUSE_THRESHOLD
        assert result.should_refuse is True

    def test_empty_results_refuses(self, sample_chunks_empty):
        """Empty search results should refuse to answer."""
        from eaip.core.hallucination_detection import check_kb_coverage
        
        result = check_kb_coverage("What is the leave policy?", sample_chunks_empty)
        
        assert result.has_coverage is False
        assert result.coverage_score == 0.0
        assert result.should_refuse is True

    def test_threshold_boundary(self):
        """Test behavior right at the threshold boundary."""
        from eaip.core.hallucination_detection import check_kb_coverage, REFUSE_THRESHOLD
        
        # Score exactly at threshold
        chunks_at_threshold = [
            {"text": "Some text", "rerank_score": REFUSE_THRESHOLD, "doc_name": "doc.pdf", "doc_id": "1"}
        ]
        result = check_kb_coverage("test query", chunks_at_threshold)
        
        # At threshold should NOT refuse (threshold is exclusive lower bound)
        assert result.should_refuse is False


# ---------------------------------------------------------------------------
# Grounding Verification Tests
# ---------------------------------------------------------------------------

class TestGroundingVerification:
    """Tests for post-generation grounding verification."""

    @pytest.mark.asyncio
    async def test_grounded_response_passes(self, sample_chunks_high_relevance):
        """Response that uses facts from sources should pass grounding."""
        from eaip.core.hallucination_detection import verify_response_grounding
        
        # Response that directly uses information from the chunks
        response = "Employees are entitled to 25 days of annual leave according to the HR policy."
        
        result = await verify_response_grounding(
            response=response,
            sources=sample_chunks_high_relevance,
            use_llm=False,  # Use heuristic for testing
        )
        
        assert result.confidence >= 0.5
        assert result.recommendation in ("PASS", "ADD_CAVEAT")

    @pytest.mark.asyncio
    async def test_hallucinated_response_fails(self, sample_chunks_high_relevance):
        """Response with made-up facts should fail grounding."""
        from eaip.core.hallucination_detection import verify_response_grounding
        
        # Response with information NOT in the sources
        response = "The company offers unlimited PTO and 6 months of sabbatical leave after 5 years."
        
        result = await verify_response_grounding(
            response=response,
            sources=sample_chunks_high_relevance,
            use_llm=False,
        )
        
        # Should have lower confidence and flag hallucination
        assert result.confidence < 0.7 or len(result.hallucinated_facts) > 0

    @pytest.mark.asyncio
    async def test_empty_sources_fails(self):
        """Response without sources should fail grounding."""
        from eaip.core.hallucination_detection import verify_response_grounding
        
        response = "The policy states that employees get 25 days off."
        
        result = await verify_response_grounding(
            response=response,
            sources=[],
            use_llm=False,
        )
        
        assert result.is_grounded is False
        assert result.recommendation == "REFUSE"

    @pytest.mark.asyncio
    async def test_short_response_passes(self):
        """Very short responses should pass (not enough to verify)."""
        from eaip.core.hallucination_detection import verify_response_grounding
        
        response = "Yes."
        
        result = await verify_response_grounding(
            response=response,
            sources=[{"text": "Something", "doc_name": "doc.pdf"}],
            use_llm=False,
        )
        
        # Short responses auto-pass (too little to verify)
        assert result.is_grounded is True


# ---------------------------------------------------------------------------
# I Don't Know Response Tests
# ---------------------------------------------------------------------------

class TestIDontKnowResponses:
    """Tests for appropriate 'I don't know' response generation."""

    def test_i_dont_know_for_no_results(self):
        """Should return I don't know for queries with no KB coverage."""
        from eaip.core.hallucination_detection import check_kb_coverage
        
        result = check_kb_coverage("test query", [])
        
        assert result.should_refuse is True

    def test_i_dont_know_message_format(self):
        """I don't know messages should be user-friendly."""
        from eaip.core.hallucination_detection import build_i_dont_know_response, check_kb_coverage
        
        coverage = check_kb_coverage("What is the quantum computing policy?", [])
        message = build_i_dont_know_response(
            query="What is the quantum computing policy?",
            coverage=coverage,
            chunks=[],
        )
        
        # Should be polite and suggest alternatives
        assert "don't have" in message.lower() or "couldn't find" in message.lower() or "not" in message.lower()


# ---------------------------------------------------------------------------
# Confidence Scoring Tests
# ---------------------------------------------------------------------------

class TestConfidenceScoring:
    """Tests for confidence score calibration."""

    def test_confidence_range(self, sample_chunks_high_relevance):
        """Confidence should be in valid range [0, 1]."""
        from eaip.core.hallucination_detection import check_kb_coverage
        
        result = check_kb_coverage("test query", sample_chunks_high_relevance)
        
        assert 0.0 <= result.coverage_score <= 1.0

    def test_confidence_correlates_with_relevance(self):
        """Higher relevance scores should yield higher confidence."""
        from eaip.core.hallucination_detection import check_kb_coverage
        
        high_rel = [{"text": "X", "rerank_score": 0.9, "doc_name": "d.pdf", "doc_id": "1"}]
        low_rel = [{"text": "X", "rerank_score": 0.3, "doc_name": "d.pdf", "doc_id": "1"}]
        
        high_result = check_kb_coverage("test", high_rel)
        low_result = check_kb_coverage("test", low_rel)
        
        assert high_result.coverage_score > low_result.coverage_score


# ---------------------------------------------------------------------------
# Threshold Configuration Tests
# ---------------------------------------------------------------------------

class TestThresholdConfiguration:
    """Tests for threshold values and configuration."""

    def test_refuse_threshold_value(self):
        """REFUSE_THRESHOLD should be set appropriately for anti-hallucination."""
        from eaip.core.hallucination_detection import REFUSE_THRESHOLD
        
        # Should be >= 0.15 for reasonable anti-hallucination
        # Was 0.12 (too low), should now be 0.20
        assert REFUSE_THRESHOLD >= 0.15
        # Should be <= 0.50 to not be too strict
        assert REFUSE_THRESHOLD <= 0.50

    def test_grounding_threshold_value(self):
        """GROUNDING_THRESHOLD should be set appropriately."""
        from eaip.core.hallucination_detection import GROUNDING_THRESHOLD
        
        # Should be at least 0.60 for enterprise quality
        assert GROUNDING_THRESHOLD >= 0.60
        # Should be <= 0.90 to allow some flexibility
        assert GROUNDING_THRESHOLD <= 0.90

    def test_kb_coverage_threshold_value(self):
        """KB_COVERAGE_THRESHOLD should be reasonable."""
        from eaip.core.hallucination_detection import KB_COVERAGE_THRESHOLD
        
        # Should be >= 0.25 for meaningful coverage
        assert KB_COVERAGE_THRESHOLD >= 0.25
        # Should be <= 0.60 to not be too restrictive
        assert KB_COVERAGE_THRESHOLD <= 0.60


# ---------------------------------------------------------------------------
# Integration Tests (require mocking)
# ---------------------------------------------------------------------------

class TestIntegration:
    """Integration tests for the full hallucination detection pipeline."""

    @pytest.mark.asyncio
    async def test_full_pipeline_high_confidence(self, sample_chunks_high_relevance):
        """Full pipeline should pass for high-confidence queries."""
        from eaip.core.hallucination_detection import (
            check_kb_coverage,
            verify_response_grounding,
        )
        
        # Step 1: Check KB coverage
        coverage = check_kb_coverage("What is the leave policy?", sample_chunks_high_relevance)
        assert coverage.has_coverage is True
        
        # Step 2: Generate response (mocked)
        response = "Employees get 25 days of annual leave."
        
        # Step 3: Verify grounding
        grounding = await verify_response_grounding(
            response=response,
            sources=sample_chunks_high_relevance,
            use_llm=False,
        )
        
        # Step 4: Check results
        assert coverage.should_refuse is False
        assert grounding.recommendation in ("PASS", "ADD_CAVEAT")

    @pytest.mark.asyncio  
    async def test_full_pipeline_refuses_hallucination(self, sample_chunks_low_relevance):
        """Full pipeline should refuse for low-coverage queries."""
        from eaip.core.hallucination_detection import check_kb_coverage
        
        # Step 1: Check KB coverage - should be low
        coverage = check_kb_coverage("test query", sample_chunks_low_relevance)
        
        # Step 2: Should refuse before generating response
        assert coverage.should_refuse is True


# ---------------------------------------------------------------------------
# User-Selected Document Tests
# ---------------------------------------------------------------------------

class TestUserSelectedDocuments:
    """Tests for handling user-selected documents (GAP 1 fix)."""

    def test_user_selected_still_checks_coverage(self):
        """User-selected docs should still run KB coverage checks."""
        from eaip.core.hallucination_detection import check_kb_coverage
        
        # Even for user-selected docs, low relevance should be flagged
        user_selected_chunks = [
            {
                "text": "Completely unrelated content about weather.",
                "rerank_score": 0.10,
                "doc_name": "user_doc.pdf",
                "doc_id": "user-001",
            }
        ]
        
        result = check_kb_coverage("What is the leave policy?", user_selected_chunks)
        
        # Should still flag low coverage even for user-selected doc
        assert result.best_match_score < 0.20
        # Should refuse due to low score
        assert result.should_refuse is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
