"""
Health check utilities for testing critical functions.

This module contains the core health check logic used by both the API endpoint
and the timer trigger.
"""

import logging
import time
import json
import os
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def run_all_health_checks(trigger="manual"):
    """
    Run all health checks with multi-instance testing and latency tracking.

    Args:
        trigger: "manual" or "timer" to indicate how the check was triggered

    Returns:
        dict: Health check results in standardized format for email and API responses
    """
    from tests.test_data import (
        TEST_PROMPTFLOW_PARAMS,
        TEST_FOLLOWUP_PARAMS,
        EXPECTED_RESPONSE_CRITERIA,
        EXPECTED_FOLLOWUP_CRITERIA,
        LATENCY_THRESHOLDS,
        TEST_ALL_OPENAI_INSTANCES,
        HEALTH_CHECK_EMAIL_RECIPIENTS
    )
    from utils.utils_connections import get_sql_connection
    from utils.utils_openai import AzOAImodels,get_llm_instance,model_selected
    from utils.utils_chat import prepare_query, format_conversation, run_marketingMessagesRAGSimple, generate_followup_questions
    from utils.utils_email import send_health_check_email

    health_results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "overall_status": "healthy",
        "trigger": trigger,
        "summary": {
            "total_checks": 0,
            "passed": 0,
            "failed": 0,
            "avg_latency": 0.0
        },
        "checks": []
    }

    all_latencies = []

    # Test 1: Database Connectivity
    logger.info("[HEALTH CHECK] Testing database connectivity...")
    start_time = time.time()
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.fetchone()
        cursor.close()
        conn.close()

        latency = time.time() - start_time
        all_latencies.append(latency)
        is_slow = latency > LATENCY_THRESHOLDS["database"]

        health_results["checks"].append({
            "category": "database",
            "instance": "AMA Database",
            "status": "healthy",
            "latency_seconds": latency,
            "endpoint": "",
            "details": "Connection successful",
            "is_slow": is_slow
        })
        logger.info(f"[HEALTH CHECK] OK Database: OK ({latency:.3f}s)")
        health_results["summary"]["passed"] += 1

    except Exception as e:
        latency = time.time() - start_time
        all_latencies.append(latency)
        health_results["checks"].append({
            "category": "database",
            "instance": "AMA Database",
            "status": "unhealthy",
            "latency_seconds": latency,
            "endpoint": "",
            "details": "",
            "error": str(e),
            "is_slow": False
        })
        logger.error(f"[HEALTH CHECK] FAIL Database FAILED: {e}")
        health_results["overall_status"] = "unhealthy"
        health_results["summary"]["failed"] += 1

    health_results["summary"]["total_checks"] += 1

    # Test 2: OpenAI Instances - Loop through ALL instances
    logger.info("[HEALTH CHECK] Testing Azure OpenAI instances...")
    



    # Determine how many instances to test
    num_llm_instances = len(AzOAImodels.get(model_selected, []))
    num_embed_instances = len(AzOAImodels.get("embedding", []))

    if TEST_ALL_OPENAI_INSTANCES:
        llm_instances_to_test = range(num_llm_instances) if num_llm_instances > 0 else [0]
        embed_instances_to_test = range(num_embed_instances) if num_embed_instances > 0 else [0]
    else:
        llm_instances_to_test = [0]  # Test only first instance
        embed_instances_to_test = [0]

    # Test LLM instances
    for instance_idx in llm_instances_to_test:
        logger.info(f"[HEALTH CHECK] Testing LLM instance {instance_idx}...")
        start_time = time.time()
        try:
            llm, _, llm_endpoint, _ = get_llm_instance(
                selected_instance=instance_idx,
                maxTokens=100
            )

            # Test LLM with simple completion
            _ = llm.complete("Say 'OK' if you can read this.")

            latency = time.time() - start_time
            all_latencies.append(latency)
            is_slow = latency > LATENCY_THRESHOLDS["openai_llm"]

            # Extract region/location from endpoint if possible
            endpoint_parts = llm_endpoint.split("//")[-1].split(".")[0]

            health_results["checks"].append({
                "category": "openai_llm",
                "instance": f"{model_selected} Instance {instance_idx} ({endpoint_parts})",
                "status": "healthy",
                "latency_seconds": latency,
                "endpoint": llm_endpoint,
                "details": "openai test successful",
                "is_slow": is_slow
            })
            logger.info(f"[HEALTH CHECK] OK LLM instance {instance_idx}: OK ({latency:.3f}s)")
            health_results["summary"]["passed"] += 1

        except Exception as e:
            latency = time.time() - start_time
            all_latencies.append(latency)
            health_results["checks"].append({
                "category": "openai_llm",
                "instance": f"{model_selected} Instance {instance_idx}",
                "status": "unhealthy",
                "latency_seconds": latency,
                "endpoint": "",
                "details": "",
                "error": str(e),
                "is_slow": False
            })
            logger.error(f"[HEALTH CHECK] FAIL LLM instance {instance_idx} FAILED: {e}")
            health_results["overall_status"] = "unhealthy"
            health_results["summary"]["failed"] += 1

        health_results["summary"]["total_checks"] += 1

    # Test Embedding instances
    for instance_idx in embed_instances_to_test:
        logger.info(f"[HEALTH CHECK] Testing Embedding instance {instance_idx}...")
        start_time = time.time()
        try:
            _, embed_model, _, embed_endpoint = get_llm_instance(
                selected_instance=instance_idx,
                maxTokens=100
            )

            # Test embedding
            _ = embed_model.get_text_embedding("Health check test")

            latency = time.time() - start_time
            all_latencies.append(latency)
            is_slow = latency > LATENCY_THRESHOLDS["openai_embedding"]

            endpoint_parts = embed_endpoint.split("//")[-1].split(".")[0]

            health_results["checks"].append({
                "category": "openai_embedding",
                "instance": f"Embedding Instance {instance_idx} ({endpoint_parts})",
                "status": "healthy",
                "latency_seconds": latency,
                "endpoint": embed_endpoint,
                "details": "Embedding test successful",
                "is_slow": is_slow
            })
            logger.info(f"[HEALTH CHECK] OK Embedding instance {instance_idx}: OK ({latency:.3f}s)")
            health_results["summary"]["passed"] += 1

        except Exception as e:
            latency = time.time() - start_time
            all_latencies.append(latency)
            health_results["checks"].append({
                "category": "openai_embedding",
                "instance": f"Embedding Instance {instance_idx}",
                "status": "unhealthy",
                "latency_seconds": latency,
                "endpoint": "",
                "details": "",
                "error": str(e),
                "is_slow": False
            })
            logger.error(f"[HEALTH CHECK] FAIL Embedding instance {instance_idx} FAILED: {e}")
            health_results["overall_status"] = "unhealthy"
            health_results["summary"]["failed"] += 1

        health_results["summary"]["total_checks"] += 1

    # Test 3: Promptflow Function
    logger.info("[HEALTH CHECK] Testing promptflow function...")
    start_time = time.time()
    try:
        query = prepare_query(
            TEST_PROMPTFLOW_PARAMS['query'],
            TEST_PROMPTFLOW_PARAMS['task_type'],
            TEST_PROMPTFLOW_PARAMS
        )

        chat_history = []
        res_format_conversation,trimmed_conversation = format_conversation(
            history=chat_history
        )

        res_llm_response = run_marketingMessagesRAGSimple(
            audience_row_key=TEST_PROMPTFLOW_PARAMS['audience_row_key'],
            query=query,
            conversation=trimmed_conversation,
            no_of_iterations=1,
            prompt_version=TEST_PROMPTFLOW_PARAMS['prompt_version'],
        )

        response_text = res_llm_response.get("reply", "")

        if not response_text or len(response_text) < EXPECTED_RESPONSE_CRITERIA["min_length"]:
            raise ValueError(f"Response too short: {len(response_text)} characters")

        if "Error" in response_text or "error" in response_text:
            raise ValueError(f"Error in response: {response_text[:200]}")

        latency = time.time() - start_time
        all_latencies.append(latency)
        is_slow = latency > LATENCY_THRESHOLDS["promptflow"]

        health_results["checks"].append({
            "category": "promptflow",
            "instance": "End-to-End promptflow Pipeline",
            "status": "healthy",
            "latency_seconds": latency,
            "endpoint": res_llm_response.get("aoai_endpoint", ""),
            "details": f"Generated {len(response_text)} chars response",
            "is_slow": is_slow
        })
        logger.info(f"[HEALTH CHECK] OK Promptflow: OK ({latency:.3f}s, {len(response_text)} chars)")
        health_results["summary"]["passed"] += 1

    except Exception as e:
        latency = time.time() - start_time
        all_latencies.append(latency)
        health_results["checks"].append({
            "category": "promptflow",
            "instance": "End-to-End promptflow Pipeline",
            "status": "unhealthy",
            "latency_seconds": latency,
            "endpoint": "",
            "details": "",
            "error": str(e),
            "is_slow": False
        })
        logger.error(f"[HEALTH CHECK] FAIL Promptflow FAILED: {e}")
        health_results["overall_status"] = "unhealthy"
        health_results["summary"]["failed"] += 1

    health_results["summary"]["total_checks"] += 1

    # Test 4: Generate Followup Function
    logger.info("[HEALTH CHECK] Testing generate_followup function...")
    start_time = time.time()
    try:
        generated_title, followup_questions, _ = generate_followup_questions(
            query=TEST_FOLLOWUP_PARAMS['query'],
            response=TEST_FOLLOWUP_PARAMS['response_unformatted'],
            audience=TEST_FOLLOWUP_PARAMS['audience_selected'],
            task_type=TEST_FOLLOWUP_PARAMS['task_type'],
            conversation=TEST_FOLLOWUP_PARAMS['conversation'],
            audience_key=TEST_FOLLOWUP_PARAMS['audience_row_key'],
            prompt_version=TEST_FOLLOWUP_PARAMS['prompt_version']
        )

        if not isinstance(followup_questions, list):
            raise ValueError("Follow-up questions should be a list")

        if len(followup_questions) != EXPECTED_FOLLOWUP_CRITERIA["num_questions"]:
            raise ValueError(f"Expected {EXPECTED_FOLLOWUP_CRITERIA['num_questions']} questions, got {len(followup_questions)}")

        for i, question in enumerate(followup_questions):
            if not isinstance(question, dict):
                raise ValueError(f"Question {i} should be a dictionary")
            for field in EXPECTED_FOLLOWUP_CRITERIA["question_fields"]:
                if field not in question:
                    raise ValueError(f"Question {i} missing field: {field}")

        latency = time.time() - start_time
        all_latencies.append(latency)
        is_slow = latency > LATENCY_THRESHOLDS["generate_followup"]

        health_results["checks"].append({
            "category": "generate_followup",
            "instance": "Follow-up Generation",
            "status": "healthy",
            "latency_seconds": latency,
            "endpoint": "",
            "details": f"Generated title: '{generated_title}', {len(followup_questions)} questions",
            "is_slow": is_slow
        })
        logger.info(f"[HEALTH CHECK] OK Generate followup: OK ({latency:.3f}s, title: {generated_title})")
        health_results["summary"]["passed"] += 1

    except Exception as e:
        latency = time.time() - start_time
        all_latencies.append(latency)
        health_results["checks"].append({
            "category": "generate_followup",
            "instance": "Follow-up Generation",
            "status": "unhealthy",
            "latency_seconds": latency,
            "endpoint": "",
            "details": "",
            "error": str(e),
            "is_slow": False
        })
        logger.error(f"[HEALTH CHECK] FAIL Generate followup FAILED: {e}")
        health_results["overall_status"] = "unhealthy"
        health_results["summary"]["failed"] += 1

    health_results["summary"]["total_checks"] += 1

    # Calculate average latency
    if all_latencies:
        health_results["summary"]["avg_latency"] = sum(all_latencies) / len(all_latencies)

    # Send email report
    if HEALTH_CHECK_EMAIL_RECIPIENTS:
        try:
            logger.info(f"[HEALTH CHECK] Sending email report to {len(HEALTH_CHECK_EMAIL_RECIPIENTS)} recipients...")
            email_result = send_health_check_email(HEALTH_CHECK_EMAIL_RECIPIENTS, health_results)
            logger.info(f"[HEALTH CHECK] Email result: {email_result.get('status')}")
        except Exception as e:
            logger.error(f"[HEALTH CHECK] Failed to send email: {e}")

    return health_results
