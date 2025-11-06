import logging
import uuid
from copy import deepcopy
import numpy as np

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


def calculate_latency_metrics(results):

    if results:
        # 1. Extract latencies into a NumPy array
        latencies = np.array([r["latency"] for r in results])

        # 2. Calculate statistics
        avg_latency = round(np.mean(latencies), 2)
        min_latency = round(np.min(latencies), 2)
        max_latency = round(np.max(latencies), 2)

        # Calculate percentiles (P25, P50, P75, P95, P99)
        percentiles_to_calc = [25, 50, 75, 95, 99]
        percentile_values = np.percentile(latencies, percentiles_to_calc)
        
        # Round percentiles to 2 decimal places and map to labels
        p_stats = {
            f"P{p}": round(v, 2)
            for p, v in zip(percentiles_to_calc, percentile_values)
        }

        # 3. Format the output string
        stats = {
            "summary": {
            "min": min_latency,
            "average": avg_latency,
            "max": max_latency
            },
            "percentiles": {
                "P25": p_stats['P25'],
                "P50": p_stats['P50'],
                "P75": p_stats['P75'],
                "P95": p_stats['P95'],
                "P99": p_stats['P99']
            }
        }
        
        result = stats
    else:
        result = None

    return result