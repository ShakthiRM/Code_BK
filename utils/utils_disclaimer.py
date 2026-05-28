"""
Responsible AI Disclaimer Utilities

This module contains constants and functions for adding Responsible AI disclaimers
to responses before sending them to the frontend.

The disclaimer text is sourced from environment variables so it can be updated
without code changes:
  - RESPONSIBLE_AI_DISCLAIMER_PLAIN: plain-text disclaimer body
  - RESPONSIBLE_AI_DISCLAIMER_HTML:  inner-HTML disclaimer body (may contain
                                     inline markup such as <strong>)

The values are read once at module import time to avoid per-request env lookups
(latency-sensitive hot path).
"""

import os

# Fallbacks preserve the original hardcoded copy in case the env var is missing,
# so output quality is never silently degraded.
_DEFAULT_DISCLAIMER_PLAIN = (
    "Thank you for using AI Messaging Assistant, powered by Microsoft Research + Insights. "
    "AMA is powered by real customer voice intelligence, helping make content more relevant, "
    "engaging, and personalized for your audience. AMA assists by providing recommendations, "
    "refinements, and audience-informed guidance to support faster, more informed business "
    "decisions. Final review and judgment remain with you."
)
_DEFAULT_DISCLAIMER_HTML = (
    "Thank you for using <strong>AI Messaging Assistant</strong>, powered by Microsoft "
    "Research + Insights. AMA is powered by real customer voice intelligence, helping make "
    "content more relevant, engaging, and personalized for your audience. AMA assists by "
    "providing recommendations, refinements, and audience-informed guidance to support "
    "faster, more informed business decisions. Final review and judgment remain with you."
)

# Read once at import time (module-level cache) for low latency.
RESPONSIBLE_AI_DISCLAIMER_BODY_PLAIN = os.environ.get("RESPONSIBLE_AI_DISCLAIMER_PLAIN", _DEFAULT_DISCLAIMER_PLAIN)
RESPONSIBLE_AI_DISCLAIMER_BODY_HTML = os.environ.get("RESPONSIBLE_AI_DISCLAIMER_HTML", _DEFAULT_DISCLAIMER_HTML)

# Final pre-formatted strings used by callers (plain text gets trailing newlines;
# HTML gets wrapped in the standard bot-response paragraph element).
RESPONSIBLE_AI_TEXT_PLAIN = f"{RESPONSIBLE_AI_DISCLAIMER_BODY_PLAIN}\n\n"
RESPONSIBLE_AI_TEXT_HTML = f'<p class="bot-response-paragraph">{RESPONSIBLE_AI_DISCLAIMER_BODY_HTML}</p>'


def add_responsible_ai_disclaimer(response_dict: dict) -> dict:
    """
    Add Responsible AI disclaimer to a response dictionary for frontend display.
    
    Args:
        response_dict: Response dictionary with 'reply' and 'reply_unformatted' keys
    
    Returns:
        Modified response dictionary with disclaimers added
    """
    response_with_disclaimer = response_dict.copy()
    response_with_disclaimer['reply'] = RESPONSIBLE_AI_TEXT_HTML + (response_dict.get('reply') or '')
    response_with_disclaimer['reply_unformatted'] = RESPONSIBLE_AI_TEXT_PLAIN + (response_dict.get('reply_unformatted') or '')
    return response_with_disclaimer


def add_disclaimer_to_similarities_differences(similarities_differences_html: str) -> str:
    """
    Add Responsible AI disclaimer to similarities/differences HTML for frontend display.
    
    Args:
        similarities_differences_html: HTML string with similarities/differences content
    
    Returns:
        HTML string with disclaimer prepended (if content exists)
    """
    if similarities_differences_html:
        return RESPONSIBLE_AI_TEXT_HTML + similarities_differences_html
    return similarities_differences_html
