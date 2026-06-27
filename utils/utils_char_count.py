"""
Post-processing utility for dynamically correcting character counts in LLM-generated
structured content. Works for ANY task/response format — no hardcoded zone types needed.

LLMs cannot reliably count characters — they tokenize text, not characters.
This module uses Python's len() to find and replace ALL hallucinated character counts
in LLM output, regardless of the specific task, zone names, or formatting structure.

Detection approach:
  Finds "Chars" column headers in tables (HTML, tab-separated, or pipe-delimited).
  Once a "Chars" column is identified, the text in the preceding column is measured
  with len() and the reported count is replaced with the actual value.
"""

import re
import logging

logger = logging.getLogger(__name__)


def count_chars(text: str, include_spaces: bool = True) -> int:
    """
    Count characters in text.

    Args:
        text: The text to count characters for.
        include_spaces: If True, count spaces. If False, exclude spaces.

    Returns:
        Character count.
    """
    if not text:
        return 0
    if include_spaces:
        return len(text.strip())
    return len(text.strip().replace(" ", ""))


def fix_char_counts_in_response(response_text: str) -> str:
    """
    Dynamically find and replace ALL hallucinated character counts in any LLM response.

    This function detects multiple common patterns where an LLM reports a character
    count alongside generated text, computes the actual count via len(), and replaces
    the reported number. Works for any task type — whitepapers, blogs, social posts, etc.

    Detected patterns:
      1. Markdown table: | zone | char spec | copy text | <reported_count> |
      2. Zone label + trailing count: SOME LABEL copy text here <number>
      3. Parenthetical count: "copy text" (85 chars) or copy text (85)
      4. Bracket count: copy text [85]
      5. Chars annotation: copy text — 85 chars

    Args:
        response_text: Raw LLM response that may contain char count annotations.

    Returns:
        Response text with all character counts corrected to actual values.
    """
    if not response_text:
        return response_text

    result = response_text
    result = _fix_html_table_counts(result)
    result = _fix_tab_separated_counts(result)
    result = _fix_table_row_counts(result)
    result = _fix_zone_label_trailing_counts(result)
    result = _fix_parenthetical_char_counts(result)
    result = _fix_bracket_char_counts(result)
    result = _fix_dash_char_annotation(result)
    result = _fix_heading_bracket_counts(result)

    return result


def _fix_html_table_counts(text: str) -> str:
    """
    Fix character counts in HTML tables by finding "Chars" column headers.

    Approach:
      1. Find <th> cells that contain "Chars" — these mark the count columns
      2. For each data row, the cell at the "Chars" position contains the reported count
      3. The cell immediately BEFORE the "Chars" position contains the text
      4. Replace the reported count with len(text)
    """
    if '<th' not in text or '<td' not in text:
        return text

    # Find all tables in the HTML
    table_pattern = re.compile(r'<table[^>]*>(.*?)</table>', re.DOTALL)
    
    result = text
    for table_match in table_pattern.finditer(text):
        table_html = table_match.group(0)
        fixed_table = _fix_single_html_table(table_html)
        if fixed_table != table_html:
            result = result.replace(table_html, fixed_table, 1)

    return result


def _fix_single_html_table(table_html: str) -> str:
    """Fix char counts in a single HTML table."""
    # Extract header cells to find "Chars" column positions
    header_pattern = re.compile(r'<th[^>]*>(.*?)</th>', re.DOTALL)
    headers = [_strip_html_entities(h.group(1)).strip() for h in header_pattern.finditer(table_html)]

    if not headers:
        return table_html

    # Find which column indices are "Chars" columns (case-insensitive)
    chars_col_indices = []
    for i, h in enumerate(headers):
        if h.lower() in ('chars', 'char', 'count', 'char count', 'characters'):
            chars_col_indices.append(i)

    if not chars_col_indices:
        return table_html

    # Process each data row
    row_pattern = re.compile(r'(<tr[^>]*>)(.*?)(</tr>)', re.DOTALL)
    td_pattern = re.compile(r'(<td[^>]*>)(.*?)(</td>)', re.DOTALL)

    result = table_html
    for row_match in row_pattern.finditer(table_html):
        row_html = row_match.group(0)

        # Skip header rows (contain <th>)
        if '<th' in row_html:
            continue

        cells = list(td_pattern.finditer(row_html))
        if not cells:
            continue

        # For each "Chars" column, fix the count
        new_row = row_html
        for chars_idx in chars_col_indices:
            # The text is in the column BEFORE the "Chars" column
            text_idx = chars_idx - 1
            if text_idx < 0 or chars_idx >= len(cells):
                continue

            text_cell = cells[text_idx]
            count_cell = cells[chars_idx]

            # Extract and clean the text content
            text_content = _strip_html_entities(text_cell.group(2).strip())
            count_content = count_cell.group(2).strip()

            # Skip if count cell is empty/nbsp or text cell is empty
            if not text_content or not count_content or count_content == '&nbsp;':
                continue

            # Skip if count cell isn't a number
            clean_count = _strip_html_entities(count_content)
            if not re.match(r'^\d{1,4}$', clean_count):
                continue

            reported_count = int(clean_count)
            actual_count = count_chars(text_content)

            if actual_count != reported_count:
                logger.debug(
                    f"HTML Chars fix: '{text_content[:50]}...' "
                    f"reported={reported_count}, actual={actual_count}"
                )
                # Replace just the count in this cell
                old_td = count_cell.group(0)
                new_td = f"{count_cell.group(1)}{actual_count}{count_cell.group(3)}"
                new_row = new_row.replace(old_td, new_td, 1)

        if new_row != row_html:
            result = result.replace(row_html, new_row, 1)

    return result


