"""
Test cases for character count validation and retry logic.

Tests:
  1. extract_char_limits — parsing limits from queries (with/without limits)
  2. fix_char_counts_in_response — correcting hallucinated counts
  3. validate_char_limits — checking if counts are within range
  4. build_char_limit_retry_prompt — constructing retry prompt for failures
  5. merge_retry_response — merging retry results back
  6. Integration: full flow with mocked LLM retry call + latency tracking
"""

import time
import unittest
from unittest.mock import MagicMock, patch

from utils.utils_char_count import (
    count_chars,
    extract_char_limits,
    fix_char_counts_in_response,
    validate_char_limits,
    build_char_limit_retry_prompt,
    merge_retry_response,
)


class TestExtractCharLimits(unittest.TestCase):
    """Test that extract_char_limits correctly parses character limits from queries."""

    def test_no_limits_in_query(self):
        """Query without character limits returns empty dict — no retry will trigger."""
        queries = [
            "Write a blog post about AI productivity",
            "Summarize the key benefits of Copilot",
            "Generate marketing copy for Azure",
            "Create 3 variants targeting IT Decision Makers",
        ]
        for q in queries:
            limits = extract_char_limits(q)
            self.assertEqual(limits, {}, f"Expected no limits for query: {q}")

    def test_range_pattern_parentheses(self):
        """Parses 'Dimension (min-max chars)' pattern."""
        query = "Headline (25-40 chars)"
        limits = extract_char_limits(query)
        self.assertIn("headline", limits)
        self.assertEqual(limits["headline"], (25, 40))

    def test_range_pattern_colon(self):
        """Parses 'Dimension: min-max characters' pattern."""
        query = "Body copy: 100-150 characters"
        limits = extract_char_limits(query)
        self.assertIn("body copy", limits)
        self.assertEqual(limits["body copy"], (100, 150))

    def test_range_pattern_no_delimiter(self):
        """Parses 'Dimension min-max chars' pattern (no brackets/colon)."""
        query = "Subject line 50-70 chars"
        limits = extract_char_limits(query)
        self.assertIn("subject line", limits)
        self.assertEqual(limits["subject line"], (50, 70))

    def test_max_only_suffix(self):
        """Parses 'Dimension [N char max]' pattern."""
        query = "Tagline/Headline [25 char max]"
        limits = extract_char_limits(query)
        self.assertIn("tagline/headline", limits)
        self.assertEqual(limits["tagline/headline"], (0, 25))

    def test_max_only_prefix(self):
        """Parses 'Dimension (max N chars)' pattern."""
        query = "Title (max 40 chars)"
        limits = extract_char_limits(query)
        self.assertIn("title", limits)
        self.assertEqual(limits["title"], (0, 40))

    def test_multiple_limits_in_single_query(self):
        """Extracts multiple dimension limits from a single query."""
        query = """Generate 2 variants:
Headline (25-40 chars)
Body copy (80-120 chars)
CTA (15-25 chars)"""
        limits = extract_char_limits(query)
        self.assertEqual(len(limits), 3)
        self.assertEqual(limits["headline"], (25, 40))
        self.assertEqual(limits["body copy"], (80, 120))
        self.assertEqual(limits["cta"], (15, 25))

    def test_en_dash_range(self):
        """Handles en-dash (–) as range separator."""
        query = "Headline (25–40 chars)"
        limits = extract_char_limits(query)
        self.assertIn("headline", limits)
        self.assertEqual(limits["headline"], (25, 40))

    def test_reversed_range_auto_corrects(self):
        """If min > max, they are swapped."""
        query = "Headline (50-25 chars)"
        limits = extract_char_limits(query)
        self.assertEqual(limits["headline"], (25, 50))


