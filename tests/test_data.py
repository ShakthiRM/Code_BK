"""
Test data fixtures for health check endpoints.

This module contains minimal test data for validating critical functions:
- promptflow
- generate_followup

The data is designed to be lightweight and fast to execute.
"""

# Test audience/persona row key - should exist in your PersonaListGet table
# Update this to match a valid RowKey in your database
TEST_AUDIENCE_ROW_KEY = "64e96480-2588-4963-a870-575f5e0b606d"  

# Test parameters for promptflow
TEST_PROMPTFLOW_PARAMS = {
    "row_key": "health-check-test-row",
    "query": "Testing --- What are the key features developers should know about AI services?",
    "audience_row_key": TEST_AUDIENCE_ROW_KEY,
    "chat_session_id": "health-check-session",
    "user_email": "health-check@system.test",
    "user_name": "Health Check System",
    "no_of_iterations": 1, 
    "task_type": "Blank Workbook",
    "feedback": "",
    "audience_selected": "BDM",
    "tasks": "Health Check",
    "prompt_version": 1,
    "audience_id": "bdm",
    "blog_id": None,
    "image_id": None,
    "need_followup": False  # Skip followup in promptflow test for speed
}

# Test parameters for generate_followup
TEST_FOLLOWUP_PARAMS = {
    "row_key": "health-check-followup-row",
    "chat_session_id": "health-check-session",
    "user_email": "health-check@system.test",
    "query": "What are the key features developers should know about AI services?",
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

# Expected validation criteria
EXPECTED_RESPONSE_CRITERIA = {
    "min_length": 50,  # Response should be at least 50 characters
    "max_length": 50000,  # Response should not exceed 50k characters
    "required_fields": ["reply", "status", "row_key", "chat_session_id"],
    "success_status": ["success", "Success"]
}

EXPECTED_FOLLOWUP_CRITERIA = {
    "num_questions": 3,  # Should generate exactly 3 follow-up questions
    "required_fields": ["status", "followup_questions", "generated_title"],
    "question_fields": ["title", "Question"]
}

# Health check email configuration
HEALTH_CHECK_EMAIL_RECIPIENTS = [
    "v-senallappa@microsoft.com",  # Add your team emails here
    # "team-member-2@microsoft.com",
    # "team-member-3@microsoft.com",
]

# Performance thresholds (in seconds)
# Operations exceeding these thresholds will be flagged as "slow"
LATENCY_THRESHOLDS = {
    "database": 3.0,        # Database queries should complete within 1 second
    "openai_embedding": 10,  # Embedding API calls should complete within 3 seconds
    "openai_llm": 10,       # LLM API calls should complete within 3 seconds
    "promptflow": 40,      # Full promptflow pipeline should complete within 10 seconds
    "generate_followup": 25  # Follow-up generation should complete within 5 seconds
}

# Test configuration for OpenAI instances
# Set to True to test all instances, False to test only one random instance
TEST_ALL_OPENAI_INSTANCES = True