def _strip_html_entities(text: str) -> str:
    """Strip common HTML entities and tags from text for accurate character counting."""
    # Replace common entities
    text = text.replace('&nbsp;', '')
    text = text.replace('&mdash;', '—')
    text = text.replace('&ndash;', '–')
    text = text.replace('&rsquo;', '\u2019')
    text = text.replace('&lsquo;', '\u2018')
    text = text.replace('&rdquo;', '\u201d')
    text = text.replace('&ldquo;', '\u201c')
    text = text.replace('&amp;', '&')
    text = text.replace('&lt;', '<')
    text = text.replace('&gt;', '>')
    # Remove any remaining HTML tags
    text = re.sub(r'<[^>]+>', '', text)
    return text.strip()


def _fix_tab_separated_counts(text: str) -> str:
    """
    Fix character counts in tab-separated tables by finding "Chars" column headers.

    Approach:
      1. Find header rows containing "Chars" tab-separated cells
      2. Record which column indices have "Chars"
      3. For each data row, replace the value at "Chars" positions with len(preceding_column)

    Example:
      Header:  Dimension\tVariant A\tChars\tVariant B\tChars
      Data:    Headline\tSave time with Copilot\t34\tCopilot helps you\t22
      Fixed:   Headline\tSave time with Copilot\t22\tCopilot helps you\t17
    """
    lines = text.split('\n')
    if not any('\t' in line for line in lines):
        return text

    fixed_lines = []
    chars_col_indices = []  # Column positions where "Chars" appears

    for line in lines:
        if '\t' not in line:
            fixed_lines.append(line)
            continue

        cells = line.split('\t')
        lower_cells = [c.strip().lower() for c in cells]

        # Check if this is a header row containing "Chars"
        if any(c in ('chars', 'char', 'count', 'char count', 'characters') for c in lower_cells):
            # Record the column indices where "Chars" appears
            chars_col_indices = [
                i for i, c in enumerate(lower_cells)
                if c in ('chars', 'char', 'count', 'char count', 'characters')
            ]
            fixed_lines.append(line)
            continue

        # If we haven't found a "Chars" header yet, skip
        if not chars_col_indices:
            fixed_lines.append(line)
            continue

        # This is a data row — fix the counts at "Chars" column positions
        new_cells = list(cells)
        for chars_idx in chars_col_indices:
            text_idx = chars_idx - 1  # Text is in the column before "Chars"
            if text_idx < 0 or chars_idx >= len(cells):
                continue

            count_cell = cells[chars_idx].strip()
            text_cell = cells[text_idx].strip()

            # Extract number from plain digits or bracketed format [75]
            bracket_match = re.match(r'^\[?(\d{1,4})\]?$', count_cell)
            if not count_cell or not bracket_match:
                continue

            # Skip if text cell is empty
            if not text_cell:
                continue

            has_brackets = count_cell.startswith('[') and count_cell.endswith(']')
            actual_count = count_chars(text_cell)
            reported_count = int(bracket_match.group(1))

            if actual_count != reported_count:
                logger.debug(
                    f"Tab Chars fix: '{text_cell[:50]}...' "
                    f"reported={reported_count}, actual={actual_count}"
                )
            # Preserve bracket format if original used brackets
            new_cells[chars_idx] = f"[{actual_count}]" if has_brackets else str(actual_count)

        fixed_lines.append('\t'.join(new_cells))

    return '\n'.join(fixed_lines)


