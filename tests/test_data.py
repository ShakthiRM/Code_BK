"""
Test data fixtures for health check endpoints.

This module contains minimal test data for validating critical functions:
- promptflow
- generate_followup

The data is designed to be lightweight and fast to execute.
"""

import os
from utils.utils_openai import get_task_config

model_selected, _ = get_task_config(task='response')

# Load the test query from file
def load_test_query():
    """Load test query from test_prompt.txt file."""
    test_prompt_path = os.path.join(os.path.dirname(__file__), 'test_prompt.txt')
    try:
        with open(test_prompt_path, 'r') as f:
            return f.read()
    except FileNotFoundError:
        # Fallback to a simple query if file not found
        return "Testing --- What are the key features developers should know about AI services?"

# Test audience/persona row keys - should exist in your PersonaListGet table
# Update these to match valid RowKeys in your database
TEST_AUDIENCE_ROW_KEY_BDM = "64e96480-2588-4963-a870-575f5e0b606d"
TEST_AUDIENCE_ROW_KEY_ITDM = "532d45c4-16d5-475d-9851-d289491e4307"

# Backward-compat alias used by followup params
TEST_AUDIENCE_ROW_KEY = TEST_AUDIENCE_ROW_KEY_BDM

# Test parameters for single-audience promptflow
TEST_PROMPTFLOW_PARAMS_SINGLE = {
    "parameters": {
        "query": load_test_query(),
        "audiences_list": [
            {
                "audience_row_key": TEST_AUDIENCE_ROW_KEY_BDM,
                "audience_id": "bdm",
                "audience_selected": "BDM"
            }
        ],
        "user_email": "health-check@system.test",
        "user_name": "Health Check System",
        "tasks": "create",
        "chat_session_id": "",  # populated per-run with unique UUID
        "row_key": "",          # populated per-run with unique UUID
        "task_type": "Blank Workbook",
        "no_of_iterations": "1",
        "prompt_version": 1,
        "model_selected": model_selected,
        "feedback": "",
        "need_followup": False  # Skip followup in promptflow test for speed
    }
}

# Test parameters for multi-audience promptflow (BDM + ITDM)
TEST_PROMPTFLOW_PARAMS_MULTI = {
    "parameters": {
        "query": load_test_query(),
        "audiences_list": [
            {
                "audience_row_key": TEST_AUDIENCE_ROW_KEY_BDM,
                "audience_id": "bdm",
                "audience_selected": "BDM"
            },
            {
                "audience_row_key": TEST_AUDIENCE_ROW_KEY_ITDM,
                "audience_id": "itdm",
                "audience_selected": "ITDM"
            }
        ],
        "user_email": "health-check@system.test",
        "user_name": "Health Check System",
        "tasks": "create",
        "chat_session_id": "",  # populated per-run with unique UUID
        "row_key": "",          # populated per-run with unique UUID
        "task_type": "Blank Workbook",
        "no_of_iterations": "1",
        "prompt_version": 1,
        "model_selected": model_selected,
        "feedback": "",
        "need_followup": False
    }
}

# Backward-compat alias
TEST_PROMPTFLOW_PARAMS = TEST_PROMPTFLOW_PARAMS_SINGLE

# Test parameters for generate_followup
TEST_FOLLOWUP_PARAMS = {
    "row_key": "health-check-followup-row",
    "chat_session_id": "health-check-session",
    "user_email": "health-check@system.test",
    "query": load_test_query(),
    "response_unformatted": """Developers should be aware of these key AI service features:

1. **Natural Language Processing**: Advanced text understanding and generation capabilities
2. **Computer Vision**: Image and video analysis with high accuracy
3. **Machine Learning Models**: Pre-trained models ready for deployment
4. **Scalability**: Cloud-based infrastructure that scales automatically
5. **API Integration**: Easy-to-use REST APIs for quick integration

These features enable developers to build intelligent applications efficiently.""",
    "audience_selected": "Developers",
    "task_type": "Blank Workbook",
    "conversation": "",
    "audience_row_key": TEST_AUDIENCE_ROW_KEY,
    "prompt_version": 1
}

