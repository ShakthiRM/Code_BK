import logging
import uuid
from copy import deepcopy

TESTING_KEYS = ["test_num", "status","status_percentage","latency","llm_logs"]

# ---------- LOGGING ----------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(threadName)s] Test %(test_num)s - %(message)s",
    datefmt="%H:%M:%S"
)

# ---------- HELPERS ----------
def make_payload(base_payload: dict):
    """Clone the base payload and inject unique session IDs."""
    payload = deepcopy(base_payload)
    params = payload.get("parameters", {})
    params["chat_session_id"] = "test-parallel-" + str(uuid.uuid4())
    params["row_key"] = "test-parallel-" + str(uuid.uuid4())
    payload["parameters"] = params

    return payload