def _fix_table_row_counts(text: str) -> str:
    """
    Fix character counts in pipe-delimited markdown tables by finding "Chars" headers.

    Approach:
      1. Find the header row containing "Chars" column(s)
      2. Record which column indices have "Chars"
      3. For each data row, the text is in the column before "Chars"
         and the count to fix is in the "Chars" column

    Example:
      | Dimension | Variant A | Chars | Variant B | Chars |
      |-----------|-----------|-------|-----------|-------|
      | Headline  | Save hours with Copilot | 99 | Try Copilot today | 88 |
    """
    lines = text.split('\n')
    if not any('|' in line for line in lines):
        return text

    fixed_lines = []
    chars_col_indices = []  # Column positions where "Chars" appears

    for line in lines:
        if '|' not in line:
            fixed_lines.append(line)
            continue

        # Split table row into cells
        cells = line.split('|')

        # Skip separator rows (e.g., |---|---|---|)
        stripped_cells = [c.strip() for c in cells]
        if all(re.match(r'^[-:]*$', c) for c in stripped_cells):
            fixed_lines.append(line)
            continue

        # Check if this is a header row containing "Chars"
        lower_cells = [c.strip().lower() for c in cells]
        if any(c in ('chars', 'char', 'count', 'char count', 'characters') for c in lower_cells):
            chars_col_indices = [
                i for i, c in enumerate(lower_cells)
                if c in ('chars', 'char', 'count', 'char count', 'characters')
            ]
            fixed_lines.append(line)
            continue

        # If we haven't found a "Chars" header yet, skip
        if not chars_col_indices:
            fixed_lines.append(line)
            continue

        # This is a data row — fix the counts at "Chars" column positions
        new_cells = list(cells)
        for chars_idx in chars_col_indices:
            text_idx = chars_idx - 1  # Text is in the column before "Chars"
            if text_idx < 0 or chars_idx >= len(cells):
                continue

            count_cell = cells[chars_idx].strip()
            text_cell = cells[text_idx].strip()

            # Extract number from plain digits or bracketed format [75]
            bracket_match = re.match(r'^\[?(\d{1,4})\]?$', count_cell)
            if not count_cell or not bracket_match:
                continue

            # Skip if text cell is empty or a separator
            if not text_cell or re.match(r'^-+$', text_cell):
                continue

            has_brackets = count_cell.startswith('[') and count_cell.endswith(']')
            actual_count = count_chars(text_cell)
            reported_count = int(bracket_match.group(1))

            if actual_count != reported_count:
                logger.debug(
                    f"Pipe Chars fix: '{text_cell[:50]}...' "
                    f"reported={reported_count}, actual={actual_count}"
                )
            # Preserve bracket format if original used brackets
            new_cells[chars_idx] = f" [{actual_count}] " if has_brackets else f" {actual_count} "

        fixed_lines.append('|'.join(new_cells))

    return '\n'.join(fixed_lines)


