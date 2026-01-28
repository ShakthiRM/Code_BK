"""
Application-level utilities for content processing and sanitization.
"""

import logging
import re

from better_profanity import profanity

logger = logging.getLogger(__name__)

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