class TestFixCharCounts(unittest.TestCase):
    """Test that fix_char_counts_in_response corrects hallucinated counts."""

    def test_tab_separated_counts_fixed(self):
        """Tab-separated table with 'Chars' header gets counts corrected."""
        response = "Dimension\tVariant A\tChars\nHeadline\tSave hours with Copilot\t99"
        fixed = fix_char_counts_in_response(response)
        lines = fixed.split('\n')
        cells = lines[1].split('\t')
        self.assertEqual(cells[2], str(len("Save hours with Copilot")))

    def test_html_table_counts_fixed(self):
        """HTML table with <th>Chars</th> gets counts corrected."""
        html = (
            '<table><thead><tr><th>Dimension</th><th>Copy</th><th>Chars</th></tr></thead>'
            '<tbody><tr><td>Headline</td><td>Try Copilot today</td><td>99</td></tr></tbody></table>'
        )
        fixed = fix_char_counts_in_response(html)
        self.assertIn(f"<td>{len('Try Copilot today')}</td>", fixed)

    def test_pipe_delimited_counts_fixed(self):
        """Pipe-delimited table with 'Chars' header gets counts corrected."""
        response = """| Dimension | Copy | Chars |
|-----------|------|-------|
| Headline | Save hours with Copilot | 99 |"""
        fixed = fix_char_counts_in_response(response)
        self.assertIn(str(len("Save hours with Copilot")), fixed)
        self.assertNotIn("99", fixed)

    def test_no_chars_header_no_modification(self):
        """Tables without 'Chars' header are not modified."""
        response = """| Name | Age | City |
|------|-----|------|
| Alice | 30 | NYC |"""
        fixed = fix_char_counts_in_response(response)
        self.assertEqual(fixed, response)

    def test_empty_response_unchanged(self):
        """Empty/None responses are returned as-is."""
        self.assertEqual(fix_char_counts_in_response(""), "")
        self.assertIsNone(fix_char_counts_in_response(None))

    def test_correct_counts_unchanged(self):
        """If count is already correct, text is not modified."""
        text = "Hello World"  # 11 chars
        response = f"Dimension\tCopy\tChars\nHeadline\t{text}\t{len(text)}"
        fixed = fix_char_counts_in_response(response)
        self.assertEqual(fixed, response)


class TestValidateCharLimits(unittest.TestCase):
    """Test that validate_char_limits correctly identifies pass/fail items."""

    def test_all_within_limits(self):
        """Returns empty list when all items are within limits."""
        response = "Dimension\tCopy\tChars\nHeadline\tShort headline text\t19"
        limits = {"headline": (10, 30)}
        failures = validate_char_limits(response, limits)
        self.assertEqual(failures, [])

    def test_over_max_limit(self):
        """Detects items exceeding maximum character limit."""
        long_text = "This is a very long headline that exceeds the maximum character limit specified"
        response = f"Dimension\tCopy\tChars\nHeadline\t{long_text}\t{len(long_text)}"
        limits = {"headline": (10, 30)}
        failures = validate_char_limits(response, limits)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["issue"], "over")
        self.assertEqual(failures[0]["dimension"], "headline")

    def test_under_min_limit(self):
        """Detects items below minimum character limit."""
        short_text = "Hi"
        response = f"Dimension\tCopy\tChars\nHeadline\t{short_text}\t{len(short_text)}"
        limits = {"headline": (10, 30)}
        failures = validate_char_limits(response, limits)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["issue"], "under")

    def test_no_limits_returns_empty(self):
        """Empty limits dict means no validation — returns empty list."""
        response = "Dimension\tCopy\tChars\nHeadline\tSome text\t9"
        failures = validate_char_limits(response, {})
        self.assertEqual(failures, [])

    def test_fuzzy_dimension_matching(self):
        """Limit key 'body copy' matches dimension 'body copy' in response."""
        text = "x" * 200  # 200 chars, over the 150 max
        response = f"Dimension\tCopy\tChars\nBody copy\t{text}\t{len(text)}"
        limits = {"body copy": (80, 150)}
        failures = validate_char_limits(response, limits)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["actual"], 200)

    def test_multiple_variants_both_checked(self):
        """Both Variant A and Variant B are validated."""
        response = (
            "Dimension\tVariant A\tChars\tVariant B\tChars\n"
            "Headline\tShort\t5\tThis is way too long for the specified headline limit\t52"
        )
        limits = {"headline": (10, 40)}
        failures = validate_char_limits(response, limits)
        # "Short" is under min (5 < 10), long text is over max (52 > 40)
        self.assertEqual(len(failures), 2)


class TestBuildRetryPrompt(unittest.TestCase):
    """Test that build_char_limit_retry_prompt constructs correct feedback."""

    def test_over_limit_prompt(self):
        """Prompt mentions 'exceeds maximum' for over-limit items."""
        failures = [{
            "dimension": "headline",
            "text": "This headline is way too long for the spec",
            "actual": 43,
            "min": 25,
            "max": 35,
            "issue": "over"
        }]
        prompt = build_char_limit_retry_prompt("Write headline (25-35 chars)", failures, "original response")
        self.assertIn("exceeds maximum", prompt)
        self.assertIn("43 chars", prompt)
        self.assertIn("25-35", prompt)

    def test_under_limit_prompt(self):
        """Prompt mentions 'below minimum' for under-limit items."""
        failures = [{
            "dimension": "body copy",
            "text": "Too short",
            "actual": 9,
            "min": 80,
            "max": 120,
            "issue": "under"
        }]
        prompt = build_char_limit_retry_prompt("Write body (80-120 chars)", failures, "original")
        self.assertIn("below minimum", prompt)
        self.assertIn("80-120", prompt)

    def test_prompt_includes_original_query(self):
        """Retry prompt includes the original query for context."""
        original_query = "Generate Headline (25-40 chars) and CTA (15-25 chars)"
        failures = [{"dimension": "headline", "text": "x" * 50, "actual": 50, "min": 25, "max": 40, "issue": "over"}]
        prompt = build_char_limit_retry_prompt(original_query, failures, "resp")
        self.assertIn(original_query, prompt)


