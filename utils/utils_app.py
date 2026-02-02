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


def has_valid_response(formatted_responses: List[Dict[str, Any]]) -> bool:
    """
    Check if any response in the list contains a valid LLM response.
    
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
