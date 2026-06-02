import json
import logging
import os
from html import escape
from typing import Any, Callable, Dict, Iterable, Optional

from utils.utils_connections import get_sql_connection

db_schema = os.getenv("ama_db_schema", "staging")
PromptTable = os.getenv("PromptTable", "PromptTable_Staging")

PROMPT_SCHEMA_TABLES = (
    f"[dbo].[{PromptTable}]",
    f"[{db_schema}].[{PromptTable}]",
    PromptTable,
    f"{db_schema}.{PromptTable}",
)
PROMPT_TASK_COLUMNS = ("TileName", "TitleName", "Task")
PROMPT_SCHEMA_COLUMN = "PromptSchema"
AUDIENCE_SCORING_NOTE = "Use the audience scoring metrics below as the KPI framework for evaluation."

FORM_FIELD_OPTIONS_TABLE = f"[{db_schema}].FormFieldOptions"

_HARDCODED_LOOKUP_CONFIG = {
    "field_lookups": {
        "output format": {
            "table": FORM_FIELD_OPTIONS_TABLE,
            "category": "OutputFormat",
            "match_column": "ID",
            "fallback_match_column": "metric",
            "label_column": "metric",
            "description_column": "backend_desc",
            "mode": "field_value",
            "fuzzy_match": True,
        },
        "tone": {
            "table": FORM_FIELD_OPTIONS_TABLE,
            "category": "Tone",
            "match_column": "ID",
            "fallback_match_column": "metric",
            "label_column": "metric",
            "description_column": "backend_desc",
            "mode": "field_value",
            "fuzzy_match": True,
        },
        "structure": {
            "table": FORM_FIELD_OPTIONS_TABLE,
            "category": "Structure",
            "match_column": "ID",
            "fallback_match_column": "metric",
            "label_column": "metric",
            "description_column": "backend_desc",
            "mode": "field_value",
            "fuzzy_match": True,
        },
        "channel": {
            "table": FORM_FIELD_OPTIONS_TABLE,
            "category": "Channel",
            "match_column": "ID",
            "fallback_match_column": "metric",
            "label_column": "metric",
            "description_column": "backend_desc",
            "mode": "field_value",
            "fuzzy_match": True,
        },
        "business objective": {
            "table": FORM_FIELD_OPTIONS_TABLE,
            "category": "BusinessObjective",
            "match_column": "ID",
            "fallback_match_column": "metric",
            "label_column": "metric",
            "description_column": "backend_desc",
            "mode": "field_value",
            "fuzzy_match": True,
        },
    },
    "field_type_lookups": {
        "kpi_grid": {
            "table": FORM_FIELD_OPTIONS_TABLE,
            "category": "AudienceScoreMetric",
            "match_column": "ID",
            "fallback_match_column": "metric",
            "label_column": "metric",
            "description_column": "backend_desc",
            "item_key_candidates": ["id", "ID", "metric_id"],
            "fallback_key_candidates": ["name", "metric"],
            "mode": "selected_items",
        }
    },
}


def _load_lookup_config_from_env() -> Dict[str, Any]:
    """Load lookup config from the DEFAULT_LOOKUP_CONFIG env var.

    Expected env var value: a JSON string matching the structure of
    ``_HARDCODED_LOOKUP_CONFIG`` (keys: field_lookups, field_type_lookups,
    section_lookups, field_id_lookups — each mapping field names to dicts with
    category, match_column, label_column, etc.).

    If the env var is missing or contains invalid JSON, the hardcoded fallback
    ``_HARDCODED_LOOKUP_CONFIG`` is returned.  For entries that omit a
    ``table`` key, the runtime value of ``FORM_FIELD_OPTIONS_TABLE`` is
    injected automatically.
    """
    raw = os.getenv("DEFAULT_LOOKUP_CONFIG")
    if not raw:
        return _HARDCODED_LOOKUP_CONFIG

    try:
        config = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        logging.warning("Failed to parse DEFAULT_LOOKUP_CONFIG env var, using hardcoded fallback")
        return _HARDCODED_LOOKUP_CONFIG

    # Inject the runtime table name into all lookup entries
    for group in ("field_lookups", "field_type_lookups", "section_lookups", "field_id_lookups"):
        group_val = config.get(group, {})
        if not isinstance(group_val, dict):
            logging.warning("DEFAULT_LOOKUP_CONFIG group '%s' is not a dict, using hardcoded fallback", group)
            return _HARDCODED_LOOKUP_CONFIG
        for entry in group_val.values():
            if isinstance(entry, dict) and "table" not in entry:
                entry["table"] = FORM_FIELD_OPTIONS_TABLE

    return config


