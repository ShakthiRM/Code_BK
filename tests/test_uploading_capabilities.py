"""
Pytest test suite for the Validate and Extract endpoint (/api/validate_and_extract).

Tests both integration (live services) and unit (mocked dependencies) scenarios
for document upload, validation, OCR extraction, and LLM-based structured output.

Run with:
    pytest tests/test_uploading_capabilities.py -v -s                          # All tests
    pytest tests/test_uploading_capabilities.py -v -s -m integration           # Integration only (requires func start)
    pytest tests/test_uploading_capabilities.py -v -s -m unit                  # Unit only (no host needed)
    pytest tests/test_uploading_capabilities.py -v -s -k "test_name"           # Specific test
"""

import io
import json
import os
import time
import pytest
import requests

from tests.test_data import TEST_DOCUMENT_PROCESSING_PARAMS, EXPECTED_DOCUMENT_PROCESSING_CRITERIA, LATENCY_THRESHOLDS

# ──────────────────────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────────────────────

TEST_FILE_PATH = os.path.join(os.path.dirname(__file__), TEST_DOCUMENT_PROCESSING_PARAMS["test_file"].replace("tests/", ""))
TEST_TILE_NAME = TEST_DOCUMENT_PROCESSING_PARAMS["tile_name"]
TEST_PROMPT_ID = TEST_DOCUMENT_PROCESSING_PARAMS["prompt_id"]
TEST_USER_EMAIL = "pytest-upload@system.test"

# Build base URL (same logic as health checks)
_hostname = os.getenv("WEBSITE_HOSTNAME", "localhost:7071")
_scheme = "https" if "azurewebsites.net" in _hostname else "http"
BASE_URL = f"{_scheme}://{_hostname}"
ENDPOINT_URL = f"{BASE_URL}/api/validate_and_extract"

_function_key = os.getenv("HEALTH_CHECK_FUNCTION_KEY", "")
HTTP_HEADERS = {}
if _function_key:
    HTTP_HEADERS["x-functions-key"] = _function_key


def _load_test_file():
    """Load the test docx file as bytes."""
    with open(TEST_FILE_PATH, "rb") as f:
        return f.read()


# ══════════════════════════════════════════════════════════════
# INTEGRATION TESTS — require func start running on port 7071
# ══════════════════════════════════════════════════════════════

