import os
import re


DEFAULT_AUDIENCE_LABEL_TEMPLATE = "{response_title} - for {audience_name}"
# Either token may be used in a configured template. ``{whitepaper_title}`` is
# retained for backward compatibility with previously deployed templates.
TITLE_TOKENS = ("{response_title}", "{whitepaper_title}")


def get_audience_title_task_types() -> set:
    """Return the set of task types (lowercased) for which an audience_title
    should be built and stored. Configurable via the
    AUDIENCE_TITLE_TASK_TYPES env var (comma-separated, case-insensitive).
    """
    return {
        t.strip().lower()
        for t in os.getenv("AUDIENCE_TITLE_TASK_TYPES", "whitepaper").split(",")
        if t.strip()
    }


def should_store_audience_title(task_type: str) -> bool:
    """Return True when the given task type is configured to carry an
    audience_title."""
    return str(task_type or "").strip().lower() in get_audience_title_task_types()



def get_audience_label_template() -> str:
    """Return validated label template from env or default fallback."""
    candidate = os.getenv("AUDIENCE_LABEL_TEMPLATE") or os.getenv(
        "WHITEPAPER_AUDIENCE_LABEL_TEMPLATE",
        DEFAULT_AUDIENCE_LABEL_TEMPLATE,
    )
    if not isinstance(candidate, str):
        return DEFAULT_AUDIENCE_LABEL_TEMPLATE
    if "{audience_name}" not in candidate:
        return DEFAULT_AUDIENCE_LABEL_TEMPLATE
    if not any(token in candidate for token in TITLE_TOKENS):
        return DEFAULT_AUDIENCE_LABEL_TEMPLATE
    return candidate


def split_semicolon_values(value: str) -> list:
    if not value:
        return []
    return [item.strip() for item in value.split(";") if item.strip()]


def join_semicolon_values(values: list) -> str:
    return ";".join([(v or "").strip() for v in values if (v or "").strip()])


def extract_response_title(response_text: str) -> str:
    """
    Best-effort response title extraction from raw LLM Markdown text.

    Priority:
    1) Table row with "Slide 1: Cover | Primary Title" pattern
    2) Markdown H1 heading (# Title) — the response title
    3) Any Markdown heading (## - ######) as fallback
    4) Explicit title markers (e.g., "Title:")
    5) First non-empty line (sanitized)
    """
    if not response_text:
        return ""

    text = response_text.strip()

    # 1) Look for "Slide 1: Cover | Primary Title" pattern in markdown table
    table_title = re.search(
        r"\|\s*Slide 1:\s*Cover\s*\|\s*Primary Title\s*\|\s*([^|]+)\s*\|",
        text,
        flags=re.IGNORECASE,
    )
    if table_title:
        return _normalize_title(table_title.group(1))

    # 2) Markdown H1 ONLY (exactly one '#', not '##' or more)
    md_h1 = re.search(
        r"^\s{0,3}#\s+(.+?)\s*#*\s*$",
        text,
        flags=re.MULTILINE,
    )
    if md_h1:
        return _normalize_title(md_h1.group(1))

    # 3) Any Markdown heading (fallback if no H1 present)
    markdown_heading = re.search(r"^\s*#{1,6}\s+(.+)$", text, flags=re.MULTILINE)
    if markdown_heading:
        return _normalize_title(markdown_heading.group(1))

    # 4) Explicit title markers
    explicit_title = re.search(
        r"(?im)^\s*(?:whitepaper\s+title|title|headline)\s*[:\-]\s*(.+)$",
        text,
    )
    if explicit_title:
        return _normalize_title(explicit_title.group(1))

    # 5) First non-empty line
    for line in text.splitlines():
        candidate = _normalize_title(line)
        if candidate:
            return candidate

    return ""


def build_audience_title(response_title: str, audience_name: str) -> str:
    """Build final label using env template with safe defaults."""
    safe_title = _normalize_title(response_title) or "Untitled"
    safe_audience = (audience_name or "").strip() or "Unknown Audience"
    template = get_audience_label_template()
    try:
        return template.format(
            response_title=safe_title,
            whitepaper_title=safe_title,
            audience_name=safe_audience,
        )
    except Exception:
        return DEFAULT_AUDIENCE_LABEL_TEMPLATE.format(
            response_title=safe_title,
            audience_name=safe_audience,
        )


def _normalize_title(value: str) -> str:
    if not value:
        return ""
    title = value.strip()
    title = re.sub(r"<[^>]+>", "", title)
    title = re.sub(r"^\s*[-*#>\d.\)\(\[\]]+\s*", "", title)
    title = re.sub(r"\s+", " ", title).strip(" \t\n\r:-")
    if len(title) > 180:
        title = title[:180].rstrip()
    return title