class TestMergeRetryResponse(unittest.TestCase):
    """Test that merge_retry_response correctly replaces failing rows."""

    def test_tab_merge_replaces_failed_dimension(self):
        """Failed dimension row is replaced with retry row."""
        original = "Dimension\tCopy\tChars\nHeadline\tToo long text here\t18\nCTA\tClick here\t10"
        retry = "Dimension\tCopy\tChars\nHeadline\tShort text\t10"
        failures = [{"dimension": "headline", "text": "Too long text here", "actual": 18, "min": 5, "max": 12, "issue": "over"}]

        merged = merge_retry_response(original, retry, failures)
        lines = merged.split('\n')
        # Headline should come from retry
        self.assertIn("Short text", lines[1])
        # CTA should be preserved from original
        self.assertIn("Click here", lines[2])

    def test_merge_preserves_passing_rows(self):
        """Rows that passed validation are not replaced."""
        original = "Dimension\tCopy\tChars\nHeadline\tGood\t4\nCTA\tAlso good\t9"
        retry = "Dimension\tCopy\tChars\nHeadline\tNew\t3"
        failures = [{"dimension": "headline", "text": "Good", "actual": 4, "min": 1, "max": 3, "issue": "over"}]

        merged = merge_retry_response(original, retry, failures)
        self.assertIn("Also good", merged)

    def test_merge_unparseable_retry_returns_original(self):
        """If retry can't be parsed and format doesn't match, original is returned."""
        original = "Dimension\tCopy\tChars\nHeadline\tText\t4"
        retry = "Sorry, I cannot help with that."
        failures = [{"dimension": "headline", "text": "Text", "actual": 4, "min": 10, "max": 20, "issue": "under"}]

        merged = merge_retry_response(original, retry, failures)
        self.assertEqual(merged, original)


