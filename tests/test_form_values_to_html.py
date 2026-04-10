import json
import unittest

from utils.utils_form_values_to_html import ensure_query_from_form_values, form_values_to_html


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
    def __init__(self, schema_json):
        self.schema_json = schema_json

    def execute(self, query, *params):
        self.query = query
        self.params = params

    def fetchone(self):
        return (self.schema_json,)

    def close(self):
        return None


class _FakeConnection:
    def __init__(self, schema_json):
        self.schema_json = schema_json

    def cursor(self):
        return _FakeCursor(self.schema_json)

    def close(self):
        return None


class FormValuesToHtmlTests(unittest.TestCase):
    def test_form_values_to_html_renders_html_prompt(self):
        html = form_values_to_html(
            prompt_id="prompt-123",
            form_values={"product_name": "Copilot", "goal": "Generate launch messaging"},
            task_name="Messaging",
            connection_factory=lambda: _FakeConnection(json.dumps(TEST_SCHEMA)),
        )

        self.assertIn("Marketing Prompt", html)
        self.assertIn("Copilot", html)
        self.assertIn("Generate launch messaging", html)

    def test_ensure_query_from_form_values_populates_query(self):
        params = {
            "prompt_id": "prompt-123",
            "tasks": "Messaging",
            "form_values": {"product_name": "Copilot"},
        }

        updated = ensure_query_from_form_values(
            params,
            html_builder=lambda prompt_id, form_values, task_name=None: "<p>Generated from schema</p>",
        )

        self.assertEqual(updated["query"], "<p>Generated from schema</p>")

    def test_ensure_query_from_form_values_requires_query_or_form_values(self):
        with self.assertRaises(ValueError):
            ensure_query_from_form_values({"prompt_id": "prompt-123"})


if __name__ == "__main__":
    unittest.main()
