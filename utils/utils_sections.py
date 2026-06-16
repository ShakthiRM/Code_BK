"""
Tab assembly utilities: split a formatted reply into named tabs and build the
per-response, contract-shaped ``tabs[]`` strip.

Config-driven (mirrors utils_slide_render). Each task decides its tab strip purely
through the ``SectionConfig`` (TabConfig) column in PromptTable - a JSON array of
ordered, self-describing tab specs. Nothing task-specific is hardcoded here, so
tabs / labels / kinds can be added, removed, reordered or renamed by editing
PromptTable rows only - no redeploy.

A TabConfig is an ordered list. Array position IS the tab order. Each spec:

    {
      "id": "output",                                  # stable tab id (frontend keys on this)
      "label": "Output",                               # editable UI label
      "kind": "html",                                  # reply | html | template | form
      "source": "section",                             # where content comes from (doc only)
      # source: "section" (kind html) - sliced out of the reply by anchors:
      "start": { "heading_contains": "paper copy" },     # or {"heading_level": "h2"}
      "end":   { "heading_contains": "slide-ready copy" }, # or null (to end of reply)
      "include_start_heading": true,
      "require_end": true,                             # skip section if end anchor missing
      # source "slide_render" (kind template):
      "orientation": "landscape",                      # landscape | portrait
      "showDownloadPdf": true
    }

kind -> body source:
  - reply    : no content; frontend uses the sibling ``reply`` (Insights tab).
  - html     : ``content`` sliced from the reply by start/end heading anchors.
  - template : ``content`` from ``slide_renders[orientation]`` (rendered preview).
  - form     : ``formValues`` from the submitted Brief (``form_values``).

Behaviour is content-driven & fail-safe: a configured tab is emitted only when
its content exists. A follow-up that only rewrote "Audience perspective" yields
just that html tab; a reply with nothing recognisable falls back to a default
Insights (+ Brief) strip so the reply is always viewable.

Latency: parsing (BeautifulSoup) is cheap, in-process, and involves no network
or LLM calls, so this never adds an external round trip.
"""

import json
import logging

from bs4 import BeautifulSoup, Tag

_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}


def _parse_config(section_config):
    """Normalise SectionConfig (JSON string or already-parsed list) to a list."""
    if not section_config:
        return None
    if isinstance(section_config, list):
        cfg = section_config
    elif isinstance(section_config, str):
        try:
            cfg = json.loads(section_config)
        except (ValueError, TypeError) as e:
            logging.warning(f"[sections] Could not parse SectionConfig JSON: {e}")
            return None
    else:
        return None
    return cfg if isinstance(cfg, list) and cfg else None


def _matches(node, anchor):
    """True when ``node`` satisfies an anchor (heading text-contains or level)."""
    if not anchor:
        return False
    name = getattr(node, "name", None)
    if "heading_contains" in anchor:
        if name not in _HEADINGS:
            return False
        needle = str(anchor["heading_contains"]).strip().lower()
        return needle in node.get_text(" ", strip=True).lower()
    if "heading_level" in anchor:
        return name == anchor["heading_level"]
    return False


def _find_anchor(headings, anchor, after_node=None):
    """First heading matching ``anchor`` (optionally only those after a node)."""
    seen = after_node is None
    for h in headings:
        if not seen:
            if h is after_node:
                seen = True
            continue
        if _matches(h, anchor):
            return h
    return None


def _slice_between(start, end, include_start):
    """
    Serialise the nodes from ``start`` up to (excluding) ``end``.

    Walks forward sibling-by-sibling at the start node's level, which matches how
    the reply lays section headings out as siblings of one shared container.
    """
    parts = []
    node = start if include_start else start.next_sibling
    while node is not None:
        if node is end:
            break
        if isinstance(node, Tag):
            parts.append(str(node))
        else:
            text = str(node)
            if text.strip():
                parts.append(text)
        node = node.next_sibling
    return "".join(parts).strip()


