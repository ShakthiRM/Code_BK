"""
Slide rendering utilities for white-paper style cards.

Pipeline (Path B - parse the model's "Slide-ready copy" table):

    reply HTML
      -> parse_slide_ready_table()  -> generic {"slides": [{label, zones}]}
      -> render_orientation(parsed, RenderConfig_<orientation>)  -> final HTML

All card-specific knowledge (HTML + CSS + how each slide/zone is laid out)
lives in the ``RenderConfig_<orientation>`` column of PromptTable, which is a
Jinja template. Nothing about a specific card is hardcoded here so new cards /
orientations are added by editing PromptTable rows only - no redeploy.

Latency: parsing (BeautifulSoup) and rendering (Jinja) are cheap, in-process,
and involve no network or LLM calls, so this never adds an external round trip.
"""

import logging

from bs4 import BeautifulSoup
from jinja2 import Environment, select_autoescape

# A single shared Jinja environment (compiled templates are cached internally),
# so we don't rebuild it on every request.
_JINJA_ENV = Environment(autoescape=select_autoescape(["html", "xml"]))

# Heading text that precedes the machine-readable slide table in the reply.
_SLIDE_TABLE_HEADING = "slide-ready copy"


def _find_slide_table(soup):
    """
    Locate the <table> that holds the "Slide-ready copy" segmentation.

    Strategy: find the heading whose text matches ``_SLIDE_TABLE_HEADING`` and
    return the first <table> after it. Falls back to the last table on the page.
    """
    for heading in soup.find_all(["h1", "h2", "h3", "h4"]):
        if heading.get_text(strip=True).lower() == _SLIDE_TABLE_HEADING:
            table = heading.find_next("table")
            if table is not None:
                return table

    tables = soup.find_all("table")
    return tables[-1] if tables else None


def parse_slide_ready_table(reply_html):
    """
    Parse the "Slide-ready copy" table into a generic, card-agnostic structure.

    Args:
        reply_html (str): The formatted reply HTML containing the slide table.

    Returns:
        dict | None: ``{"slides": [{"label": str, "zones": {zone: value}}]}``
        where ``value`` is a string, or a list of strings when a zone name
        repeats within the same slide. Returns ``None`` when no usable table
        is found (caller then leaves the orientation column NULL).
    """
    if not reply_html or not isinstance(reply_html, str):
        return None

    try:
        soup = BeautifulSoup(reply_html, "html.parser")
    except Exception as e:  # pragma: no cover - defensive
        logging.warning(f"[slide_render] Could not parse reply HTML: {e}")
        return None

    table = _find_slide_table(soup)
    if table is None:
        logging.info("[slide_render] No slide-ready table found in reply")
        return None

    # Ordered grouping of rows by their "Slide" label.
    grouped = {}
    order = []

    for tr in table.find_all("tr"):
        cells = tr.find_all(["td"])
        if len(cells) < 3:
            # Header row (th) or malformed row - skip.
            continue

        label = cells[0].get_text(" ", strip=True)
        zone = cells[1].get_text(" ", strip=True)
        content = cells[2].get_text(" ", strip=True)

        if not label or not zone:
            continue

        if label not in grouped:
            grouped[label] = {}
            order.append(label)

        zones = grouped[label]
        if zone in zones:
            # Repeated zone name -> collapse into a list.
            existing = zones[zone]
            if isinstance(existing, list):
                existing.append(content)
            else:
                zones[zone] = [existing, content]
        else:
            zones[zone] = content

    if not order:
        logging.info("[slide_render] Slide table found but contained no data rows")
        return None

    slides = [{"label": label, "zones": grouped[label]} for label in order]
    return {"slides": slides}


def render_orientation(parsed, render_config):
    """
    Render the parsed slides into final HTML using an orientation's RenderConfig.

    Args:
        parsed (dict): Output of :func:`parse_slide_ready_table`.
        render_config (str): Jinja template (HTML + CSS) from PromptTable's
            ``RenderConfig_<orientation>`` column.

    Returns:
        str | None: Self-contained rendered HTML, or ``None`` on any failure /
        empty config (so the orientation column is left NULL and the frontend
        falls back to the normal reply).
    """
    if not parsed or not render_config or not str(render_config).strip():
        return None

    try:
        template = _JINJA_ENV.from_string(render_config)
        html = template.render(slides=parsed.get("slides", []))
        return html if html and html.strip() else None
    except Exception as e:
        logging.warning(f"[slide_render] Failed to render orientation: {e}")
        return None


def build_slide_renders(reply_html, render_configs):
    """
    Build per-orientation rendered HTML for whichever orientations are enabled.

    An orientation is "enabled" purely by having a non-empty RenderConfig in
    PromptTable. The same parsed content is reused for every orientation; only
    the RenderConfig (size / layout / CSS) differs.

    Args:
        reply_html (str): Formatted reply HTML containing the slide table.
        render_configs (dict): ``{"landscape": <cfg or None>, "portrait": <cfg or None>}``.

    Returns:
        dict: ``{"landscape": <html or None>, "portrait": <html or None>}``.
    """
    result = {"landscape": None, "portrait": None}

    if not render_configs:
        return result

    # Only do the (cheap) parse once, and only if at least one orientation is on.
    # Restrict to real orientation keys so unrelated config (e.g. "preamble")
    # never gets treated as a render target.
    active = {
        k: render_configs.get(k)
        for k in result
        if render_configs.get(k) and str(render_configs.get(k)).strip()
    }
    if not active:
        return result

    parsed = parse_slide_ready_table(reply_html)
    if not parsed:
        return result

    for orientation, config in active.items():
        result[orientation] = render_orientation(parsed, config)

    return result