def _fix_zone_label_trailing_counts(text: str) -> str:
    """
    Fix character counts on lines that end with a number after text content.

    Detects pattern: <LABEL> <copy text> <number>
    where LABEL is an ALL-CAPS or Title-Case zone identifier.

    Examples:
      PRIMARY TITLE Scale decisions past the human bottleneck 56
      H3 HEADING You can't scale what still needs a human 42
      Callout Every handoff costs you a day of cycle time 46
    """
    lines = text.split('\n')
    fixed_lines = []

    # Pattern: line ends with whitespace + 1-4 digit number
    trailing_number_pattern = re.compile(r'^(.+?)\s+(\d{1,4})\s*$')

    # Zone label pattern: starts with uppercase words (the label),
    # followed by the actual copy text
    # This is intentionally broad — catches any ALL-CAPS or mixed-case label prefix
    label_pattern = re.compile(
        r'^([A-Z][A-Z0-9 ]*(?:[A-Z]|\d))\s+(.+)$'
    )

    for line in lines:
        match = trailing_number_pattern.match(line)
        if not match:
            fixed_lines.append(line)
            continue

        # Skip tab-separated lines — already handled by _fix_tab_separated_counts
        if '\t' in line:
            fixed_lines.append(line)
            continue

        content_before_number = match.group(1)
        reported_count = int(match.group(2))

        # Try to identify the zone label vs the copy text
        label_match = label_pattern.match(content_before_number)

        if label_match:
            label = label_match.group(1)
            copy_text = label_match.group(2).strip()

            # Validate: label should be short-ish (<60 chars) and mostly uppercase
            # Copy text should have actual content
            if len(label) < 60 and len(copy_text) > 5:
                actual_count = count_chars(copy_text)

                # Plausibility check — reported count should be in the ballpark
                if _is_plausible_char_count(actual_count, reported_count):
                    if actual_count != reported_count:
                        logger.debug(
                            f"Zone label fix: label='{label}', "
                            f"copy='{copy_text[:40]}...', "
                            f"reported={reported_count}, actual={actual_count}"
                        )
                    fixed_lines.append(f"{content_before_number} {actual_count}")
                    continue

        # Fallback: if no label detected but line still ends with a number,
        # check if it could be a count for the entire content
        # (e.g., inline text followed by count with no explicit label)
        # Only apply if the content is substantial (>15 chars)
        if len(content_before_number.strip()) > 15:
            actual_count = count_chars(content_before_number)
            if _is_plausible_char_count(actual_count, reported_count):
                if actual_count != reported_count:
                    logger.debug(
                        f"Trailing count fix: '{content_before_number[:50]}...', "
                        f"reported={reported_count}, actual={actual_count}"
                    )
                fixed_lines.append(f"{content_before_number} {actual_count}")
                continue

        fixed_lines.append(line)

    return '\n'.join(fixed_lines)


def _fix_parenthetical_char_counts(text: str) -> str:
    """
    Fix character counts in parenthetical annotations.

    Detects patterns:
      "copy text here" (85 chars)
      "copy text here" (85)
      copy text here (85 chars)
    """
    # Pattern: quoted text followed by (number) or (number chars)
    def fix_quoted(match):
        copy_text = match.group(1)
        actual = count_chars(copy_text)
        suffix = match.group(3) or ""  # "chars" or empty
        return f'"{copy_text}" ({actual}{suffix})'

    # "text" (85 chars) or "text" (85)
    text = re.sub(
        r'"([^"]+)"\s*\((\d{1,4})(\s*chars?)?\)',
        fix_quoted,
        text
    )

    return text


def _fix_bracket_char_counts(text: str) -> str:
    """
    Fix character counts in bracket annotations.

    Detects pattern: copy text [85] at end of line or before next element.
    Only triggers when bracket contains just a number (not ranges like [55-70]).
    Skips lines that are part of tab-separated or pipe-delimited tables
    (already handled by _fix_tab_separated_counts and _fix_table_row_counts).
    """
    # Pattern: substantial text followed by [number]
    def fix_bracket(match):
        before = match.group(1)
        copy_text = before.strip()
        actual = count_chars(copy_text)
        return f"{before} [{actual}]"

    # Process line by line, skip table rows (tab-separated or pipe-delimited)
    lines = text.split('\n')
    fixed_lines = []
    for line in lines:
        if '\t' in line or '|' in line:
            fixed_lines.append(line)
        else:
            fixed_lines.append(re.sub(
                r'([^[\]\n]{15,}?)\s*\[(\d{1,4})\]',
                fix_bracket,
                line
            ))
    return '\n'.join(fixed_lines)


def _fix_dash_char_annotation(text: str) -> str:
    """
    Fix character counts in dash-separated annotations.

    Detects pattern: copy text — 85 chars  OR  copy text - 85 chars
    Skips table rows (lines containing |) to avoid corrupting char spec columns.
    """
    def fix_dash(match):
        copy_text = match.group(1).strip()
        dash = match.group(2)
        actual = count_chars(copy_text)
        return f"{match.group(1)}{dash} {actual} chars"

    # Process line by line, skip table rows
    lines = text.split('\n')
    fixed_lines = []
    for line in lines:
        if '|' in line:
            fixed_lines.append(line)
        else:
            fixed_lines.append(re.sub(
                r'([^—\-\n]{15,}?)([-—–]\s*)\d{1,4}\s*chars',
                fix_dash,
                line
            ))
    return '\n'.join(fixed_lines)