def build_sections(reply_html, tab_config):
    """
    Extract the HTML for each ``source: "section"`` (kind ``html``) tab.

    Only specs carrying a ``start`` anchor are processed; template/form/reply
    tabs have no anchors and are assembled later in :func:`build_tabs`.

    Args:
        reply_html (str): Formatted reply HTML.
        tab_config (str | list | None): PromptTable SectionConfig/TabConfig.

    Returns:
        list[dict]: ``[{"key": <tab id>, "content": <html>}, ...]`` for every
        section whose anchors matched (content-driven). Empty list when disabled
        or nothing matched. This is what gets stored in ``response_Section``.
    """
    cfg = _parse_config(tab_config)
    if not cfg or not isinstance(reply_html, str) or not reply_html.strip():
        return []

    try:
        soup = BeautifulSoup(reply_html, "html.parser")
    except Exception as e:  # pragma: no cover - defensive
        logging.warning(f"[sections] Could not parse reply HTML: {e}")
        return []

    headings = soup.find_all(list(_HEADINGS))
    if not headings:
        return []

    sections = []
    for spec in cfg:
        if not isinstance(spec, dict) or not spec.get("start"):
            continue
        tab_id = spec.get("id") or spec.get("key")
        if not tab_id:
            continue
        start = _find_anchor(headings, spec.get("start"))
        if start is None:
            continue

        end_anchor = spec.get("end")
        end = _find_anchor(headings, end_anchor, after_node=start) if end_anchor else None
        if end_anchor and end is None and spec.get("require_end"):
            # Closing anchor required but absent -> not a complete section.
            continue

        content = _slice_between(start, end, spec.get("include_start_heading", True))
        if not content:
            continue

        sections.append({"key": tab_id, "content": content})

    return sections


def prepend_preamble_to_first_section(section_list, section_config, preamble):
    """
    Place one-off intro copy (the ResponsePreamble) at the top of the section
    shown first.

    Section-config tasks (e.g. *Create White Paper*) display the section strip,
    not the plain reply, so the preamble must live inside the first displayed
    section to be visible. The target is the lowest-``order`` section that
    actually matched (is present in ``section_list``) and is visible - i.e. the
    one the user sees first (``order`` 1, or the first content tab when an
    earlier order is a hidden/anchorless tab such as Insights). Missing inputs
    are handled defensively. ``section_list`` is mutated in place and returned.

    Args:
        section_list (list[dict]): Output of :func:`build_sections`
            (``[{"key", "content"}, ...]``).
        section_config (str | list | None): PromptTable SectionConfig/TabConfig.
        preamble (str): Intro HTML/text to prepend.

    Returns:
        list[dict]: The same ``section_list`` (possibly mutated).
    """
    if not section_list or not preamble:
        return section_list
    cfg = _parse_config(section_config) or []
    order_by_id, visible_by_id = {}, {}
    for idx, spec in enumerate(cfg):
        if not isinstance(spec, dict):
            continue
        sid = spec.get("id") or spec.get("key")
        if not sid:
            continue
        # Mirror build_tabs ordering: explicit ``order`` else config position,
        # so the preamble targets the same section the frontend shows first.
        order_by_id[sid] = spec.get("order", idx + 1)
        visible_by_id[sid] = spec.get("is_visible", True) is not False

    matched = [s for s in section_list if isinstance(s, dict) and s.get("key")]
    if not matched:
        return section_list
    # Prefer visible sections; fall back to all matched if none are visible.
    pool = [s for s in matched if visible_by_id.get(s["key"], True)] or matched
    target = min(pool, key=lambda s: order_by_id.get(s["key"], float("inf")))
    target["content"] = preamble + (target.get("content") or "")
    logging.info("[sections] preamble prepended to first section %r", target.get("key"))
    return section_list


