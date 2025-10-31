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
    params["chat_session_id"] = "test-parallel-" + str(uuid.uuid4())
    params["row_key"] = "test-parallel-" + str(uuid.uuid4())
    payload["parameters"] = params

    return payload