def _fix_heading_bracket_counts(text: str) -> str:
    """
    Fix character counts in subheading bracket annotations.

    Detects pattern where a short ALL-CAPS heading has a bracketed character count
    that refers to the content BELOW the heading (until the next heading or end).

    Examples:
      AT A GLANCE [189]
      Content text that should be 189 characters long goes here...

      HEADLINE [45]
      Short headline text here

    The [number] is the character count for the body content following the heading.
    """
    # Pattern: short ALL-CAPS heading (with optional spaces/numbers) followed by [number]
    heading_pattern = re.compile(
        r'^([A-Z][A-Z0-9 /&\-]{1,50})\s*\[(\d{1,4})\]\s*$'
    )

    lines = text.split('\n')
    heading_indices = []

    # First pass: identify all heading lines with bracket counts
    for i, line in enumerate(lines):
        match = heading_pattern.match(line.strip())
        if match:
            heading_indices.append(i)

    if not heading_indices:
        return text

    # Second pass: for each heading, collect content until next heading or end
    fixed_lines = list(lines)
    for idx, heading_line_idx in enumerate(heading_indices):
        line = lines[heading_line_idx]
        match = heading_pattern.match(line.strip())
        if not match:
            continue

        heading_label = match.group(1).strip()
        reported_count = int(match.group(2))

        # Determine content range: from next line to (next heading - 1) or end
        content_start = heading_line_idx + 1
        if idx + 1 < len(heading_indices):
            content_end = heading_indices[idx + 1]
        else:
            content_end = len(lines)

        # Collect content lines (skip empty lines at start/end)
        content_lines = lines[content_start:content_end]
        # Join and strip leading/trailing whitespace
        content_text = '\n'.join(content_lines).strip()

        if not content_text:
            continue

        actual_count = count_chars(content_text)

        # Plausibility check
        if not _is_plausible_char_count(actual_count, reported_count):
            continue

        if actual_count != reported_count:
            logger.debug(
                f"Heading bracket fix: heading='{heading_label}', "
                f"reported={reported_count}, actual={actual_count}"
            )
        # Replace the count in the heading line
        original_line = lines[heading_line_idx]
        fixed_line = re.sub(
            r'\[\d{1,4}\]',
            f'[{actual_count}]',
            original_line,
            count=1
        )
        fixed_lines[heading_line_idx] = fixed_line

    return '\n'.join(fixed_lines)


def _is_plausible_char_count(actual: int, reported: int) -> bool:
    """
    Check if a reported number is plausibly a character count for the given text.

    Heuristic: the reported count should be within a reasonable range of the actual.
    LLMs typically hallucinate counts that are off by 5-30%, rarely more than 2x.

    Also ensures the number is in a range that makes sense for character counting
    (not something like 2024 which is likely a year, or 1 which is likely a list number).
    """
    if reported < 10 or actual < 5:
        return False

    # Reject numbers that look like years (2020-2030)
    if 2020 <= reported <= 2035:
        return False

    # The reported count should be within 2.5x of actual in either direction
    if actual == 0:
        return False

    ratio = max(reported, actual) / max(min(reported, actual), 1)
    return ratio < 2.5


# ---------------------------------------------------------------------------
# Character limit validation & retry logic
# ---------------------------------------------------------------------------

def extract_char_limits(query: str) -> dict:
    """
    Extract character limits from the user's query text.

    Parses patterns like:
      - "Headline (30-50 chars)"
      - "Body: 100–150 characters"
      - "CTA [15-25 char max]"
      - "Tagline/Headline [25 char max]"
      - "Title 30-50 chars"

    Returns:
        Dict mapping dimension names (lowercased) to (min_chars, max_chars) tuples.
        If only a max is specified, min defaults to 0.
        If only a single number with "max", returns (0, number).
    """
    limits = {}

    # Pattern 1: "DimensionName (min-max chars)" or "DimensionName (min–max characters)"
    # Also: "DimensionName: min-max chars"
    range_patterns = [
        # "Headline (30-50 chars)" or "Headline: 30-50 chars"
        re.compile(
            r'([A-Za-z][A-Za-z /]+?)\s*[\(:\[]*\s*(\d+)\s*[-–]\s*(\d+)\s*(?:chars?|characters?)[\)\]]*',
            re.IGNORECASE
        ),
        # "Headline 30-50 chars" (no delimiter)
        re.compile(
            r'([A-Za-z][A-Za-z /]+?)\s+(\d+)\s*[-–]\s*(\d+)\s*(?:chars?|characters?)',
            re.IGNORECASE
        ),
    ]

    for pattern in range_patterns:
        for match in pattern.finditer(query):
            dimension = match.group(1).strip().lower()
            min_chars = int(match.group(2))
            max_chars = int(match.group(3))
            # Ensure min <= max
            if min_chars > max_chars:
                min_chars, max_chars = max_chars, min_chars
            limits[dimension] = (min_chars, max_chars)

    # Pattern 2: "DimensionName [25 char max]" or "DimensionName (50 characters max)"
    max_only_pattern = re.compile(
        r'([A-Za-z][A-Za-z /]+?)\s*[\(:\[]\s*(\d+)\s*(?:chars?|characters?)\s*max[\)\]]*',
        re.IGNORECASE
    )
    for match in max_only_pattern.finditer(query):
        dimension = match.group(1).strip().lower()
        if dimension not in limits:  # Don't overwrite range patterns
            max_chars = int(match.group(2))
            limits[dimension] = (0, max_chars)

    # Pattern 3: "DimensionName (max 25 chars)" or "DimensionName [max 50 characters]"
    max_prefix_pattern = re.compile(
        r'([A-Za-z][A-Za-z /]+?)\s*[\(:\[]\s*max\s+(\d+)\s*(?:chars?|characters?)[\)\]]*',
        re.IGNORECASE
    )
    for match in max_prefix_pattern.finditer(query):
        dimension = match.group(1).strip().lower()
        if dimension not in limits:
            max_chars = int(match.group(2))
            limits[dimension] = (0, max_chars)

    return limits


