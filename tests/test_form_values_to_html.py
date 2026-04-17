import json
import unittest
from unittest.mock import patch

from utils.utils_chat import extract_and_validate_parameters
from utils.utils_db import insert_initial_response
from utils.utils_form_values_to_html import (
    ensure_query_from_form_values,
    form_values_to_html,
    generate_html_prompt,
)


TEST_SCHEMA = {
    "pageHeader": {"title": "Marketing Prompt", "description": "Fill in the prompt."},
    "sections": [
        {
            "title": "Product Details",
            "fields": [
                {"id": "product_name", "field": "Product Name"},
                {"id": "goal", "field": "Goal"},
            ],
        }
    ],
}


class _FakeCursor:
    def __init__(self, schema_json, executed_statements):
        self.schema_json = schema_json
        self.executed_statements = executed_statements

    def execute(self, query, *params):
        self.query = query
        self.params = params
        self.executed_statements.append((query, params))

    def fetchone(self):
        return (self.schema_json,)

    def close(self):
        return None


class _FakeConnection:
    def __init__(self, schema_json):
        self.schema_json = schema_json
        self.executed_statements = []

    def cursor(self):
        return _FakeCursor(self.schema_json, self.executed_statements)

    def close(self):
        return None


class _InsertCursor:
    def __init__(self, executed_statements):
        self.executed_statements = executed_statements

    def execute(self, query, *params):
        self.executed_statements.append((query, params))

    def close(self):
        return None


class _InsertConnection:
    def __init__(self):
        self.executed_statements = []
        self.committed = False

    def cursor(self):
        return _InsertCursor(self.executed_statements)

    def commit(self):
        self.committed = True

    def close(self):
        return None


class FormValuesToHtmlTests(unittest.TestCase):
    def test_form_values_to_html_renders_html_prompt(self):
        fake_connection = _FakeConnection(json.dumps(TEST_SCHEMA))

        html = form_values_to_html(
            prompt_id="prompt-123",
            form_values={"product_name": "Copilot", "goal": "Generate launch messaging"},
            task_name="Messaging",
            connection_factory=lambda: fake_connection,
        )

        self.assertIn("Marketing Prompt", html)
        self.assertIn("Copilot", html)
        self.assertIn("Generate launch messaging", html)
        self.assertTrue(
            any(params == ("prompt-123", "Messaging") for _, params in fake_connection.executed_statements)
        )

    def test_ensure_query_from_form_values_populates_query(self):
        params = {
            "prompt_id": "prompt-123",
            "tasks": "Messaging",
            "form_values": {"product_name": "Copilot"},
        }
        captured_calls = []

        def _html_builder(prompt_id, form_values, task_name=None, return_output_format_id=False):
            captured_calls.append((prompt_id, form_values, task_name, return_output_format_id))
            return "<p>Generated from schema</p>", "fmt-101"

        updated = ensure_query_from_form_values(params, html_builder=_html_builder)

        self.assertEqual(updated["query"], "<p>Generated from schema</p>")
        self.assertEqual(updated["output_format_id"], "fmt-101")
        self.assertEqual(
            captured_calls,
            [("prompt-123", {"product_name": "Copilot"}, "Messaging", True)],
        )

    def test_ensure_query_from_form_values_requires_tasks_for_html_generation(self):
        with self.assertRaises(ValueError):
            ensure_query_from_form_values(
                {"prompt_id": "prompt-123", "form_values": {"product_name": "Copilot"}}
            )

    def test_ensure_query_from_form_values_requires_query_or_form_values(self):
        with self.assertRaises(ValueError):
            ensure_query_from_form_values({"prompt_id": "prompt-123"})

    def test_generate_html_prompt_skips_empty_sections(self):
        schema = {
            "pageHeader": {"title": "Marketing Prompt", "description": "Fill in the prompt."},
            "sections": [
                {
                    "title": "Product Details",
                    "fields": [{"id": "product_name", "field": "Product Name"}],
                },
                {
                    "title": "Unused Section",
                    "fields": [{"id": "missing_field", "field": "Missing Field"}],
                },
            ],
        }

        html = generate_html_prompt(schema, {"product_name": "Copilot"}, connection_factory=lambda: None)

        self.assertIn("Product Details", html)
        self.assertIn("Copilot", html)
        self.assertNotIn("Unused Section", html)

    def test_generate_html_prompt_returns_output_format_id_when_requested(self):
        schema = {
            "pageHeader": {"title": "Marketing Prompt", "description": "Fill in the prompt."},
            "sections": [
                {
                    "title": "Output Format",
                    "fields": [{"id": "output_format", "field": "Output Format"}],
                }
            ],
        }

        html, output_format_id = generate_html_prompt(
            schema,
            {"output_format": "fmt-101"},
            connection_factory=lambda: None,
            return_output_format_id=True,
        )

        self.assertIn("Marketing Prompt", html)
        self.assertEqual(output_format_id, "fmt-101")

    def test_generate_html_prompt_omits_empty_audience_note(self):
        schema = {
            "pageHeader": {"title": "Marketing Prompt", "description": "Fill in the prompt."},
            "sections": [
                {
                    "title": "Audience Perspective",
                    "fields": [{"id": "missing_field", "field": "Missing Field"}],
                }
            ],
        }

        html = generate_html_prompt(schema, {}, connection_factory=lambda: None)

        self.assertNotIn("Use the audience scoring metrics below", html)
        self.assertNotIn("Audience Perspective", html)

    @patch("utils.utils_db.get_task_config", return_value=("test-model", {}))
    @patch("utils.utils_db.get_sql_connection")
    def test_insert_initial_response_persists_prompt_id_and_form_values(self, mock_get_sql_connection, _mock_get_task_config):
        fake_conn = _InsertConnection()
        mock_get_sql_connection.return_value = fake_conn

        request_payload = {
            "parameters": {
                "row_key": "row-1",
                "query": "Generate content",
                "audiences_list": [
                    {
                        "audience_row_key": "aud-1",
                        "audience_id": "itdm",
                        "audience_selected": "ITDM",
                    }
                ],
                "chat_session_id": "chat-1",
                "user_email": "user@example.com",
                "user_name": "User",
                "task_type": "Messaging",
                "feedback": "",
                "tasks": "Optimize",
                "prompt_id": "prompt-123",
                "form_values": {"field": "value"},
            }
        }

        params = extract_and_validate_parameters(request_payload)
        insert_initial_response(params["task_type"], params, "trimmed conversation")

        executed_query, executed_params = fake_conn.executed_statements[0]
        flattened_params = executed_params[0]

        self.assertIn("prompt_id", executed_query)
        self.assertIn("form_values", executed_query)
        self.assertIn("prompt-123", flattened_params)
        self.assertTrue(any(isinstance(value, str) and '"field": "value"' in value for value in flattened_params))
        self.assertTrue(fake_conn.committed)


if __name__ == "__main__":
    unittest.main()
