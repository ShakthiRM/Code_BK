"""
Pytest test suite for health check utilities.

This module tests the run_all_health_checks function which validates
critical infrastructure components: database, OpenAI instances,
promptflow pipeline, followup generation, and document processing.

Run with:
    pytest tests/test_health.py -v              # Run all tests
    pytest tests/test_health.py -v -s           # Show print output
    pytest tests/test_health.py -k test_name    # Run specific test
    pytest tests/test_health.py -m integration  # Run only integration tests
    pytest tests/test_health.py -m "not integration"  # Skip integration tests
    pytest tests/test_health.py -v -s -k "not test_database_latency_within_threshold and not test_all_checks_healthy"  # Skip DB latency & all-healthy checks

CI/CD Mode:
    CI=true pytest tests/test_health.py -v      # Simulate CI/CD environment
"""

import pytest
from tests.test_data import (
    EXPECTED_HEALTH_CHECK_STRUCTURE,
    LATENCY_THRESHOLDS,
    HEALTH_CHECK_NUM_RUNS,
)


class TestHealthChecks:
    """Test suite for run_all_health_checks function."""

    @pytest.fixture(scope="class")
    def health_results(self):
        """Execute run_all_health_checks and return the results (once per class)."""
        from utils.utils_health import run_all_health_checks

        results = run_all_health_checks(trigger="manual")
        return results

    # --- Top-level structure tests ---

    def test_returns_dict(self, health_results):
        """Test that health check returns a dictionary."""
        assert isinstance(health_results, dict), "Health check should return a dict"

    def test_has_top_level_fields(self, health_results):
        """Test that response contains all required top-level fields."""
        for field in EXPECTED_HEALTH_CHECK_STRUCTURE["top_level_fields"]:
            assert field in health_results, f"Missing top-level field: {field}"

    def test_has_summary_fields(self, health_results):
        """Test that summary contains all required fields."""
        summary = health_results["summary"]
        for field in EXPECTED_HEALTH_CHECK_STRUCTURE["summary_fields"]:
            assert field in summary, f"Missing summary field: {field}"

    def test_trigger_value(self, health_results):
        """Test that trigger is set to the value we passed."""
        assert health_results["trigger"] == "manual"

    def test_timestamp_present(self, health_results):
        """Test that timestamp is a non-empty ISO string."""
        assert isinstance(health_results["timestamp"], str)
        assert len(health_results["timestamp"]) > 0

    def test_overall_status_valid(self, health_results):
        """Test that overall_status is one of the valid values."""
        assert health_results["overall_status"] in EXPECTED_HEALTH_CHECK_STRUCTURE["valid_statuses"]

    # --- Summary consistency tests ---

    def test_total_checks_positive(self, health_results):
        """Test that at least one check was executed."""
        assert health_results["summary"]["total_checks"] > 0

    def test_passed_plus_failed_equals_total(self, health_results):
        """Test that passed + failed equals total_checks."""
        summary = health_results["summary"]
        assert summary["passed"] + summary["failed"] == summary["total_checks"], \
            f"passed({summary['passed']}) + failed({summary['failed']}) != total({summary['total_checks']})"

    def test_avg_latency_non_negative(self, health_results):
        """Test that average latency is a non-negative number."""
        assert health_results["summary"]["avg_latency"] >= 0

    # --- Checks array tests ---

    def test_checks_is_list(self, health_results):
        """Test that checks is a non-empty list."""
        assert isinstance(health_results["checks"], list)
        assert len(health_results["checks"]) > 0, "Should have at least one check result"

    def test_each_check_has_required_fields(self, health_results):
        """Test that every check entry has the required common fields."""
        for i, check in enumerate(health_results["checks"]):
            for field in EXPECTED_HEALTH_CHECK_STRUCTURE["check_fields"]:
                assert field in check, f"Check {i} ({check.get('category','?')}) missing field: {field}"

    def test_each_check_has_valid_status(self, health_results):
        """Test that every check has a valid status value."""
        for check in health_results["checks"]:
            assert check["status"] in EXPECTED_HEALTH_CHECK_STRUCTURE["valid_statuses"], \
                f"Check '{check.get('instance')}' has invalid status: {check['status']}"

    def test_each_check_has_valid_category(self, health_results):
        """Test that every check has a recognized category."""
        for check in health_results["checks"]:
            assert check["category"] in EXPECTED_HEALTH_CHECK_STRUCTURE["valid_categories"], \
                f"Unexpected category: {check['category']}"

    def test_each_check_latency_non_negative(self, health_results):
        """Test that latency is non-negative for every check."""
        for check in health_results["checks"]:
            assert check["latency_seconds"] >= 0, \
                f"Check '{check.get('instance')}' has negative latency"

    def test_unhealthy_checks_have_error(self, health_results):
        """Test that any unhealthy check includes an error message."""
        for check in health_results["checks"]:
            if check["status"] == "unhealthy":
                assert "error" in check, \
                    f"Unhealthy check '{check.get('instance')}' missing 'error' field"

    # --- Database check tests ---

    def test_database_check_exists(self, health_results):
        """Test that a database check is present in results."""
        db_checks = [c for c in health_results["checks"] if c["category"] == "database"]
        assert len(db_checks) >= 1, "Should have at least one database check"

    def test_database_latency_within_threshold(self, health_results):
        """Test that database latency is within the acceptable threshold."""
        db_checks = [c for c in health_results["checks"] if c["category"] == "database"]
        for check in db_checks:
            if check["status"] == "healthy":
                assert check["latency_seconds"] <= LATENCY_THRESHOLDS["database"] * 2, \
                    f"Database latency {check['latency_seconds']:.3f}s is excessively slow"

    # --- OpenAI LLM check tests ---

    def test_openai_llm_check_exists(self, health_results):
        """Test that at least one LLM instance check is present."""
        llm_checks = [c for c in health_results["checks"] if c["category"] == "openai_llm"]
        assert len(llm_checks) >= 1, "Should have at least one OpenAI LLM check"

    def test_openai_llm_latency_within_threshold(self, health_results):
        """Test that healthy LLM instance latencies are within threshold."""
        llm_checks = [c for c in health_results["checks"] if c["category"] == "openai_llm"]
        for check in llm_checks:
            if check["status"] == "healthy":
                assert check["latency_seconds"] <= LATENCY_THRESHOLDS["openai_llm"] * 2, \
                    f"LLM '{check['instance']}' latency {check['latency_seconds']:.3f}s is excessively slow"

    # --- OpenAI Embedding check tests ---

    def test_openai_embedding_check_exists(self, health_results):
        """Test that at least one embedding instance check is present."""
        embed_checks = [c for c in health_results["checks"] if c["category"] == "openai_embedding"]
        assert len(embed_checks) >= 1, "Should have at least one OpenAI embedding check"

    def test_openai_embedding_latency_within_threshold(self, health_results):
        """Test that healthy embedding instance latencies are within threshold."""
        embed_checks = [c for c in health_results["checks"] if c["category"] == "openai_embedding"]
        for check in embed_checks:
            if check["status"] == "healthy":
                assert check["latency_seconds"] <= LATENCY_THRESHOLDS["openai_embedding"] * 2, \
                    f"Embedding '{check['instance']}' latency {check['latency_seconds']:.3f}s is excessively slow"

    # --- Promptflow check tests ---

    def test_promptflow_check_exists(self, health_results):
        """Test that a promptflow check is present."""
        pf_checks = [c for c in health_results["checks"] if c["category"].startswith("promptflow")]
        assert len(pf_checks) >= 1, "Should have at least one promptflow check"

    def test_promptflow_has_statistics(self, health_results):
        """Test that a healthy promptflow check includes run statistics."""
        pf_checks = [c for c in health_results["checks"] if c["category"].startswith("promptflow")]
        for check in pf_checks:
            if check["status"] == "healthy":
                assert "min_latency" in check, "Healthy promptflow check should have min_latency"
                assert "max_latency" in check, "Healthy promptflow check should have max_latency"
                assert "num_runs" in check, "Healthy promptflow check should have num_runs"
                assert check["num_runs"] == HEALTH_CHECK_NUM_RUNS, f"Expected {HEALTH_CHECK_NUM_RUNS} runs, got {check['num_runs']}"

    def test_promptflow_latency_within_threshold(self, health_results):
        """Test that average promptflow latency is within threshold."""
        pf_checks = [c for c in health_results["checks"] if c["category"].startswith("promptflow")]
        for check in pf_checks:
            if check["status"] == "healthy":
                threshold = LATENCY_THRESHOLDS.get(check["category"], 120)
                assert check["latency_seconds"] <= threshold, \
                    f"Promptflow avg latency {check['latency_seconds']:.3f}s > {threshold}s threshold"

    # --- Followup generation check tests ---

    def test_followup_check_exists(self, health_results):
        """Test that a followup generation check is present."""
        fu_checks = [c for c in health_results["checks"] if c["category"] == "generate_followup"]
        assert len(fu_checks) >= 1, "Should have at least one generate_followup check"

    def test_followup_latency_within_threshold(self, health_results):
        """Test that followup generation latency is within threshold."""
        fu_checks = [c for c in health_results["checks"] if c["category"] == "generate_followup"]
        for check in fu_checks:
            if check["status"] == "healthy":
                assert check["latency_seconds"] <= LATENCY_THRESHOLDS["generate_followup"], \
                    f"Followup latency {check['latency_seconds']:.3f}s > {LATENCY_THRESHOLDS['generate_followup']}s threshold"

    # --- Document processing check tests ---

    def test_document_processing_check_exists(self, health_results):
        """Test that a document processing check is present."""
        doc_checks = [c for c in health_results["checks"] if c["category"] == "document_processing"]
        assert len(doc_checks) >= 1, "Should have at least one document_processing check"

    def test_document_processing_latency_within_threshold(self, health_results):
        """Test that document processing latency is within threshold."""
        doc_checks = [c for c in health_results["checks"] if c["category"] == "document_processing"]
        for check in doc_checks:
            if check["status"] == "healthy":
                assert check["latency_seconds"] <= LATENCY_THRESHOLDS["document_processing"], \
                    f"Document processing latency {check['latency_seconds']:.3f}s > {LATENCY_THRESHOLDS['document_processing']}s threshold"

    # --- Overall health consistency ---

    def test_overall_unhealthy_if_any_check_failed(self, health_results):
        """Test that overall_status is unhealthy if any individual check failed."""
        has_failure = any(c["status"] == "unhealthy" for c in health_results["checks"])
        if has_failure:
            assert health_results["overall_status"] == "unhealthy", \
                "overall_status should be 'unhealthy' when any check fails"

    def test_overall_healthy_if_all_checks_passed(self, health_results):
        """Test that overall_status is healthy or slow when all checks passed."""
        all_healthy = all(c["status"] == "healthy" for c in health_results["checks"])
        if all_healthy:
            assert health_results["overall_status"] in ("healthy", "slow"), \
                "overall_status should be 'healthy' or 'slow' when all checks pass"

    def test_all_checks_healthy(self, health_results):
        """Test that all individual health checks passed (main assertion)."""
        failed = [c for c in health_results["checks"] if c["status"] == "unhealthy"]
        if failed:
            details = "\n".join(
                f"  - {c['category']}/{c['instance']}: {c.get('error', 'no error detail')}"
                for c in failed
            )
            pytest.fail(f"{len(failed)} health check(s) failed:\n{details}")