def validate_char_limits(fixed_response: str, limits: dict) -> list:
    """
    Validate that character counts in the fixed response are within specified limits.

    Parses the response table to extract dimension → actual_count mappings,
    then checks each against the limits dict.

    Args:
        fixed_response: Response text after fix_char_counts_in_response().
        limits: Dict from extract_char_limits() mapping dimension → (min, max).

    Returns:
        List of dicts for FAILING items:
        [{"dimension": "headline", "text": "...", "actual": 65, "min": 30, "max": 50}, ...]
        Empty list if all items pass.
    """
    if not limits:
        return []

    failures = []

    # Extract dimension → (text, count) pairs from the response
    items = _extract_response_items(fixed_response)

    for dimension_lower, entries in items.items():
        # Match dimension against limits (fuzzy: check if limit key is contained in dimension or vice versa)
        matched_limit = None
        for limit_key, (min_c, max_c) in limits.items():
            if limit_key in dimension_lower or dimension_lower in limit_key:
                matched_limit = (min_c, max_c)
                break

        if not matched_limit:
            continue

        min_c, max_c = matched_limit
        for text, actual_count in entries:
            if max_c > 0 and actual_count > max_c:
                failures.append({
                    "dimension": dimension_lower,
                    "text": text,
                    "actual": actual_count,
                    "min": min_c,
                    "max": max_c,
                    "issue": "over"
                })
            elif min_c > 0 and actual_count < min_c:
                failures.append({
                    "dimension": dimension_lower,
                    "text": text,
                    "actual": actual_count,
                    "min": min_c,
                    "max": max_c,
                    "issue": "under"
                })

    return failures