@pytest.mark.integration
class TestValidateExtractIntegration:
    """Integration tests hitting the live /api/validate_and_extract endpoint."""

    @pytest.fixture(scope="class")
    def successful_extraction(self):
        """Submit test_mpfsample.docx with valid params and return the response (once per class)."""
        file_content = _load_test_file()
        files = {"file": ("test_mpfsample.docx", io.BytesIO(file_content), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
        data = {
            "user_email": TEST_USER_EMAIL,
            "tile_name": TEST_TILE_NAME,
            "prompt_id": TEST_PROMPT_ID,
        }
        start = time.time()
        resp = requests.post(ENDPOINT_URL, files=files, data=data, headers=HTTP_HEADERS, timeout=120)
        latency = time.time() - start
        body = resp.json()
        return {"status_code": resp.status_code, "body": body, "latency": latency}

    # --- Happy path ---

    def test_returns_200(self, successful_extraction):
        """Successful extraction returns HTTP 200."""
        assert successful_extraction["status_code"] == 200

    def test_response_has_required_fields(self, successful_extraction):
        """Response contains success, values, instanceCounts."""
        body = successful_extraction["body"]
        for field in EXPECTED_DOCUMENT_PROCESSING_CRITERIA["required_fields"]:
            assert field in body, f"Missing field: {field}"

    def test_success_is_true(self, successful_extraction):
        """success field is True."""
        assert successful_extraction["body"]["success"] is True

    def test_values_is_dict(self, successful_extraction):
        """values field is a non-empty dict."""
        values = successful_extraction["body"]["values"]
        assert isinstance(values, dict)
        assert len(values) > 0, "values should not be empty"

    def test_instance_counts_has_pillar(self, successful_extraction):
        """instanceCounts contains a pillar count >= 0."""
        ic = successful_extraction["body"]["instanceCounts"]
        assert "pillar" in ic
        assert isinstance(ic["pillar"], int)
        assert ic["pillar"] >= 0

    def test_values_has_mpf_fields(self, successful_extraction):
        """Extracted values include core MPF fields (MPF001-MPF004, MPF005, MPF006)."""
        values = successful_extraction["body"]["values"]
        for key in ["MPF001", "MPF002", "MPF003", "MPF004", "MPF005", "MPF006"]:
            assert key in values, f"Missing MPF field: {key}"

    def test_mpf005_is_list(self, successful_extraction):
        """MPF005 (competitors) is a list."""
        competitors = successful_extraction["body"]["values"]["MPF005"]
        assert isinstance(competitors, list), "MPF005 should be a list"

    def test_pillar_fields_present_if_pillars_exist(self, successful_extraction):
        """If pillar count > 0, flattened pillar_0_* keys should exist in values."""
        body = successful_extraction["body"]
        pillar_count = body["instanceCounts"]["pillar"]
        if pillar_count > 0:
            values = body["values"]
            pillar_keys = [k for k in values if k.startswith("pillar_0_")]
            assert len(pillar_keys) > 0, "Expected pillar_0_* keys when pillar count > 0"

    def test_latency_within_threshold(self, successful_extraction):
        """Extraction completes within the document_processing latency threshold."""
        threshold = LATENCY_THRESHOLDS["document_processing"]
        assert successful_extraction["latency"] <= threshold, \
            f"Extraction took {successful_extraction['latency']:.1f}s, threshold is {threshold}s"

    # --- Validation error cases ---

    def test_no_file_returns_400(self):
        """Missing file returns 400 with VALIDATION_ERROR."""
        data = {"user_email": TEST_USER_EMAIL, "tile_name": TEST_TILE_NAME, "prompt_id": TEST_PROMPT_ID}
        resp = requests.post(ENDPOINT_URL, data=data, headers=HTTP_HEADERS, timeout=30)
        assert resp.status_code == 400
        body = resp.json()
        assert body.get("success") is False
        assert body["error"]["code"] == "VALIDATION_ERROR"

    def test_no_user_email_returns_400(self):
        """Missing user_email returns 400."""
        file_content = _load_test_file()
        files = {"file": ("test.docx", io.BytesIO(file_content))}
        data = {"tile_name": TEST_TILE_NAME, "prompt_id": TEST_PROMPT_ID}
        resp = requests.post(ENDPOINT_URL, files=files, data=data, headers=HTTP_HEADERS, timeout=30)
        assert resp.status_code == 400
        body = resp.json()
        assert body.get("success") is False
        assert body["error"]["code"] == "VALIDATION_ERROR"

    def test_no_tile_name_returns_400(self):
        """Missing tile_name returns 400."""
        file_content = _load_test_file()
        files = {"file": ("test.docx", io.BytesIO(file_content))}
        data = {"user_email": TEST_USER_EMAIL, "prompt_id": TEST_PROMPT_ID}
        resp = requests.post(ENDPOINT_URL, files=files, data=data, headers=HTTP_HEADERS, timeout=30)
        assert resp.status_code == 400
        body = resp.json()
        assert body.get("success") is False

    def test_no_prompt_id_returns_400(self):
        """Missing prompt_id returns 400."""
        file_content = _load_test_file()
        files = {"file": ("test.docx", io.BytesIO(file_content))}
        data = {"user_email": TEST_USER_EMAIL, "tile_name": TEST_TILE_NAME}
        resp = requests.post(ENDPOINT_URL, files=files, data=data, headers=HTTP_HEADERS, timeout=30)
        assert resp.status_code == 400
        body = resp.json()
        assert body.get("success") is False

    def test_invalid_schema_returns_404(self):
        """Bogus tile_name/prompt_id returns 404 SCHEMA_NOT_FOUND."""
        file_content = _load_test_file()
        files = {"file": ("test.docx", io.BytesIO(file_content))}
        data = {"user_email": TEST_USER_EMAIL, "tile_name": "NonExistentTile", "prompt_id": "99999"}
        resp = requests.post(ENDPOINT_URL, files=files, data=data, headers=HTTP_HEADERS, timeout=30)
        assert resp.status_code == 404
        body = resp.json()
        assert body.get("success") is False
        assert body["error"]["code"] == "SCHEMA_NOT_FOUND"

    def test_unsupported_file_type_returns_error(self):
        """Uploading a .txt file returns an error about unsupported format."""
        files = {"file": ("test.txt", io.BytesIO(b"This is plain text content"), "text/plain")}
        data = {"user_email": TEST_USER_EMAIL, "tile_name": TEST_TILE_NAME, "prompt_id": TEST_PROMPT_ID}
        resp = requests.post(ENDPOINT_URL, files=files, data=data, headers=HTTP_HEADERS, timeout=60)
        # Could be 400 or 415 depending on where the validation fires
        assert resp.status_code in (400, 415), f"Expected 400 or 415, got {resp.status_code}"
        body = resp.json()
        assert body.get("success") is False

    def test_empty_file_returns_error(self):
        """Uploading an empty .docx returns an error."""
        files = {"file": ("empty.docx", io.BytesIO(b""), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
        data = {"user_email": TEST_USER_EMAIL, "tile_name": TEST_TILE_NAME, "prompt_id": TEST_PROMPT_ID}
        resp = requests.post(ENDPOINT_URL, files=files, data=data, headers=HTTP_HEADERS, timeout=60)
        assert resp.status_code >= 400, f"Expected error status, got {resp.status_code}"
        body = resp.json()
        assert body.get("success") is False


# ══════════════════════════════════════════════════════════════
# UNIT TESTS — mock all external dependencies, no host needed
# ══════════════════════════════════════════════════════════════

@pytest.mark.unit
class TestValidateExtractUnit:
    """Unit tests for validate_and_extract_api function with mocked dependencies."""

    @staticmethod
    def _get_api_function():
        """Get the raw user function from the Azure Functions blueprint decorator."""
        from blueprints.bp_sharepoint import validate_and_extract_api
        return validate_and_extract_api._function.get_user_function()

    @staticmethod
    def _build_request(files=None, form_data=None, json_body=None):
        """
        Build a multipart azure.functions.HttpRequest with real form/file encoding.
        Uses the same werkzeug parser that Azure Functions uses internally.
        """
        import azure.functions as func

        boundary = "----TestBoundary7MA4YWxkTrZu0gW"
        parts = []

        # Add form fields
        if form_data:
            for key, value in form_data.items():
                parts.append(
                    f'--{boundary}\r\n'
                    f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                    f'{value}\r\n'
                )

        # Add file fields
        if files:
            for field_name, (filename, content, content_type) in files.items():
                ct = content_type or "application/octet-stream"
                parts.append(
                    f'--{boundary}\r\n'
                    f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
                    f'Content-Type: {ct}\r\n\r\n'
                )
                # File content will be appended as bytes below

        # Build body
        body = b""
        file_idx = 0
        file_values = list((files or {}).values())
        for part in parts:
            body += part.encode("utf-8")
            # Check if this part is a file part (has filename=)
            if 'filename="' in part:
                _, content, _ = file_values[file_idx]
                body += content + b"\r\n"
                file_idx += 1

        body += f"--{boundary}--\r\n".encode("utf-8")

        return func.HttpRequest(
            method="POST",
            url="/api/validate_and_extract",
            body=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )

    # --- Input validation (no mocks needed) ---

    def test_400_no_file(self):
        """No file uploaded returns 400 VALIDATION_ERROR."""
        api_fn = self._get_api_function()
        req = self._build_request(form_data={"user_email": "test@test.com", "tile_name": "X", "prompt_id": "1"})
        resp = api_fn(req)
        assert resp.status_code == 400
        body = json.loads(resp.get_body())
        assert body["error"]["code"] == "VALIDATION_ERROR"

    def test_400_no_user_email(self):
        """No user_email returns 400."""
        api_fn = self._get_api_function()
        req = self._build_request(
            files={"file": ("test.docx", b"fake content", "application/octet-stream")},
            form_data={"tile_name": "X", "prompt_id": "1"},
        )
        resp = api_fn(req)
        assert resp.status_code == 400
        body = json.loads(resp.get_body())
        assert body["error"]["code"] == "VALIDATION_ERROR"

    def test_400_no_tile_name(self):
        """No tile_name returns 400."""
        api_fn = self._get_api_function()
        req = self._build_request(
            files={"file": ("test.docx", b"fake", "application/octet-stream")},
            form_data={"user_email": "test@test.com", "prompt_id": "1"},
        )
        resp = api_fn(req)
        assert resp.status_code == 400

    def test_400_no_prompt_id(self):
        """No prompt_id returns 400."""
        api_fn = self._get_api_function()
        req = self._build_request(
            files={"file": ("test.docx", b"fake", "application/octet-stream")},
            form_data={"user_email": "test@test.com", "tile_name": "X"},
        )
        resp = api_fn(req)
        assert resp.status_code == 400

    # --- Schema lookup failures ---

    def test_404_schema_not_found(self, monkeypatch):
        """Returns 404 SCHEMA_NOT_FOUND when DB returns empty schema."""
        from blueprints import bp_sharepoint

        monkeypatch.setattr(bp_sharepoint, "load_prompt_schema_config", lambda tile_name, prompt_id: {})

        req = self._build_request(
            files={"file": ("test.docx", b"fake", "application/octet-stream")},
            form_data={"user_email": "test@test.com", "tile_name": "Bogus", "prompt_id": "999"},
        )
        resp = self._get_api_function()(req)
        assert resp.status_code == 404
        body = json.loads(resp.get_body())
        assert body["error"]["code"] == "SCHEMA_NOT_FOUND"

    def test_404_schema_returns_empty_list(self, monkeypatch):
        """Returns 404 when schema query returns [{}]."""
        from blueprints import bp_sharepoint

        monkeypatch.setattr(bp_sharepoint, "load_prompt_schema_config", lambda tile_name, prompt_id: [{}])

        req = self._build_request(
            files={"file": ("test.docx", b"fake", "application/octet-stream")},
            form_data={"user_email": "test@test.com", "tile_name": "X", "prompt_id": "1"},
        )
        resp = self._get_api_function()(req)
        assert resp.status_code == 404

    # --- Extraction failures ---

    def test_extraction_failure_file_too_large(self, monkeypatch):
        """File too large error maps to 413."""
        from blueprints import bp_sharepoint

        schema = {"sections": [{"id": "base", "fields": [{"id": "MPF001", "type": "text"}]}]}
        monkeypatch.setattr(bp_sharepoint, "load_prompt_schema_config", lambda tile_name, prompt_id: schema)
        monkeypatch.setattr(bp_sharepoint, "insert_upload_record", lambda **kw: None)
        monkeypatch.setattr(bp_sharepoint, "update_upload_status", lambda *a, **kw: None)
        monkeypatch.setattr(bp_sharepoint, "validate_and_extract_content",
                            lambda *a, **kw: {"success": False, "error": "File size exceeds 30MB limit."})

        req = self._build_request(
            files={"file": ("big.docx", b"x" * 100, "application/octet-stream")},
            form_data={"user_email": "test@test.com", "tile_name": "X", "prompt_id": "1"},
        )
        resp = self._get_api_function()(req)
        assert resp.status_code == 413
        body = json.loads(resp.get_body())
        assert body["error"]["code"] == "FILE_TOO_LARGE"

    def test_extraction_failure_unsupported_format(self, monkeypatch):
        """Unsupported file format error maps to 415."""
        from blueprints import bp_sharepoint

        schema = {"sections": [{"id": "base", "fields": [{"id": "MPF001", "type": "text"}]}]}
        monkeypatch.setattr(bp_sharepoint, "load_prompt_schema_config", lambda tile_name, prompt_id: schema)
        monkeypatch.setattr(bp_sharepoint, "insert_upload_record", lambda **kw: None)
        monkeypatch.setattr(bp_sharepoint, "update_upload_status", lambda *a, **kw: None)
        monkeypatch.setattr(bp_sharepoint, "validate_and_extract_content",
                            lambda *a, **kw: {"success": False, "error": "File format '.txt' is not supported."})

        req = self._build_request(
            files={"file": ("test.txt", b"hello", "text/plain")},
            form_data={"user_email": "test@test.com", "tile_name": "X", "prompt_id": "1"},
        )
        resp = self._get_api_function()(req)
        assert resp.status_code == 415
        body = json.loads(resp.get_body())
        assert body["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    def test_extraction_generic_failure(self, monkeypatch):
        """Generic extraction failure maps to 400."""
        from blueprints import bp_sharepoint

        schema = {"sections": [{"id": "base", "fields": [{"id": "MPF001", "type": "text"}]}]}
        monkeypatch.setattr(bp_sharepoint, "load_prompt_schema_config", lambda tile_name, prompt_id: schema)
        monkeypatch.setattr(bp_sharepoint, "insert_upload_record", lambda **kw: None)
        monkeypatch.setattr(bp_sharepoint, "update_upload_status", lambda *a, **kw: None)
        monkeypatch.setattr(bp_sharepoint, "validate_and_extract_content",
                            lambda *a, **kw: {"success": False, "error": "Document contains no readable text."})

        req = self._build_request(
            files={"file": ("test.docx", b"fake", "application/octet-stream")},
            form_data={"user_email": "test@test.com", "tile_name": "X", "prompt_id": "1"},
        )
        resp = self._get_api_function()(req)
        assert resp.status_code == 400
        body = json.loads(resp.get_body())
        assert body["error"]["code"] == "VALIDATION_ERROR"

    # --- Successful extraction path ---

    def test_success_returns_extraction_result(self, monkeypatch):
        """Successful extraction returns 200 with values and instanceCounts."""
        from blueprints import bp_sharepoint
        import threading

        schema = {"sections": [{"id": "base", "fields": [{"id": "MPF001", "type": "text"}]}]}
        mock_result = {
            "success": True,
            "values": {"MPF001": "Test value", "MPF002": "", "MPF003": "", "MPF004": "",
                        "MPF005": [{"company": "", "positioning": "", "ms_wins": ""}], "MPF006": ""},
            "instanceCounts": {"pillar": 0},
        }

        monkeypatch.setattr(bp_sharepoint, "load_prompt_schema_config", lambda tile_name, prompt_id: schema)
        monkeypatch.setattr(bp_sharepoint, "insert_upload_record", lambda **kw: None)
        monkeypatch.setattr(bp_sharepoint, "update_upload_status", lambda *a, **kw: None)
        monkeypatch.setattr(bp_sharepoint, "validate_and_extract_content", lambda *a, **kw: mock_result)

        # Mock threading.Thread to avoid actual SharePoint upload
        class FakeThread:
            def __init__(self, **kwargs):
                pass
            def start(self):
                pass
            def join(self, timeout=None):
                pass
            def is_alive(self):
                return False

        monkeypatch.setattr(threading, "Thread", FakeThread)

        req = self._build_request(
            files={"file": ("test.docx", b"fake doc content", "application/octet-stream")},
            form_data={"user_email": "test@test.com", "tile_name": "Optimize", "prompt_id": "10"},
        )
        resp = self._get_api_function()(req)
        assert resp.status_code == 200
        body = json.loads(resp.get_body())
        assert body["success"] is True
        assert "values" in body
        assert "instanceCounts" in body
        assert body["values"]["MPF001"] == "Test value"

    def test_success_triggers_background_upload(self, monkeypatch):
        """Successful extraction triggers a background thread for SharePoint upload."""
        from blueprints import bp_sharepoint
        import threading

        schema = {"sections": [{"id": "base", "fields": [{"id": "MPF001", "type": "text"}]}]}
        mock_result = {"success": True, "values": {"MPF001": "x"}, "instanceCounts": {"pillar": 0}}

        monkeypatch.setattr(bp_sharepoint, "load_prompt_schema_config", lambda tile_name, prompt_id: schema)
        monkeypatch.setattr(bp_sharepoint, "insert_upload_record", lambda **kw: None)
        monkeypatch.setattr(bp_sharepoint, "update_upload_status", lambda *a, **kw: None)
        monkeypatch.setattr(bp_sharepoint, "validate_and_extract_content", lambda *a, **kw: mock_result)

        thread_started = {"called": False}

        class TrackingThread:
            def __init__(self, **kwargs):
                self.target = kwargs.get("target")
                self.args = kwargs.get("args")
            def start(self):
                thread_started["called"] = True
            def join(self, timeout=None):
                pass
            def is_alive(self):
                return False

        monkeypatch.setattr(threading, "Thread", TrackingThread)

        req = self._build_request(
            files={"file": ("test.docx", b"content", "application/octet-stream")},
            form_data={"user_email": "test@test.com", "tile_name": "X", "prompt_id": "1"},
        )
        self._get_api_function()(req)
        assert thread_started["called"], "Background upload thread should have been started"

    # --- Exception handling ---

    def test_internal_error_returns_500(self, monkeypatch):
        """Unexpected exception returns 500 INTERNAL_SERVER_ERROR."""
        from blueprints import bp_sharepoint

        def _raise_db_error(tile_name, prompt_id):
            raise RuntimeError("DB connection lost")
        monkeypatch.setattr(bp_sharepoint, "load_prompt_schema_config", _raise_db_error)

        req = self._build_request(
            files={"file": ("test.docx", b"fake", "application/octet-stream")},
            form_data={"user_email": "test@test.com", "tile_name": "X", "prompt_id": "1"},
        )
        resp = self._get_api_function()(req)
        assert resp.status_code == 500
        body = json.loads(resp.get_body())
        assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"

    def test_db_insert_failure_still_returns_500(self, monkeypatch):
        """If insert_upload_record raises, endpoint returns 500."""
        from blueprints import bp_sharepoint

        schema = {"sections": [{"id": "base", "fields": [{"id": "MPF001", "type": "text"}]}]}
        monkeypatch.setattr(bp_sharepoint, "load_prompt_schema_config", lambda tile_name, prompt_id: schema)
        def _raise_sql_error(**kw):
            raise RuntimeError("SQL timeout")
        monkeypatch.setattr(bp_sharepoint, "insert_upload_record", _raise_sql_error)

        req = self._build_request(
            files={"file": ("test.docx", b"content", "application/octet-stream")},
            form_data={"user_email": "test@test.com", "tile_name": "X", "prompt_id": "1"},
        )
        resp = self._get_api_function()(req)
        assert resp.status_code == 500


# ══════════════════════════════════════════════════════════════
# UNIT TESTS — validate_and_extract_content function directly
# ══════════════════════════════════════════════════════════════

@pytest.mark.unit
class TestValidateAndExtractContentFunction:
    """Unit tests for the validate_and_extract_content utility function."""

    def test_file_too_large_returns_error(self):
        """Files > 30MB are rejected."""
        from utils.utils_sharepoint import validate_and_extract_content

        large_content = b"x" * (31 * 1024 * 1024)  # 31MB
        result = validate_and_extract_content(large_content, "big.docx", schema_config={"sections": []})
        assert result["success"] is False
        assert "30MB" in result["error"]

    def test_unsupported_extension_returns_error(self):
        """Unsupported file extensions are rejected."""
        from utils.utils_sharepoint import validate_and_extract_content

        result = validate_and_extract_content(b"content", "readme.txt", schema_config={"sections": []})
        assert result["success"] is False
        assert "not supported" in result["error"]

    def test_csv_extension_returns_error(self):
        """CSV files are rejected."""
        from utils.utils_sharepoint import validate_and_extract_content

        result = validate_and_extract_content(b"a,b,c", "data.csv", schema_config={"sections": []})
        assert result["success"] is False

    def test_supported_extensions_accepted(self):
        """PDF, DOCX, XLSX extensions pass the extension check (may fail at OCR stage)."""
        from utils.utils_sharepoint import SUPPORTED_EXTENSIONS

        assert ".pdf" in SUPPORTED_EXTENSIONS
        assert ".docx" in SUPPORTED_EXTENSIONS
        assert ".xlsx" in SUPPORTED_EXTENSIONS
