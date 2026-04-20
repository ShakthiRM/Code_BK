import json
import logging
from html import escape
from typing import Any, Callable, Dict, Iterable, Optional

from utils.utils_connections import get_sql_connection

PROMPT_SCHEMA_TABLES = (
    "[dbo].[PromptTable_Staging]",
    "[staging].[PromptTable_Staging]",
    "PromptTable_Staging",
    "staging.PromptTable_Staging",
)
PROMPT_TASK_COLUMNS = ("TileName", "TitleName", "Task")
PROMPT_SCHEMA_COLUMN = "PromptSchema"
AUDIENCE_SCORING_NOTE = "Use the audience scoring metrics below as the KPI framework for evaluation."

DEFAULT_LOOKUP_CONFIG = {
    "field_lookups": {
        "output format": {
            "table": "staging.PromptOutputFormat",
            "match_column": "ID",
            "fallback_match_column": "metric",
            "label_column": "metric",
            "description_column": "backend_desc",
            "mode": "field_value",
        }
    },
    "field_type_lookups": {
        "kpi_grid": {
            "table": "staging.AudienceScoremetrics",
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


def append_list_item(html_parts: list[str], label: Optional[str] = None, value: Any = None, allow_html: bool = False) -> None:
    rendered_value = format_value_for_html(value, allow_html=allow_html)
    if not rendered_value and not label:
        return

    if label and rendered_value:
        item_html = f"<strong>{escape(str(label))}:</strong> {rendered_value}"
    elif label:
        item_html = f"<strong>{escape(str(label))}</strong>"
    else:
        item_html = rendered_value

    html_parts.append(f"<ul><li>{item_html}</li></ul>")


def render_heading(html_parts: list[str], text: Any, level: int = 2) -> None:
    if text in (None, ""):
        return

    actual_level = 1 if level <= 1 else 2
    html_parts.append(f"<h{actual_level}>{escape(str(text))}</h{actual_level}>")


def is_output_format_section(section: Dict[str, Any]) -> bool:
    return normalize_key(section.get("id") or section.get("title")) == "output format"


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


def fetch_lookup_row(
    table_name: str,
    match_column: str,
    match_value: Any,
    columns: list[str],
    connection=None,
    connection_factory: Optional[Callable[[], Any]] = None,
    cache: Optional[dict] = None,
):
    if match_value in (None, "", []):
        return None

    cache = cache if cache is not None else {}
    columns = [column for column in columns if column]
    cache_key = (table_name, match_column, str(match_value), tuple(columns))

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
        query = f"SELECT TOP 1 {select_list} FROM {table_name} WHERE {match_column} = ?"
        cursor.execute(query, match_value)
        row = cursor.fetchone()

        if row is None:
            cache[cache_key] = None
            return None

        result = {column: row[index] for index, column in enumerate(columns)}
        cache[cache_key] = result
        return result

    except Exception as exc:
        logging.warning(
            "Lookup failed for %s.%s=%s: %s",
            table_name,
            match_column,
            match_value,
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

    return None


def resolve_option_label(field: Dict[str, Any], raw_value: Any) -> Any:
    for option in field.get("options", []):
        if option.get("value") == raw_value:
            return option.get("label") or raw_value
    return raw_value


def extract_output_format_id(schema: Dict[str, Any], form_data: Dict[str, Any]) -> Any:
    for section in schema.get("sections", []):
        if not is_output_format_section(section):
            continue

        for field in section.get("fields", []):
            field_id = field.get("id")
            if not field_id:
                continue

            value = form_data.get(field_id)
            if value not in (None, "", [], {}):
                logging.info(
                    "Extracted output_format_id=%s from Output Format section using field_id=%s",
                    value,
                    field_id,
                )
                return value

    for section in schema.get("sections", []):
        for field in section.get("fields", []):
            if normalize_key(field.get("field")) != "output format":
                continue

            field_id = field.get("id")
            if not field_id:
                continue

            value = form_data.get(field_id)
            if value not in (None, "", [], {}):
                logging.info(
                    "Extracted output_format_id=%s using field label fallback for field_id=%s",
                    value,
                    field_id,
                )
                return value

    logging.info("No output_format_id found in form data for the provided schema")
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

    if lookup_rule:
        columns = list(
            dict.fromkeys(
                [lookup_rule.get("description_column"), lookup_rule.get("label_column")]
            )
        )

        lookup_row = fetch_lookup_row(
            table_name=lookup_rule["table"],
            match_column=lookup_rule["match_column"],
            match_value=raw_value,
            columns=columns,
            connection=lookup_connection,
            connection_factory=connection_factory,
            cache=lookup_cache,
        )

        if lookup_row is None and lookup_rule.get("fallback_match_column"):
            lookup_row = fetch_lookup_row(
                table_name=lookup_rule["table"],
                match_column=lookup_rule["fallback_match_column"],
                match_value=raw_value,
                columns=columns,
                connection=lookup_connection,
                connection_factory=connection_factory,
                cache=lookup_cache,
            )

        if lookup_row:
            display_value = lookup_row.get(lookup_rule.get("label_column")) or display_value

    if include_primary_value:
        label_to_use = field_label if include_label else None
        if use_bullets and (label_to_use or display_value):
            append_list_item(html_parts, label_to_use, display_value)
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
    show_field_label = output_only_sql_content or is_unique_value_proposition_section(section)

    for field in section.get("fields", []):
        field_id = field.get("id")
        field_label = field.get("field")
        field_type = field.get("type")

        if not field_id:
            continue

        value = form_data.get(field_id)
        lookup_rule = resolve_lookup_rule(section, field, normalized_lookup_config)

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
        elif value in (None, "", [], {}):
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
    return_output_format_id: bool = False,
):
    schema = _coerce_schema(schema_json)
    parsed_form_data = _coerce_form_values(form_data)
    output_format_id = extract_output_format_id(schema, parsed_form_data)
    logging.info("generate_html_prompt resolved output_format_id=%s", output_format_id)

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

        rendered_html = "\n".join(html)
        if return_output_format_id:
            return rendered_html, output_format_id
        return rendered_html

    finally:
        if lookup_connection is not None:
            lookup_connection.close()


def form_values_to_html(
    prompt_id: Any,
    form_values: Any,
    task_name: Optional[str] = None,
    lookup_config: Optional[Dict[str, Any]] = None,
    connection_factory: Callable[[], Any] = get_sql_connection,
    return_output_format_id: bool = False,
):
    schema_json = get_prompt_schema(prompt_id=prompt_id, task_name=task_name, connection_factory=connection_factory)
    return generate_html_prompt(
        schema_json=schema_json,
        form_data=form_values,
        lookup_config=lookup_config,
        connection_factory=connection_factory,
        return_output_format_id=return_output_format_id,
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
            html_result = html_builder(
                prompt_id=params["prompt_id"],
                form_values=params["form_values"],
                task_name=task_name,
                return_output_format_id=True,
            )
        except TypeError:
            try:
                html_result = html_builder(
                    prompt_id=params["prompt_id"],
                    form_values=params["form_values"],
                    task_name=task_name,
                )
            except TypeError:
                html_result = html_builder(params["prompt_id"], params["form_values"], task_name=task_name)

        if isinstance(html_result, tuple):
            params["query"] = html_result[0]
            if len(html_result) > 1 and html_result[1] not in (None, ""):
                params["output_format_id"] = html_result[1]
        else:
            params["query"] = html_result

        logging.info(
            "Generated promptflow query from form_values for prompt_id=%s with output_format_id=%s",
            params.get("prompt_id"),
            params.get("output_format_id"),
        )
    elif not params.get("query"):
        raise ValueError("Either 'query' or both 'form_values' and 'prompt_id' are required")

    return params
