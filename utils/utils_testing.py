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
query = """You are a Marketing Manager creating a high-performing email campaign. The goal is to generate benefit-led, audience-relevant messaging for Microsoft 365 Copilot. Product Name: Microsoft 365 Copilot Product Description: Microsoft 365 Copilot is your AI-powered assistant built into Word, Excel, PowerPoint, Outlook, and Teams. It helps you write, summarize, analyze, and create content faster, so you can save time, boost productivity, and focus on what matters most—directly within the apps you already use Product Benefits: It helps you write, summarize, analyze, and create content faster, so you can save time, boost productivity, and focus on what matters most—directly within the apps you already use. Step 1 – Create Core Email Campaign Content Develop the main campaign elements: Subject line, headline, subhead (optional), body copy, and CTA. Ensure content follows marketing best practices: Benefit-led messaging Clear value proposition Scan-friendly formatting Incorporates target audience pain points and ROI messaging Step 2 – Generate A/B Test Variations For each content element (subject line, headline, body, CTA), create 2–3 alternative versions. Vary style, tone, or focus based on available insights. Possible approaches include: Outcome-focused benefit: Emphasize what the user gains (e.g., saves time, improves efficiency, simplifies work) Functional/productivity use case: Highlight how a tool, app, or service helps accomplish tasks or achieve goals faster Trust or credibility emphasis: Reassure users about safety, security, reliability, or expertise Keep character limits, clarity, and readability in mind. Step 3 – Evaluation Table Score each variation (1–10) on: Appeal, Relevance, Clarity, Effectiveness. Include columns for: Pros Cons Recommendation Refined Version Why Refined Version is Better Output Table: Message Type Original Message Appeal (1–10): Is it engaging and attention-grabbing? Relevance (1–10): Does it speak to user needs or challenges? Clarity (1–10): Is the message simple, easy to understand, and free of jargon? Effectiveness (1–10): Overall ability to meet the goal of driving awareness, adoption, and business impact Total Score Pro Con Recommendation Refined Version Why Refined Version is Better Step 4 – Thematic Summary Highlight: Recurring strengths across content elements Summarize top-ranked variations and recommend a final email copy combining the best-performing elements Step 5 – Recommended Final Email Copy Combine the top-performing headline, body, and CTA into a single deployment-ready email Ensure it is benefit-led, clear, and in-app relevant Additional Guidelines: Use marketing best practices and benefit-focused language throughout Keep messaging aligned with the overall campaign and product value proposition Ensure clarity, relevance, and appeal are maximized Provide output in a table format for A/B evaluation and a clear final recommended email"""


DEFAULT_PAYLOADS = {
    "prod": {
        "parameters": {
            "query": query,
            "audience_row_key": "532d45c4-16d5-475d-9851-d289491e4307",
            "user_email": "v-jshubham@microsoft.com",
            "audience_selected": "ITDM",
            "tasks": "create",
            "task_type": "Create Email Campaign",
            "rag_index": "97",
            "no_of_iterations": "1",
            "question_type": "Non-Iterative",
            "questionType_reason": "Default Routing",
            "feedback": "test feedback",
            "user_name": "J Shridhar Shridhar",
            "audience_id": "itdm",
            "prompt_version": 1
        }
    },
    "staging": {
        "parameters": {
            "query": query,
            "audiences_list": [
                {
                    "audience_row_key": "532d45c4-16d5-475d-9851-d289491e4307",
                    "audience_id": "itdm",
                    "audience_selected": "ITDM"
                }
            ],
            "user_email": "v-jshubham@microsoft.com",
            "user_name": "J Shridhar Shubham",
            "task_type": "Create Email Campaign",
            "tasks": "create",
            "model_selected": "gpt-4.1",
            "rag_index": "97",
            "no_of_iterations": "1",
            "question_type": "Non-Iterative",
            "questionType_reason": "Default Routing",
            "feedback": "test feedback",
            "prompt_version": 1
        }
    }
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


