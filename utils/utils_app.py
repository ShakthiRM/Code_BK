"""
Application-level utilities for content processing and sanitization.
"""

import logging
import os
import re
from typing import List, Dict, Any

from better_profanity import profanity

logger = logging.getLogger(__name__)

MIN_REPLY_LENGTH = int(os.getenv("MIN_REPLY_LENGTH", "10"))
ERROR_STATUS_CODE = int(os.getenv("error_status_code", "500"))

# Sentinel values that indicate an invalid/empty LLM response
INVALID_RESPONSE_SENTINELS = {None, "None", "Empty Response", ""}


class EmptyResponseError(Exception):
    """Raised when an LLM response is None, empty, or invalid."""
    def __init__(self, message: str, status_code: int = None):
        self.status_code = status_code or ERROR_STATUS_CODE
        super().__init__(f"error_status_code {self.status_code}: {message}")


def validate_llm_response(response_text, context: str = "LLM") -> str:
    """
    Validate that a single LLM response is not None or empty.
    
    Args:
        response_text: The response text to validate (can be any type, will be str-converted).
        context: Description of where the response came from (for error messages).
    
    Returns:
        The validated, stripped response text as a string.
    
    Raises:
        EmptyResponseError: If response is None, empty, or a sentinel like 'None'/'Empty Response'.
            Includes error_status_code from environment variable (default 500).
    """
    if response_text is None:
        raise EmptyResponseError(f"{context} returned None response")
    
    text = str(response_text).strip()
    
    if text in INVALID_RESPONSE_SENTINELS:
        raise EmptyResponseError(
            f"{context} returned empty/invalid response: '{text[:100]}'"
        )
    
    if len(text) < MIN_REPLY_LENGTH:
        raise EmptyResponseError(
            f"{context} returned response too short ({len(text)} chars, "
            f"min required: {MIN_REPLY_LENGTH}): '{text[:100]}'"
        )
    
    return text


def has_valid_response(formatted_responses: List[Dict[str, Any]]) -> bool:
    """
    Check if any response in a list of formatted response dicts contains valid LLM output.
    
    Args:
        formatted_responses: List of response dictionaries containing 'reply_unformatted' key.
    
    Returns:
        True if at least one response has valid content, False otherwise.
    """
    return any(
        r.get('reply_unformatted') and 
        r.get('reply_unformatted') not in [None, "None", "Empty Response"] and 
        len(str(r.get('reply_unformatted', ''))) > MIN_REPLY_LENGTH
        for r in formatted_responses
    )

# Initialize profanity filter
profanity.load_censor_words()


def sanitize_content_for_llm(text: str) -> str:
    """
    Sanitize retrieved content to reduce content filter triggers.
    Applied before passing chunks to JTBD summarizer LLM.
    
    Performs:
    - Prompt injection pattern removal
    - Hyperlink removal
    - Profanity censoring
    - Excessive character normalization
    """
    if not text:
        return text
    
    sanitized = text
    
    # 1. Remove patterns that look like prompt injection
    sanitized = re.sub(r'(?i)(system\s*:|assistant\s*:|user\s*:)\s*', '', sanitized)
    
    # 2. Remove excessive special characters
    sanitized = re.sub(r'[<>]{3,}', '', sanitized)
    
    # 3. Normalize excessive whitespace
    sanitized = re.sub(r'\n{4,}', '\n\n\n', sanitized)
    
    # 4. Remove hyperlinks (URLs)
    sanitized = re.sub(r'https?://\S+', '', sanitized)
    sanitized = re.sub(r'www\.\S+', '', sanitized)
    
    # 5. Censor profanity
    try:
        sanitized = profanity.censor(sanitized)
    except Exception as e:
        logger.warning(f"Profanity filter failed, continuing without: {e}")
    
    return sanitized.strip()


def fix_blockquote_attributes(html: str) -> str:
    """
    Ensure all data-* attributes on <blockquote> tags have properly quoted values.
    LLMs often output unquoted attributes like data-source-name=Education AI Study
    which browsers parse incorrectly (only first word taken as value).
    """
    if not html or "<blockquote" not in html:
        return html

    def _quote_attrs(match):
        tag = match.group(0)
        # Fix unquoted data-* attributes: data-xxx=value without quotes
        # Matches data-attr=value up to the next data- attr or > or />
        tag = re.sub(
            r'(data-[a-z-]+)=(?!["\'])([^"\'>]+?)(?=\s+data-[a-z-]+=|\s*>|\s*/>)',
            lambda m: f'{m.group(1)}="{m.group(2).strip()}"',
            tag,
        )
        return tag

    return re.sub(r'<blockquote\s[^>]*>', _quote_attrs, html, flags=re.IGNORECASE)