def _section_contents_map(section_items):
    """Normalise stored/fresh section items to a ``{id: content}`` map."""
    if not section_items:
        return {}
    if isinstance(section_items, str):
        try:
            section_items = json.loads(section_items)
        except (ValueError, TypeError) as e:
            logging.warning(f"[tabs] Could not parse response_Section JSON: {e}")
            return {}
    if isinstance(section_items, dict):
        return {k: v for k, v in section_items.items() if v}
    out = {}
    if isinstance(section_items, list):
        for s in section_items:
            if isinstance(s, dict) and s.get("key") and s.get("content"):
                out[s["key"]] = s["content"]
    return out


def _default_tabs(reply_present, form_values):
    """Fallback tab strip when no TabConfig matched: Insights (+ Brief)."""
    tabs = []
    if reply_present:
        tabs.append({"id": "insights", "label": "Insights", "kind": "reply",
                     "order": 1, "is_visible": True})
    if form_values:
        tabs.append({"id": "brief", "label": "Brief", "kind": "form",
                     "formValues": form_values, "order": 2, "is_visible": True})
    return tabs


def build_tabs(tab_config, section_items=None, slide_renders=None,
               form_values=None, reply_present=True):
    """
    Assemble the per-response, contract-shaped ``tabs[]`` array.

    Ordered by each spec's ``order`` (falling back to config position). Every
    emitted item carries ``order`` and ``is_visible`` plus the fields the API
    contract defines for its ``kind``:

      - ``reply``    -> {id, label, kind, order, is_visible}        (body = sibling reply)
      - ``html``     -> {id, label, kind, content, order, is_visible}
      - ``template`` -> {id, label, kind, content, orientation, showDownloadPdf, order, is_visible}
      - ``form``     -> {id, label, kind, formValues, order, is_visible}

    Content-driven & fail-safe: a configured tab is skipped when its content is
    absent. If the config yields no tabs at all, a default Insights (+ Brief)
    strip is returned so the reply is always viewable.

    Args:
        tab_config (str | list | None): PromptTable SectionConfig/TabConfig.
        section_items (str | list | dict | None): Section HTML by id (fresh from
            :func:`build_sections` or the stored ``response_Section`` value).
        slide_renders (dict | None): ``{"landscape": html, "portrait": html}``.
        form_values (dict | None): Submitted Brief values; Brief tab skipped when falsy.
        reply_present (bool): Whether a sibling reply exists (for the reply tab).

    Returns:
        list[dict]: tabs[] ordered by ``order`` (at least one item when ``reply_present``).
    """
    cfg = _parse_config(tab_config)
    contents = _section_contents_map(section_items)
    sr = slide_renders or {}

    tabs = []
    if cfg:
        for idx, spec in enumerate(cfg):
            if not isinstance(spec, dict):
                continue
            tab_id = spec.get("id") or spec.get("key")
            kind = spec.get("kind")
            label = spec.get("label", "")
            if not tab_id or not kind:
                continue

            if kind == "html":
                content = contents.get(tab_id)
                if not content:
                    continue
                item = {"id": tab_id, "label": label, "kind": "html", "content": content}
            elif kind == "template":
                orientation = spec.get("orientation")
                content = sr.get(orientation) if orientation else None
                if not content:
                    continue
                item = {
                    "id": tab_id,
                    "label": label,
                    "kind": "template",
                    "content": content,
                    "orientation": orientation,
                    "showDownloadPdf": bool(spec.get("showDownloadPdf", False)),
                }
            elif kind == "form":
                if not form_values:
                    continue
                item = {"id": tab_id, "label": label, "kind": "form", "formValues": form_values}
            elif kind == "reply":
                if not reply_present:
                    continue
                item = {"id": tab_id, "label": label, "kind": "reply"}
            else:
                # unknown kind -> skip
                continue

            item["order"] = spec.get("order", idx + 1)
            item["is_visible"] = spec.get("is_visible", True)
            tabs.append(item)

    if not tabs:
        tabs = _default_tabs(reply_present, form_values)

    tabs.sort(key=lambda t: t.get("order", 0))
    return tabs