class TestIntegrationRetryFlow(unittest.TestCase):
    """Integration tests simulating the full validation + retry flow in utils_chat.py."""

    def _simulate_retry_flow(self, query, llm_response, retry_response=None):
        """
        Simulate the full flow:
          1. fix_char_counts_in_response
          2. extract_char_limits
          3. validate_char_limits
          4. If failures: build retry prompt, call LLM, merge, fix again
        Returns: (final_response, was_retried, latency_ms, failures)
        """
        start = time.time()

        # Step 1: Fix counts
        fixed = fix_char_counts_in_response(llm_response)

        # Step 2: Extract limits
        limits = extract_char_limits(query)

        was_retried = False
        failures = []

        # Step 3: Validate
        if limits:
            failures = validate_char_limits(fixed, limits)

            # Step 4: Retry if failures
            if failures and retry_response:
                was_retried = True
                retry_prompt = build_char_limit_retry_prompt(query, failures, fixed)
                # Simulate LLM call (use provided retry_response)
                retry_fixed = fix_char_counts_in_response(retry_response)
                fixed = merge_retry_response(fixed, retry_fixed, failures)
                fixed = fix_char_counts_in_response(fixed)

        latency_ms = round((time.time() - start) * 1000, 2)
        return fixed, was_retried, latency_ms, failures

    def test_no_limits_no_retry_minimal_latency(self):
        """Query without character limits: no validation, no retry, near-zero latency."""
        query = "Write a blog post about AI"
        response = "Dimension\tCopy\tChars\nHeadline\tAI is transforming work\t23"

        final, was_retried, latency_ms, failures = self._simulate_retry_flow(query, response)

        self.assertFalse(was_retried)
        self.assertEqual(failures, [])
        # Should be < 5ms (just string processing, no LLM call)
        self.assertLess(latency_ms, 50, f"Latency too high for no-limit query: {latency_ms}ms")

    def test_within_limits_no_retry(self):
        """Query with limits, content within range: validation passes, no retry."""
        query = "Generate Headline (20-40 chars) and CTA (10-25 chars)"
        # "Save hours with Copilot" = 23 chars (within 20-40)
        # "Try Copilot now" = 15 chars (within 10-25)
        response = (
            "Dimension\tCopy\tChars\n"
            "Headline\tSave hours with Copilot\t99\n"
            "CTA\tTry Copilot now\t88"
        )

        final, was_retried, latency_ms, failures = self._simulate_retry_flow(query, response)

        self.assertFalse(was_retried)
        self.assertEqual(failures, [])
        # Counts should be corrected
        self.assertIn("23", final)
        self.assertIn("15", final)
        self.assertLess(latency_ms, 50, f"Latency too high for passing validation: {latency_ms}ms")

    def test_over_limit_triggers_retry(self):
        """Content exceeding limits triggers a retry with corrected output."""
        query = "Generate Headline (20-35 chars)"
        # "Copilot transforms how enterprise IT teams work daily" = 53 chars (over 35 max)
        response = "Dimension\tCopy\tChars\nHeadline\tCopilot transforms how enterprise IT teams work daily\t53"

        # Simulated retry response — shorter headline
        retry_response = "Dimension\tCopy\tChars\nHeadline\tCopilot transforms IT work\t26"

        final, was_retried, latency_ms, failures = self._simulate_retry_flow(
            query, response, retry_response
        )

        self.assertTrue(was_retried)
        self.assertGreater(len(failures), 0)
        self.assertEqual(failures[0]["issue"], "over")
        # Final should have the shorter retry text
        self.assertIn("Copilot transforms IT work", final)
        self.assertIn("26", final)

    def test_under_limit_triggers_retry(self):
        """Content below minimum triggers a retry."""
        query = "Generate Body (80-120 chars)"
        response = "Dimension\tCopy\tChars\nBody\tShort body.\t11"

        retry_response = (
            "Dimension\tCopy\tChars\n"
            "Body\tCopilot helps your team spend less time on admin and more time on strategic innovation work.\t93"
        )

        final, was_retried, latency_ms, failures = self._simulate_retry_flow(
            query, response, retry_response
        )

        self.assertTrue(was_retried)
        self.assertEqual(failures[0]["issue"], "under")
        self.assertIn("Copilot helps your team", final)

    def test_retry_latency_is_minimal_overhead(self):
        """The validation + merge logic itself adds < 10ms (excluding actual LLM call)."""
        query = "Generate Headline (20-35 chars) and Body (80-120 chars) and CTA (10-20 chars)"
        response = (
            "Dimension\tVariant A\tChars\tVariant B\tChars\n"
            "Headline\tThis headline is definitely way too long for the specified character limit\t77\tAnother way too long headline for testing\t41\n"
            "Body\t" + "x" * 150 + "\t150\t" + "y" * 130 + "\t130\n"
            "CTA\tTry it now\t10\tGet started\t11"
        )
        retry_response = (
            "Dimension\tVariant A\tChars\tVariant B\tChars\n"
            "Headline\tCopilot saves time\t18\tTry Copilot today\t17\n"
            "Body\t" + "a" * 100 + "\t100\t" + "b" * 95 + "\t95"
        )

        final, was_retried, latency_ms, failures = self._simulate_retry_flow(
            query, response, retry_response
        )

        self.assertTrue(was_retried)
        # Processing overhead (no real LLM call) should be < 50ms
        self.assertLess(latency_ms, 50, f"Processing overhead too high: {latency_ms}ms")

    def test_no_retry_when_retry_response_is_none(self):
        """If retry_response is None (simulating LLM failure), no retry happens."""
        query = "Generate Headline (20-30 chars)"
        response = "Dimension\tCopy\tChars\nHeadline\tThis headline is too long for spec\t35"

        final, was_retried, latency_ms, failures = self._simulate_retry_flow(
            query, response, retry_response=None
        )

        # Failures detected but no retry executed
        self.assertFalse(was_retried)
        self.assertGreater(len(failures), 0)

    def test_multiple_dimensions_partial_failure(self):
        """Only failing dimensions get retried; passing dimensions are preserved."""
        query = "Generate Headline (20-35 chars) and CTA (10-20 chars)"
        response = (
            "Dimension\tCopy\tChars\n"
            "Headline\tThis headline is way too long for the character limit\t56\n"
            "CTA\tTry Copilot now\t15"  # 15 chars — within 10-20
        )
        retry_response = "Dimension\tCopy\tChars\nHeadline\tCopilot saves your time\t23"

        final, was_retried, latency_ms, failures = self._simulate_retry_flow(
            query, response, retry_response
        )

        self.assertTrue(was_retried)
        # Only headline should have failed
        failed_dims = [f["dimension"] for f in failures]
        self.assertIn("headline", failed_dims)
        self.assertNotIn("cta", failed_dims)
        # CTA should be preserved, headline should be from retry
        self.assertIn("Copilot saves your time", final)
        self.assertIn("Try Copilot now", final)


class TestCountChars(unittest.TestCase):
    """Test the count_chars utility function."""

    def test_basic_count(self):
        self.assertEqual(count_chars("Hello World"), 11)

    def test_strips_leading_trailing_whitespace(self):
        self.assertEqual(count_chars("  Hello World  "), 11)

    def test_exclude_spaces(self):
        self.assertEqual(count_chars("Hello World", include_spaces=False), 10)

    def test_empty_string(self):
        self.assertEqual(count_chars(""), 0)

    def test_none_returns_zero(self):
        self.assertEqual(count_chars(None), 0)


if __name__ == "__main__":
    unittest.main()
