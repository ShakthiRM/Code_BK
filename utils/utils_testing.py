import logging
import requests
import uuid
import os
import threading
import time
from copy import deepcopy

# ---------- LOGGING ----------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(threadName)s] Test %(test_num)s - %(message)s",
    datefmt="%H:%M:%S"
)


# ---------- DEFAULT PAYLOADS ----------
from tests.test_data import (
    TEST_AUDIENCE_ROW_KEY,
    load_test_query,TEST_PROMPTFLOW_PARAMS
)

DEFAULT_PAYLOADS = {
    "prod": {
        "parameters": {
            "query": load_test_query(),
            "audience_row_key": TEST_AUDIENCE_ROW_KEY,
            "user_email": "health-check@system.test",
            "audience_selected": "BDM",
            "tasks": "create",
            "task_type": "Blank Workbook",
            "rag_index": "97",
            "no_of_iterations": "1",
            "question_type": "Non-Iterative",
            "questionType_reason": "Default Routing",
            "feedback": "",
            "user_name": "Health Check System",
            "audience_id": "bdm",
            "prompt_version": 1
        }
    },
    "staging": TEST_PROMPTFLOW_PARAMS
}


# ---------- HELPERS ----------
def make_payload(base_payload: dict):
    """Clone the base payload and inject unique session IDs."""
    payload = deepcopy(base_payload)
    params = payload.get("parameters", {})
    params["chat_session_id"] = str(uuid.uuid4())
    params["row_key"] = str(uuid.uuid4())
    payload["parameters"] = params

    return payload


def run_test(test_num: int, function_url: str, base_payload: dict):
    """Run a single test and return results."""
    threading.current_thread().name = f"Worker-{test_num}"
    test_payload = make_payload(base_payload)

    log = lambda msg: logging.info(msg, extra={"test_num": test_num})

    result = {
        "test_num": test_num,
        "chat_session_id": test_payload["parameters"]["chat_session_id"],
        "row_key": test_payload["parameters"]["row_key"],
        "status": "FAILED",
        "llm_url": None,
        "latency": None,
        "error": None,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
    }

    try:
        start_time = time.time()
        response = requests.post(function_url, json=test_payload)
        elapsed_time = time.time() - start_time
        result["latency"] = round(elapsed_time, 2)

        if response.status_code == 200:
            data = response.json()
            if data.get("status", "").lower() != "failed":
                result["status"] = "SUCCESS"
                result["llm_url"] = data.get("llm_url")
                log(f"SUCCESS | {elapsed_time:.2f}s")
            else:
                result["error"] = data.get("llm_error_message", "No error message")
                log(f"FAILED | {result['error']}")
        else:
            result["error"] = f"HTTP {response.status_code}"
            log(f"FAILED | HTTP {response.status_code}")

    except Exception as e:
        result["error"] = str(e)
        log(f"FAILED | Exception: {e}")

    return result