def _extract_response_items(text: str) -> dict:
    """
    Extract dimension → [(text, char_count), ...] from the response.

    Handles tab-separated, pipe-delimited, and HTML table formats.
    Returns a dict with lowercased dimension names as keys.
    """
    items = {}

    # Try tab-separated first
    lines = text.split('\n')
    tab_lines = [l for l in lines if '\t' in l]

    if tab_lines:
        chars_col_indices = []
        header_cells = []

        for line in tab_lines:
            cells = line.split('\t')
            lower_cells = [c.strip().lower() for c in cells]

            if any(c in ('chars', 'char', 'count', 'char count', 'characters') for c in lower_cells):
                chars_col_indices = [
                    i for i, c in enumerate(lower_cells)
                    if c in ('chars', 'char', 'count', 'char count', 'characters')
                ]
                header_cells = cells
                continue

            if not chars_col_indices:
                continue

            # Data row — extract dimension, text, count
            dimension = cells[0].strip().lower() if cells else ""
            if not dimension:
                continue

            for chars_idx in chars_col_indices:
                text_idx = chars_idx - 1
                if text_idx < 0 or chars_idx >= len(cells):
                    continue
                text_cell = cells[text_idx].strip()
                count_cell = cells[chars_idx].strip()
                if text_cell and count_cell and re.match(r'^\d+$', count_cell):
                    items.setdefault(dimension, []).append((text_cell, int(count_cell)))

        if items:
            return items

    # Try pipe-delimited
    pipe_lines = [l for l in lines if '|' in l]
    if pipe_lines:
        chars_col_indices = []
        for line in pipe_lines:
            cells = line.split('|')
            stripped = [c.strip() for c in cells]
            if all(re.match(r'^[-:]*$', c) for c in stripped):
                continue

            lower_cells = [c.strip().lower() for c in cells]
            if any(c in ('chars', 'char', 'count', 'char count', 'characters') for c in lower_cells):
                chars_col_indices = [
                    i for i, c in enumerate(lower_cells)
                    if c in ('chars', 'char', 'count', 'char count', 'characters')
                ]
                continue

            if not chars_col_indices:
                continue

            dimension = cells[1].strip().lower() if len(cells) > 1 else ""
            if not dimension:
                continue

            for chars_idx in chars_col_indices:
                text_idx = chars_idx - 1
                if text_idx < 0 or chars_idx >= len(cells):
                    continue
                text_cell = cells[text_idx].strip()
                count_cell = cells[chars_idx].strip()
                if text_cell and count_cell and re.match(r'^\d+$', count_cell):
                    items.setdefault(dimension, []).append((text_cell, int(count_cell)))

        if items:
            return items

    # Try HTML tables
    if '<th' in text and '<td' in text:
        header_pattern = re.compile(r'<th[^>]*>(.*?)</th>', re.DOTALL)
        row_pattern = re.compile(r'<tr[^>]*>(.*?)</tr>', re.DOTALL)
        td_pattern = re.compile(r'<td[^>]*>(.*?)</td>', re.DOTALL)

        headers = [_strip_html_entities(h.group(1)).strip().lower() for h in header_pattern.finditer(text)]
        chars_col_indices = [
            i for i, h in enumerate(headers)
            if h in ('chars', 'char', 'count', 'char count', 'characters')
        ]

        if chars_col_indices:
            for row_match in row_pattern.finditer(text):
                row_html = row_match.group(0)
                if '<th' in row_html:
                    continue
                cells = list(td_pattern.finditer(row_html))
                if not cells:
                    continue

                dimension = _strip_html_entities(cells[0].group(1)).strip().lower() if cells else ""
                if not dimension:
                    continue

                for chars_idx in chars_col_indices:
                    text_idx = chars_idx - 1
                    if text_idx < 0 or chars_idx >= len(cells):
                        continue
                    text_cell = _strip_html_entities(cells[text_idx].group(1)).strip()
                    count_cell = _strip_html_entities(cells[chars_idx].group(1)).strip()
                    if text_cell and count_cell and re.match(r'^\d+$', count_cell):
                        items.setdefault(dimension, []).append((text_cell, int(count_cell)))

    # Try heading-bracket pattern: HEADING [count] followed by content
    if not items:
        heading_pattern = re.compile(
            r'^([A-Z][A-Z0-9 /&\-]{1,50})\s*\[(\d{1,4})\]\s*$'
        )
        lines = text.split('\n')
        heading_indices = []
        for i, line in enumerate(lines):
            match = heading_pattern.match(line.strip())
            if match:
                heading_indices.append(i)

        for idx, heading_line_idx in enumerate(heading_indices):
            line = lines[heading_line_idx]
            match = heading_pattern.match(line.strip())
            if not match:
                continue
            heading_label = match.group(1).strip().lower()
            reported_count = int(match.group(2))
            content_start = heading_line_idx + 1
            if idx + 1 < len(heading_indices):
                content_end = heading_indices[idx + 1]
            else:
                content_end = len(lines)
            content_text = '\n'.join(lines[content_start:content_end]).strip()
            if content_text:
                actual_count = count_chars(content_text)
                items.setdefault(heading_label, []).append((content_text, actual_count))

    return items