# Expected validation criteria (updated for multi-audience response format)
EXPECTED_RESPONSE_CRITERIA = {
    "min_length": 50,  # Response should be at least 50 characters
    "max_length": 50000,  # Response should not exceed 50k characters
    "required_fields": ["row_key", "chat_session_id", "responses", "followup_questions"],
    "response_fields": ["audience_row_key", "audience_id", "audience_selected", "reply", "llm_url"]
}

EXPECTED_FOLLOWUP_CRITERIA = {
    "num_questions": 3, 
    "required_fields": ["status", "followup_questions", "generated_title"],
    "question_fields": ["title", "Question"]
}

# Health check email configuration
HEALTH_CHECK_EMAIL_RECIPIENTS = [
      "v-senallappa@microsoft.com",
      "v-sabirami@microsoft.com",
      "v-kmosha@microsoft.com",
      "v-jshubham@microsoft.com",
      "v-sanjuyadav@microsoft.com",
    "v-njailwal@microsoft.com",
      "v-makarthika@microsoft.com",
      "v-cdhole@microsoft.com",
]

# Performance thresholds (in seconds)
# Operations exceeding these thresholds will be flagged as "slow"
LATENCY_THRESHOLDS = {
    "database": 3.0,              # Database queries should complete within 3 seconds
    "openai_embedding": 5,        # Embedding API calls should complete within 5 seconds
    "openai_llm": 5,              # LLM API calls should complete within 5 seconds
    "promptflow_single": 40,      # Single-audience end-to-end pipeline
    "promptflow_multi": 60,       # Multi-audience end-to-end pipeline
    "generate_followup": 25,      # Follow-up generation should complete within 25 seconds
    "document_processing": 60     # Document extraction should complete within 60 seconds
}

# Test configuration for OpenAI instances
# Set to True to test all instances, False to test only one random instance
TEST_ALL_OPENAI_INSTANCES = True

# Number of promptflow test runs per category (single-audience and multi-audience)
HEALTH_CHECK_NUM_RUNS = 3

# Expected structure of the dict returned by run_all_health_checks()
EXPECTED_HEALTH_CHECK_STRUCTURE = {
    "top_level_fields": ["timestamp", "overall_status", "trigger", "summary", "checks"],
    "summary_fields": ["total_checks", "passed", "failed", "avg_latency"],
    "check_fields": ["category", "instance", "status", "latency_seconds", "is_slow"],
    "valid_statuses": ["healthy", "unhealthy", "slow"],
    "valid_categories": ["database", "openai_llm", "openai_embedding", "promptflow_single", "promptflow_multi", "generate_followup", "document_processing", "audience_testing", "task_testing"],
}

# Document processing health check configuration
TEST_DOCUMENT_PROCESSING_PARAMS = {
    "tile_name": "Optimize",
    "prompt_id": "10",
    "test_file": "tests/test_mpfsample.docx",
    "max_pages": 10,
}

EXPECTED_DOCUMENT_PROCESSING_CRITERIA = {
    "required_fields": ["success", "values", "instanceCounts"],
}

# Audience Testing health check configuration
# Static query used to test each sub-audience during health checks
AUDIENCE_TEST_QUERY = "What are the top 3 key messaging points for this audience?"

# Latency threshold for individual audience test (lightweight LLM call)
LATENCY_THRESHOLDS["audience_testing"] = 15.0

# Max parallel workers for audience testing (all audiences tested concurrently, round-robin across regions)
AUDIENCE_TEST_MAX_WORKERS = 40

# Minimum response length expected from audience test
AUDIENCE_TEST_MIN_RESPONSE_LENGTH = 20

# Task Testing health check configuration
# Latency threshold for the entire task testing phase
LATENCY_THRESHOLDS["task_testing"] = 120.0

# Max parallel workers for task testing (all tasks tested concurrently, round-robin across regions)
TASK_TEST_MAX_WORKERS = 20

# Minimum response length expected from task test
TASK_TEST_MIN_RESPONSE_LENGTH = 20

# TileNames to include in task testing (Create and Optimize)
TASK_TEST_TILE_NAMES = ["create", "Optimize"]