DEFAULT_LOOKUP_CONFIG = _load_lookup_config_from_env()


def normalize_key(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(
        str(value).strip().casefold().replace("_", " ").replace("-", " ").split()
    )


def _coerce_form_values(form_values: Any) -> Dict[str, Any]:
    if isinstance(form_values, str):
        if not form_values.strip():
            return {}
        try:
            parsed = json.loads(form_values)
        except json.JSONDecodeError as exc:
            raise ValueError("form_values must be valid JSON or a dictionary") from exc
    elif isinstance(form_values, dict):
        parsed = form_values
    else:
        raise ValueError("form_values must be a dictionary or JSON string")

    if isinstance(parsed, dict) and isinstance(parsed.get("values"), dict):
        return parsed["values"]

    if not isinstance(parsed, dict):
        raise ValueError("form_values must resolve to a dictionary of field values")

    return parsed


def _coerce_schema(schema_json: Any) -> Dict[str, Any]:
    if isinstance(schema_json, str):
        schema = json.loads(schema_json)
    else:
        schema = schema_json

    if isinstance(schema, list):
        schema = schema[0] if schema else {}

    if not isinstance(schema, dict):
        raise ValueError("Prompt schema must resolve to a JSON object")

    return schema


def normalize_lookup_config(lookup_config: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    lookup_config = lookup_config or {}
    normalized: Dict[str, Dict[str, Any]] = {}

    for group_name in (
        "field_id_lookups",
        "field_lookups",
        "section_lookups",
        "field_type_lookups",
    ):
        normalized[group_name] = {}

        for source in (
            DEFAULT_LOOKUP_CONFIG.get(group_name, {}),
            lookup_config.get(group_name, {}),
        ):
            for key, value in source.items():
                normalized[group_name][normalize_key(key)] = value

    return normalized


def is_html_fragment(value: Any) -> bool:
    if not isinstance(value, str):
        return False

    text = value.strip()
    return text.startswith("<") and text.endswith(">")


def format_value_for_html(value: Any, allow_html: bool = False) -> str:
    if value is None:
        return ""

    text = str(value).strip()
    if not text:
        return ""

    if allow_html and is_html_fragment(text):
        return text
    return escape(text)


def append_content(html_parts: list[str], value: Any, allow_html: bool = False, wrap_tag: str = "p") -> None:
    rendered = format_value_for_html(value, allow_html=allow_html)
    if not rendered:
        return

    if allow_html and is_html_fragment(str(value).strip()):
        html_parts.append(rendered)
    else:
        html_parts.append(f"<{wrap_tag}>{rendered}</{wrap_tag}>")


def append_list_item(html_parts: list[str], label: Optional[str] = None, value: Any = None, description: Any = None, allow_html: bool = False) -> None:
    rendered_value = format_value_for_html(value, allow_html=allow_html)
    rendered_description = format_value_for_html(description, allow_html=allow_html)
    if not rendered_value and not label and not rendered_description:
        return

    if label and rendered_value:
        item_html = f"<strong>{escape(str(label))}:</strong> {rendered_value}"
    elif label:
        item_html = f"<strong>{escape(str(label))}</strong>"
    else:
        item_html = rendered_value

    if rendered_description:
        item_html += f" - <em>{rendered_description}</em>"

    html_parts.append(f"<ul><li>{item_html}</li></ul>")


def render_heading(html_parts: list[str], text: Any, level: int = 2) -> None:
    if text in (None, ""):
        return

    actual_level = 1 if level <= 1 else 2
    html_parts.append(f"<h{actual_level}>{escape(str(text))}</h{actual_level}>")


def is_output_format_section(section: Dict[str, Any]) -> bool:
    section_key = normalize_key(section.get("id") or section.get("title"))
    return section_key in ("output format", "style guidelines")


def is_audience_perspective_section(section: Dict[str, Any]) -> bool:
    return normalize_key(section.get("id") or section.get("title")) == "audience perspective"


def is_unique_value_proposition_section(section: Dict[str, Any]) -> bool:
    return normalize_key(section.get("id")) in {"uvp", "unique value proposition"} or normalize_key(section.get("title")) == "unique value proposition"


def get_first_present(item: Dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys or []:
        value = item.get(key)
        if value not in (None, ""):
            return value
    return None


def _normalize_for_fuzzy(value: Any) -> str:
    """Normalize a value for fuzzy LIKE matching by stripping separators."""
    if value is None:
        return ""
    text = str(value).strip().lower()
    # Replace common separators with % for LIKE pattern
    for ch in ("_", "-", "/", "\\", "→", ">", "–", "—", " "):
        text = text.replace(ch, "%")
    # Collapse multiple % into one
    while "%%" in text:
        text = text.replace("%%", "%")
    return f"%{text.strip('%')}%"


def fetch_lookup_row(
    table_name: str,
    match_column: str,
    match_value: Any,
    columns: list[str],
    connection=None,
    connection_factory: Optional[Callable[[], Any]] = None,
    cache: Optional[dict] = None,
    fuzzy_match: bool = False,
    category: Optional[str] = None,
):
    if match_value in (None, "", []):
        return None

    cache = cache if cache is not None else {}
    columns = [column for column in columns if column]
    cache_key = (table_name, match_column, str(match_value), tuple(columns), fuzzy_match, category)

    if cache_key in cache:
        return cache[cache_key]

    conn = connection
    cursor = None
    created_connection = False

    try:
        if conn is None and connection_factory:
            conn = connection_factory()
            created_connection = True

        if conn is None:
            cache[cache_key] = None
            return None

        cursor = conn.cursor()
        select_list = ", ".join(columns)

        category_clause = ""
        category_params = ()
        if category:
            category_clause = " AND category = ?"
            category_params = (category,)

        # Try exact match first
        query = f"SELECT TOP 1 {select_list} FROM {table_name} WHERE {match_column} = ?{category_clause}"
        cursor.execute(query, match_value, *category_params)
        row = cursor.fetchone()

        # If no exact match and fuzzy enabled, try LIKE with normalized pattern
        if row is None and fuzzy_match:
            like_pattern = _normalize_for_fuzzy(match_value)
            query = f"SELECT TOP 1 {select_list} FROM {table_name} WHERE LOWER({match_column}) LIKE ?{category_clause}"
            cursor.execute(query, like_pattern, *category_params)
            row = cursor.fetchone()

        if row is None:
            cache[cache_key] = None
            return None

        result = {column: row[index] for index, column in enumerate(columns)}
        cache[cache_key] = result
        return result

    except Exception as exc:
        logging.warning(
            "Lookup failed for %s.%s=%s (category=%s): %s",
            table_name,
            match_column,
            match_value,
            category,
            exc,
        )
        cache[cache_key] = None
        return None

    finally:
        if cursor is not None:
            cursor.close()
        if created_connection and conn is not None:
            conn.close()


def get_prompt_schema(prompt_id: Any, task_name: Optional[str] = None, connection_factory: Callable[[], Any] = get_sql_connection):
    if prompt_id in (None, ""):
        raise ValueError("prompt_id is required")

    conn = connection_factory() if connection_factory else None
    if conn is None:
        raise RuntimeError("Unable to connect to SQL to fetch PromptSchema")

    cursor = conn.cursor()

    try:
        for table_name in dict.fromkeys(PROMPT_SCHEMA_TABLES):
            if task_name not in (None, ""):
                for task_column in dict.fromkeys(PROMPT_TASK_COLUMNS):
                    try:
                        query = (
                            f"SELECT TOP 1 {PROMPT_SCHEMA_COLUMN} "
                            f"FROM {table_name} WHERE ID = ? AND {task_column} = ?"
                        )
                        cursor.execute(query, prompt_id, task_name)
                        row = cursor.fetchone()

                        if row and row[0]:
                            return row[0]
                    except Exception as exc:
                        logging.warning(
                            "Prompt schema lookup failed for %s using %s: %s",
                            table_name,
                            task_column,
                            exc,
                        )

            try:
                query = f"SELECT TOP 1 {PROMPT_SCHEMA_COLUMN} FROM {table_name} WHERE ID = ?"
                cursor.execute(query, prompt_id)
                row = cursor.fetchone()

                if row and row[0]:
                    return row[0]
            except Exception as exc:
                logging.warning("Prompt schema fallback lookup failed for %s: %s", table_name, exc)

        raise ValueError(
            f"No PromptSchema found for prompt_id={prompt_id!r}" + (f" and task_name={task_name!r}" if task_name else "")
        )

    finally:
        cursor.close()
        conn.close()


def resolve_lookup_rule(section: Dict[str, Any], field: Dict[str, Any], lookup_config: Dict[str, Dict[str, Any]]):
    if field.get("lookup"):
        return field["lookup"]

    if section.get("lookup"):
        return section["lookup"]

    title_key = normalize_key(section.get("title"))
    label_key = normalize_key(field.get("field"))
    field_id_key = normalize_key(field.get("id"))
    field_type_key = normalize_key(field.get("type"))

    for group_name, key_value in (
        ("field_id_lookups", field_id_key),
        ("field_lookups", label_key),
        ("section_lookups", title_key),
        ("field_type_lookups", field_type_key),
    ):
        group = lookup_config.get(group_name, {})
        if key_value and key_value in group:
            return group[key_value]

    # Fallback: partial match on field id against field_lookups keys
    # e.g. "Channel / Placement" contains "channel", "Tone of Voice" contains "tone"
    if field_id_key:
        field_lookups = lookup_config.get("field_lookups", {})
        for lookup_key, lookup_value in field_lookups.items():
            if lookup_key in field_id_key or field_id_key in lookup_key:
                return lookup_value

    return None


def resolve_option_label(field: Dict[str, Any], raw_value: Any) -> Any:
    for source in (field.get("options", []), field.get("checkboxOptions", []), field.get("chips", [])):
        for option in source:
            if option.get("value") == raw_value:
                return option.get("label") or raw_value
    return raw_value

def resolve_option_description(field: Dict[str, Any], raw_value: Any) -> Any:
    for source in (field.get("options", []), field.get("checkboxOptions", []), field.get("chips", [])):
        for option in source:
            if option.get("value") == raw_value:
                return option.get("description")
    return None

def resolve_option_id(field: Dict[str, Any], raw_value: Any) -> Optional[str]:
    """Resolve the backend ID from the schema option matching the selected value."""
    for source in (field.get("options", []), field.get("checkboxOptions", []), field.get("chips", [])):
        for option in source:
            if option.get("value") == raw_value:
                return option.get("id")
    return None


def get_selected_kpi_items(field: Dict[str, Any], selected_values: Optional[list[dict]]) -> list[dict]:
    selected_values = selected_values or []
    schema_kpis = field.get("kpis", []) or []

    if not schema_kpis:
        return [item for item in selected_values if item.get("selected")]

    incoming_by_key = {}
    for item in selected_values:
        for candidate in (
            item.get("id"),
            item.get("ID"),
            item.get("name"),
            item.get("metric"),
        ):
            normalized = normalize_key(candidate)
            if normalized:
                incoming_by_key[normalized] = item

    merged_items = []
    seen_keys = set()

    for schema_item in schema_kpis:
        match_key = normalize_key(
            schema_item.get("id") or schema_item.get("name") or schema_item.get("metric")
        )
        incoming = incoming_by_key.get(match_key, {})
        merged = dict(schema_item)
        merged.update(incoming)

        if "selected" in incoming:
            is_selected = bool(incoming.get("selected"))
        else:
            is_selected = bool(schema_item.get("defaultSelected"))

        merged["selected"] = is_selected
        merged_items.append(merged)
        seen_keys.add(match_key)

    for item in selected_values:
        item_key = normalize_key(
            item.get("id") or item.get("ID") or item.get("name") or item.get("metric")
        )
        if item_key not in seen_keys and item.get("selected"):
            merged_items.append(item)

    return [item for item in merged_items if item.get("selected")]


def render_lookup_enriched_value(
    html_parts: list[str],
    field: Dict[str, Any],
    raw_value: Any,
    lookup_rule: Optional[Dict[str, Any]],
    lookup_connection,
    connection_factory,
    lookup_cache: dict,
    field_label: Optional[str] = None,
    use_bullets: bool = False,
    include_label: bool = True,
    include_primary_value: bool = True,
) -> None:
    lookup_row = None
    display_value = resolve_option_label(field, raw_value)
    display_description = resolve_option_description(field, raw_value)

    if lookup_rule:
        columns = list(
            dict.fromkeys(
                [lookup_rule.get("description_column"), lookup_rule.get("label_column")]
            )
        )
        use_fuzzy = lookup_rule.get("fuzzy_match", False)

        # First, try using the option's backend ID (e.g., SD003, TD003, CD005)
        option_id = resolve_option_id(field, raw_value)
        if option_id:
            lookup_row = fetch_lookup_row(
                table_name=lookup_rule["table"],
                match_column=lookup_rule["match_column"],
                match_value=option_id,
                columns=columns,
                connection=lookup_connection,
                connection_factory=connection_factory,
                cache=lookup_cache,
                fuzzy_match=False,
                category=lookup_rule.get("category"),
            )

        # Fallback: try with the raw form value (e.g., "before_after")
        if lookup_row is None:
            lookup_row = fetch_lookup_row(
                table_name=lookup_rule["table"],
                match_column=lookup_rule["match_column"],
                match_value=raw_value,
                columns=columns,
                connection=lookup_connection,
                connection_factory=connection_factory,
                cache=lookup_cache,
                fuzzy_match=use_fuzzy,
                category=lookup_rule.get("category"),
            )

        # Fallback: try with the fallback column (e.g., Tone, Structure, Channel)
        if lookup_row is None and lookup_rule.get("fallback_match_column"):
            # Try option_id against fallback column
            if option_id:
                lookup_row = fetch_lookup_row(
                    table_name=lookup_rule["table"],
                    match_column=lookup_rule["fallback_match_column"],
                    match_value=option_id,
                    columns=columns,
                    connection=lookup_connection,
                    connection_factory=connection_factory,
                    cache=lookup_cache,
                    fuzzy_match=use_fuzzy,
                    category=lookup_rule.get("category"),
                )

            # Try raw value against fallback column
            if lookup_row is None:
                lookup_row = fetch_lookup_row(
                    table_name=lookup_rule["table"],
                    match_column=lookup_rule["fallback_match_column"],
                    match_value=raw_value,
                    columns=columns,
                    connection=lookup_connection,
                    connection_factory=connection_factory,
                    cache=lookup_cache,
                    fuzzy_match=use_fuzzy,
                    category=lookup_rule.get("category"),
                )

        # Last resort: try matching with the display label from schema options
        if lookup_row is None and lookup_rule.get("fallback_match_column"):
            option_label = resolve_option_label(field, raw_value)
            if option_label != raw_value:
                lookup_row = fetch_lookup_row(
                    table_name=lookup_rule["table"],
                    match_column=lookup_rule["fallback_match_column"],
                    match_value=option_label,
                    columns=columns,
                    connection=lookup_connection,
                    connection_factory=connection_factory,
                    cache=lookup_cache,
                    fuzzy_match=use_fuzzy,
                    category=lookup_rule.get("category"),
                )

        if lookup_row:
            # Only use DB label if schema options didn't resolve a proper label;
            # schema option labels (e.g. "Included in existing SKU") take priority
            # over DB label column values (which may contain raw keys with underscores).
            if display_value == raw_value:
                display_value = lookup_row.get(lookup_rule.get("label_column")) or display_value
                display_description = None # If lookup row is available, don't show description from frontend schema options

    if include_primary_value:
        label_to_use = field_label if include_label else None
        if use_bullets and (label_to_use or display_value):
            append_list_item(html_parts, label_to_use, display_value, display_description)
        else:
            append_content(html_parts, display_value)
    elif include_label and field_label:
        html_parts.append(f"<p><strong>{escape(str(field_label))}:</strong></p>")

    if lookup_row:
        append_content(
            html_parts,
            lookup_row.get(lookup_rule.get("description_column")),
            allow_html=True,
        )


def render_kpi_grid(
    html_parts: list[str],
    field: Dict[str, Any],
    value: Any,
    lookup_rule: Optional[Dict[str, Any]],
    lookup_connection,
    connection_factory,
    lookup_cache: dict,
) -> bool:
    selected_items = get_selected_kpi_items(field, value if isinstance(value, list) else [])
    if not selected_items:
        return False

    field_label = field.get("field") or "Evaluation Criteria"
    html_parts.append(f"<h3>{escape(str(field_label))}</h3>")
    html_parts.append("<ul>")

    for item in selected_items:
        lookup_row = None
        metric_name = item.get("name") or item.get("metric")
        metric_desc = item.get("description")

        if lookup_rule:
            match_value = get_first_present(item, lookup_rule.get("item_key_candidates"))
            match_column = lookup_rule.get("match_column")

            if match_value in (None, ""):
                match_value = get_first_present(item, lookup_rule.get("fallback_key_candidates"))
                match_column = lookup_rule.get("fallback_match_column", match_column)

            columns = list(
                dict.fromkeys(
                    [lookup_rule.get("label_column"), lookup_rule.get("description_column")]
                )
            )

            if match_value not in (None, "") and match_column:
                lookup_row = fetch_lookup_row(
                    table_name=lookup_rule["table"],
                    match_column=match_column,
                    match_value=match_value,
                    columns=columns,
                    connection=lookup_connection,
                    connection_factory=connection_factory,
                    cache=lookup_cache,
                    category=lookup_rule.get("category"),
                )

        if lookup_row:
            metric_name = lookup_row.get(lookup_rule.get("label_column")) or metric_name
            metric_desc = lookup_row.get(lookup_rule.get("description_column")) or metric_desc

        item_html = format_value_for_html(metric_desc, allow_html=True)
        html_parts.append(
            f"<li><strong>{escape(str(metric_name))}:</strong> {item_html}</li>"
        )

    html_parts.append("</ul>")
    return True


def _is_placement_list(value: Any) -> bool:
    """Return True if value is a list of placement objects with 'value' and 'limits' keys."""
    if not isinstance(value, list) or not value:
        return False
    return all(
        isinstance(item, dict) and "value" in item and "limits" in item
        for item in value
    )


_LIMIT_KEY_LABELS = {
    "H": "Headline",
    "B": "Body",
    "CTA": "CTA",
    "H/line": "Headline",
    "B/line": "Body",
}

# Constant line counts for the "canvas" placement
_CANVAS_LINE_COUNTS = {
    "H": 2,
    "B": 7,
}


def render_placement_field(html_parts: list[str], field: Dict[str, Any], placements: list[dict]) -> None:
    """Render placement objects with character limit instructions.

    Each placement dict has the shape:
        {"value": "mini_canvas_notifications", "limits": {"H": 30, "B": 200, "CTA": 20}}
    or for canvas:
        {"value": "canvas", "limits": {"H/line": 28, "B/line": 81}}

    For keys ending in '/line', the value is a per-line character limit.
    For the 'canvas' placement, line counts are constant (Headline: 2, Body: 7).
    """
    field_label = field.get("field") or "Placements"
    html_parts.append(f"<h3>{escape(str(field_label))}</h3>")

    for placement in placements:
        placement_value = placement.get("value", "")
        limits = placement.get("limits", {})

        # Format placement name: replace underscores/hyphens with spaces and title-case
        placement_name = str(placement_value).replace("_", " ").replace("-", " ").strip().title()
        is_canvas = normalize_key(placement_value) == "canvas"

        html_parts.append(f"<p><strong>Placement:</strong> {escape(placement_name)}</p>")

        if limits:
            html_parts.append(
                f"<p>Generate copy for the <strong>{escape(placement_name)}</strong> placement "
                f"adhering to the following character constraints:</p>"
            )
            html_parts.append("<ul>")
            for key, char_limit in limits.items():
                # Determine if this is a per-line limit (key contains '/line')
                is_per_line = "/line" in key.lower()
                base_key = key.split("/")[0].strip() if is_per_line else key
                label = _LIMIT_KEY_LABELS.get(key, _LIMIT_KEY_LABELS.get(base_key, key))

                if is_per_line and is_canvas:
                    line_count = _CANVAS_LINE_COUNTS.get(base_key.upper(), 1)
                    html_parts.append(
                        f"<li>The {escape(label)} must be {int(char_limit)} characters and {line_count} lines.</li>"
                    )
                elif is_per_line:
                    html_parts.append(
                        f"<li>The {escape(label)} must be {int(char_limit)} characters per line.</li>"
                    )
                else:
                    html_parts.append(
                        f"<li>The {escape(label)} must be {int(char_limit)} characters.</li>"
                    )
            html_parts.append("</ul>")


def render_table_field(html_parts: list[str], section_title: str, field: Dict[str, Any], value: Any) -> None:
    if not isinstance(value, list) or not value:
        return

    columns = field.get("columns") or []
    if columns:
        headers = [(col.get("key"), col.get("header") or col.get("key", "")) for col in columns]
    else:
        first_row = value[0] if isinstance(value[0], dict) else {}
        headers = [(key, str(key).replace("_", " ").title()) for key in first_row.keys()]

    if not headers:
        return

    field_label = field.get("field")
    if field_label and normalize_key(field_label) != normalize_key(section_title):
        append_content(html_parts, field_label)

    html_parts.append("<table border='1' cellpadding='8' cellspacing='0'>")
    html_parts.append("<thead><tr>")
    for _, header in headers:
        html_parts.append(f"<th>{escape(str(header))}</th>")
    html_parts.append("</tr></thead>")
    html_parts.append("<tbody>")

    for row in value:
        html_parts.append("<tr>")
        for key, _ in headers:
            cell_value = row.get(key, "") if isinstance(row, dict) else ""
            html_parts.append(f"<td>{escape(str(cell_value))}</td>")
        html_parts.append("</tr>")

    html_parts.append("</tbody></table>")


def render_repeatable_group(html_parts: list[str], repeat: Dict[str, Any], form_data: Dict[str, Any]) -> bool:
    label = repeat.get("label", "Item")
    fields = repeat.get("fields", [])
    max_instances = repeat.get("maxInstances", 0)
    group_items: list[str] = []

    for index in range(max_instances):
        prefix = f"{repeat.get('id')}_{index}_"
        exists = any(key.startswith(prefix) for key in form_data.keys())
        if not exists:
            continue

        item_parts = [f"<li><strong>{escape(label)} {index + 1}</strong>", "<ul>"]
        has_nested_content = False

        for nested_field in fields:
            nested_id = nested_field.get("id")
            nested_name = nested_field.get("field")
            key = f"{prefix}{nested_id}"
            nested_value = form_data.get(key)

            if not nested_value:
                continue

            if isinstance(nested_value, list):
                sub_items = "".join(
                    f"<li>{escape(str(item).strip())}</li>"
                    for item in nested_value if str(item).strip()
                )
                if sub_items:
                    label_html = f"<strong>{escape(str(nested_name))}:</strong>" if nested_name else ""
                    item_parts.append(f"<li>{label_html}<ul>{sub_items}</ul></li>")
                    has_nested_content = True
            else:
                rendered_value = format_value_for_html(nested_value)
                if nested_name:
                    item_parts.append(
                        f"<li><strong>{escape(str(nested_name))}:</strong> {rendered_value}</li>"
                    )
                else:
                    item_parts.append(f"<li>{rendered_value}</li>")
                has_nested_content = True

        item_parts.append("</ul>")
        item_parts.append("</li>")

        if has_nested_content:
            group_items.extend(item_parts)

    if not group_items:
        return False

    html_parts.append("<ul>")
    html_parts.extend(group_items)
    html_parts.append("</ul>")
    return True


def render_section_content(
    html_parts: list[str],
    section: Dict[str, Any],
    form_data: Dict[str, Any],
    normalized_lookup_config: Dict[str, Dict[str, Any]],
    lookup_connection,
    connection_factory,
    lookup_cache: dict,
) -> bool:
    content_start = len(html_parts)
    section_layout = normalize_key(section.get("layout") or "card")
    section_title = section.get("title") or ""
    output_only_sql_content = is_output_format_section(section)

    for field in section.get("fields", []):
        field_id = field.get("id")
        field_label = field.get("field")
        field_type = field.get("type")
        show_field_label = True

        if not field_id:
            continue

        value = form_data.get(field_id)
        lookup_rule = resolve_lookup_rule(section, field, normalized_lookup_config)

        # --- FIX 1: extract value/followUp from dict fields (e.g. NPB009) ---
        follow_up_text = None
        if isinstance(value, dict) and field_type != "kpi_grid":
            follow_up_text = value.get("followUp")
            value = value.get("value", "")

        # Handle JSON-encoded list strings (e.g. '["OP010","OP011"]')
        if isinstance(value, str) and value.strip().startswith("["):
            try:
                parsed = json.loads(value)
                if isinstance(parsed, list):
                    value = parsed
            except (json.JSONDecodeError, ValueError):
                pass

        # --- Placement field handling (list of objects with value + limits) ---
        if isinstance(value, list) and _is_placement_list(value):
            render_placement_field(html_parts, field, value)
            if follow_up_text:
                append_content(html_parts, follow_up_text)
            continue

        # --- FIX 2: flatten list-of-scalars or lookup each item individually ---
        if isinstance(value, list) and field_type != "kpi_grid" and section_layout != "table":
            if value and all(isinstance(v, (str, int, float)) for v in value):
                if lookup_rule:
                    for item_value in value:
                        render_lookup_enriched_value(
                            html_parts,
                            field,
                            item_value,
                            lookup_rule,
                            lookup_connection,
                            connection_factory,
                            lookup_cache,
                            field_label=field_label,
                            use_bullets=not output_only_sql_content,
                            include_label=show_field_label,
                            include_primary_value=not output_only_sql_content,
                        )
                        show_field_label = False
                    if follow_up_text:
                        append_content(html_parts, follow_up_text)
                    continue
                else:
                    resolved_items = [str(resolve_option_label(field, v)) for v in value]
                    value = ", ".join(resolved_items)

        if field_type == "kpi_grid":
            render_kpi_grid(
                html_parts,
                field,
                value,
                lookup_rule,
                lookup_connection,
                connection_factory,
                lookup_cache,
            )
        elif not value:
            continue
        elif section_layout == "table" and isinstance(value, list):
            render_table_field(html_parts, section_title, field, value)
        else:
            render_lookup_enriched_value(
                html_parts,
                field,
                value,
                lookup_rule,
                lookup_connection,
                connection_factory,
                lookup_cache,
                field_label=field_label,
                use_bullets=not output_only_sql_content,
                include_label=show_field_label,
                include_primary_value=not output_only_sql_content,
            )

        # --- FIX 3: append follow-up text if extracted from dict value ---
        if follow_up_text:
            append_content(html_parts, follow_up_text)

    repeat = section.get("repeatableGroup")
    if repeat:
        render_repeatable_group(html_parts, repeat, form_data)

    has_content = len(html_parts) > content_start

    if is_audience_perspective_section(section) and has_content:
        append_content(html_parts, AUDIENCE_SCORING_NOTE)

    return len(html_parts) > content_start


def render_task_starter(html_parts: list[str], schema: Dict[str, Any]) -> None:
    task_starter = schema.get("task_starter") or schema.get("taskStarter")
    if not task_starter:
        return

    html_parts.append("<section>")
    title = task_starter.get("title") or "Task Starter"
    render_heading(html_parts, title, level=2)

    label = task_starter.get("label")
    if label and normalize_key(label) != normalize_key(title):
        append_content(html_parts, label)

    append_content(html_parts, task_starter.get("description"))
    html_parts.append("</section>")
    html_parts.append("<hr/>")


def generate_html_prompt(
    schema_json: Any,
    form_data: Any,
    lookup_config: Optional[Dict[str, Any]] = None,
    connection_factory: Callable[[], Any] = get_sql_connection,
) -> str:
    schema = _coerce_schema(schema_json)
    parsed_form_data = _coerce_form_values(form_data)

    html: list[str] = []
    lookup_cache: dict = {}
    normalized_lookup_config = normalize_lookup_config(lookup_config)
    lookup_connection = connection_factory() if connection_factory else None

    try:
        render_task_starter(html, schema)

        header = schema.get("pageHeader", {})
        render_heading(html, header.get("title"), level=1)
        append_content(html, header.get("description"))
        html.append("<hr/>")

        for section in schema.get("sections", []):
            if section.get("in_prompt") is False:
                continue
            title = section.get("title")
            section_html: list[str] = []

            has_content = render_section_content(
                section_html,
                section,
                parsed_form_data,
                normalized_lookup_config,
                lookup_connection,
                connection_factory,
                lookup_cache,
            )

            if not has_content:
                continue

            html.append("<section>")
            render_heading(html, title, level=2)
            html.extend(section_html)
            html.append("</section>")
            html.append("<hr/>")

        return "\n".join(html)

    finally:
        if lookup_connection is not None:
            lookup_connection.close()


def form_values_to_html(
    prompt_id: Any,
    form_values: Any,
    task_name: Optional[str] = None,
    lookup_config: Optional[Dict[str, Any]] = None,
    connection_factory: Callable[[], Any] = get_sql_connection,
) -> str:
    schema_json = get_prompt_schema(prompt_id=prompt_id, task_name=task_name, connection_factory=connection_factory)
    return generate_html_prompt(
        schema_json=schema_json,
        form_data=form_values,
        lookup_config=lookup_config,
        connection_factory=connection_factory,
    )


def ensure_query_from_form_values(
    params: Dict[str, Any],
    html_builder: Callable[..., str] = form_values_to_html,
) -> Dict[str, Any]:
    if params is None:
        raise ValueError("params is required")

    if params.get("form_values") and params.get("prompt_id") and params.get("tasks"):
        task_name = params["tasks"]
        try:
            params["query"] = html_builder(
                prompt_id=params["prompt_id"],
                form_values=params["form_values"],
                task_name=task_name,
            )
        except TypeError:
            params["query"] = html_builder(params["prompt_id"], params["form_values"], task_name=task_name)

        logging.info("Generated promptflow query from form_values for prompt_id=%s", params.get("prompt_id"))
    elif not params.get("query"):
        raise ValueError("Either 'query' or both 'form_values' and 'prompt_id' are required")

    return params