def build_char_limit_retry_prompt(original_query: str, failures: list, original_response: str) -> str:
    """
    Build a targeted retry prompt asking the LLM to regenerate ONLY the items
    that failed character limit validation.

    Args:
        original_query: The user's original query (for context).
        failures: List of failure dicts from validate_char_limits().
        original_response: The full response (for context on format/structure).

    Returns:
        A prompt string to send to the LLM for targeted regeneration.
    """
    # Group failures by dimension
    failure_details = []
    for f in failures:
        direction = "exceeds maximum" if f["issue"] == "over" else "below minimum"
        limit_str = f"{f['min']}-{f['max']}" if f["min"] > 0 else f"max {f['max']}"
        failure_details.append(
            f"- **{f['dimension'].title()}**: \"{f['text'][:80]}{'...' if len(f['text']) > 80 else ''}\" "
            f"is {f['actual']} chars ({direction} of {limit_str} chars limit)"
        )

    failures_text = "\n".join(failure_details)

    prompt = f"""The following content items do NOT meet their character limits. 
Please regenerate ONLY the items listed below to fit within their specified character limits.
Keep the same tone, message, and intent — just adjust the length.

**Items that need regeneration:**
{failures_text}

**Original query for context:**
{original_query}

**Important:**
- Return ONLY the regenerated items in the same table format as the original response.
- Maintain the same columns and structure.
- Do NOT change items that are already within limits.
- Ensure each regenerated item fits within its character limit.
- Include the Chars column with the character count for each item.

**Original response for reference:**
{original_response}
"""
    return prompt


def merge_retry_response(original: str, retry: str, failures: list) -> str:
    """
    Merge the retry response back into the original response.

    For each failing dimension, replace the original row(s) with the retried row(s).
    If the retry response can't be parsed or merged cleanly, returns the retry
    response as a full replacement.

    Args:
        original: The original (fixed) response.
        retry: The LLM's retry response (may contain only the regenerated items).
        failures: List of failure dicts identifying which dimensions failed.

    Returns:
        Merged response with failing items replaced by retried versions.
    """
    failed_dimensions = set(f["dimension"] for f in failures)

    # Try to extract retry items
    retry_items = _extract_response_items(retry)

    if not retry_items:
        # If we can't parse the retry, use it as full replacement if it looks valid
        # (has table structure similar to original)
        if ('\t' in retry and '\t' in original) or ('|' in retry and '|' in original):
            return retry
        return original

    # Determine format and merge line by line
    lines = original.split('\n')

    # Detect format
    if any('\t' in l for l in lines):
        return _merge_tab_response(lines, retry, failed_dimensions)
    elif any('|' in l for l in lines):
        return _merge_pipe_response(lines, retry, failed_dimensions)
    else:
        # For HTML or unrecognized formats, return retry as replacement
        return retry if retry_items else original


def _merge_tab_response(original_lines: list, retry: str, failed_dimensions: set) -> str:
    """Merge retry into tab-separated original, replacing rows for failed dimensions."""
    retry_lines = retry.split('\n')

    # Build a lookup: dimension → retry data line
    retry_lookup = {}
    for line in retry_lines:
        if '\t' not in line:
            continue
        cells = line.split('\t')
        lower_cells = [c.strip().lower() for c in cells]
        # Skip header rows
        if any(c in ('chars', 'char', 'count', 'char count', 'characters') for c in lower_cells):
            continue
        dimension = cells[0].strip().lower()
        if dimension in failed_dimensions:
            retry_lookup[dimension] = line

    if not retry_lookup:
        return '\n'.join(original_lines)

    # Replace matching rows in original
    result = []
    for line in original_lines:
        if '\t' not in line:
            result.append(line)
            continue
        cells = line.split('\t')
        dimension = cells[0].strip().lower()
        if dimension in retry_lookup:
            result.append(retry_lookup[dimension])
        else:
            result.append(line)

    return '\n'.join(result)


def _merge_pipe_response(original_lines: list, retry: str, failed_dimensions: set) -> str:
    """Merge retry into pipe-delimited original, replacing rows for failed dimensions."""
    retry_lines = retry.split('\n')

    retry_lookup = {}
    for line in retry_lines:
        if '|' not in line:
            continue
        cells = line.split('|')
        stripped = [c.strip() for c in cells]
        if all(re.match(r'^[-:]*$', c) for c in stripped):
            continue
        lower_cells = [c.strip().lower() for c in cells]
        if any(c in ('chars', 'char', 'count', 'char count', 'characters') for c in lower_cells):
            continue
        # First content cell (skip empty from leading |)
        dimension = cells[1].strip().lower() if len(cells) > 1 else ""
        if dimension in failed_dimensions:
            retry_lookup[dimension] = line

    if not retry_lookup:
        return '\n'.join(original_lines)

    result = []
    for line in original_lines:
        if '|' not in line:
            result.append(line)
            continue
        cells = line.split('|')
        dimension = cells[1].strip().lower() if len(cells) > 1 else ""
        if dimension in retry_lookup:
            result.append(retry_lookup[dimension])
        else:
            result.append(line)

    return '\n'.join(result)
