"""
Responsible AI Disclaimer Utilities

This module contains constants and functions for adding Responsible AI disclaimers
to responses before sending them to the frontend.

"""

# Responsible AI disclaimer text constants
RESPONSIBLE_AI_TEXT_PLAIN = "Thank you for using AI Messaging Assistant, powered by Microsoft Research + Insights. Your AI-crafted response is below. AMA assists and provides feedback, but the final expertise rests with you — you are the expert in the loop. Review, refine if needed, and use AMA as one of the inputs to support a fast, informed business decision.\n\n"
RESPONSIBLE_AI_TEXT_HTML = '<p class="bot-response-paragraph">Thank you for using <strong>AI Messaging Assistant</strong>, powered by Microsoft Research + Insights. Your AI-crafted response is below. AMA assists and provides feedback, but the final expertise rests with you — you are the expert in the loop. Review, refine if needed, and use AMA as one of the inputs to support a fast, informed business decision.</p>'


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
