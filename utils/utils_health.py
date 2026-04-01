"""
Health Check Utilities Module
==============================
This module provides comprehensive health monitoring utilities for the AMA application.

Health check utilities for testing critical functions.

This module contains the core health check logic used by both the API endpoint
and the timer trigger.

Key functionalities:
- Database connectivity testing
- Azure OpenAI LLM and Embedding instance health checks
- End-to-end RAG pipeline (Promptflow) testing with parallel runs
- Follow-up question generation testing
- AMA usage statistics collection and analysis
- Automated health check email notifications

Health Check Categories:
- Database: Azure SQL connectivity verification
- OpenAI LLM: Chat completion model availability across instances
- OpenAI Embedding: Embedding model availability across instances
- Promptflow: Full RAG pipeline with 5 parallel test runs
- Generate Followup: Follow-up question generation validation

Dependencies:
- Azure SQL Database for connectivity tests
- Azure OpenAI for LLM/embedding tests
- Azure Communication Services for email notifications
- ThreadPoolExecutor for parallel test execution
"""

import logging
import time
import json
import os
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def calculate_usage_stats(usage_data):
    """
    Calculate usage statistics from AMA usage data.
    
    Args:
        usage_data: List of dictionaries containing usage data with columns:
                   user_email, pst_time, audience_selected, latency, 
                   output_status, status, latency_seconds, llm_url, llm_logs
    
    Returns:
        dict: Statistics including total requests, average latency, 
              and counts for various status fields
    """
    if not usage_data:
        return {
            "total_requests": 0,
            "avg_latency": 0.0,
            "latency_ok": 0,
            "latency_not_ok": 0,
            "output_status_ok": 0,
            "output_status_failed": 0,
            "status_done": 0,
            "status_other": 0
        }
    
    total_requests = len(usage_data)
    latency_sum = 0.0
    latency_ok_count = 0
    latency_not_ok_count = 0
    output_ok_count = 0
    output_failed_count = 0
    status_done_count = 0
    status_other_count = 0
    
    for row in usage_data:
        # Latency statistics
        latency_seconds = row.get('latency_seconds', 0)
        if latency_seconds:
            latency_sum += latency_seconds
        
        latency_status = row.get('latency', '')
        if latency_status == 'OK':
            latency_ok_count += 1
        else:
            latency_not_ok_count += 1
        
        # Output status statistics
        output_status = row.get('output_status', '')
        if output_status == 'OK':
            output_ok_count += 1
        else:
            output_failed_count += 1
        
        # Status statistics
        status = row.get('status', '')
        if status == 'DONE':
            status_done_count += 1
        else:
            status_other_count += 1
    
    avg_latency = latency_sum / total_requests if total_requests > 0 else 0.0
    
    return {
        "total_requests": total_requests,
        "avg_latency": round(avg_latency, 3),
        "latency_ok": latency_ok_count,
        "latency_not_ok": latency_not_ok_count,
        "output_status_ok": output_ok_count,
        "output_status_failed": output_failed_count,
        "status_done": status_done_count,
        "status_other": status_other_count
    }


def run_all_health_checks(trigger="manual"):
    """
    Run all health checks with multi-instance testing and latency tracking.

    Args:
        trigger: "manual" or "timer" to indicate how the check was triggered

    Returns:
        dict: Health check results in standardized format for email and API responses
    """
    import copy
    from uuid import uuid4
    from tests.test_data import (
        TEST_PROMPTFLOW_PARAMS_SINGLE,
        TEST_PROMPTFLOW_PARAMS_MULTI,
        TEST_FOLLOWUP_PARAMS,
        EXPECTED_RESPONSE_CRITERIA,
        EXPECTED_FOLLOWUP_CRITERIA,
        LATENCY_THRESHOLDS,
        TEST_ALL_OPENAI_INSTANCES,
        HEALTH_CHECK_EMAIL_RECIPIENTS
    )
    from utils.utils_connections import get_sql_connection
    from utils.utils_openai import AzOAImodels,get_llm_chat_instance,get_llm_embed_instance,get_task_config
    from utils.utils_chat import generate_followup_questions
    from utils.utils_promptflow import promptflow_local
    from utils.utils_email import send_health_check_email

    model_selected, _ = get_task_config(task='response')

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
            llm, llm_endpoint, deployment_name = get_llm_chat_instance(
                selected_instance=instance_idx,
                maxTokens=100
            )

            # Read test prompt from file
            test_prompt_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tests", "test_prompt.txt")
            with open(test_prompt_path, 'r') as f:
                test_prompt = f.read().strip()
            
            # Test LLM with prompt from test_prompt.txt
            _ = llm.complete(test_prompt)

            latency = time.time() - start_time
            all_latencies.append(latency)
            is_slow = latency > LATENCY_THRESHOLDS["openai_llm"]

            # Extract region/location from endpoint if possible
            endpoint_parts = llm_endpoint.split("//")[-1].split(".")[0]

            health_results["checks"].append({
                "category": "openai_llm",
                "instance": f"{deployment_name} Instance {instance_idx} ({endpoint_parts})",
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
                "instance": f"{deployment_name} Instance {instance_idx}",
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
            embed_model, embed_endpoint, deployment_name = get_llm_embed_instance(
                selected_instance=instance_idx
            )

            # Test embedding
            _ = embed_model.get_text_embedding(test_prompt)

            latency = time.time() - start_time
            all_latencies.append(latency)
            is_slow = latency > LATENCY_THRESHOLDS["openai_embedding"]

            endpoint_parts = embed_endpoint.split("//")[-1].split(".")[0]

            health_results["checks"].append({
                "category": "openai_embedding",
                "instance": f"{deployment_name} Embedding Instance {instance_idx} ({endpoint_parts})",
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
                "instance": f"{deployment_name} Embedding Instance {instance_idx}",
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

    # ────────────────────────────────────────────────────────────────────
    # Helper: run a single promptflow_local call for a given test config
    # and return a standardised health-check result dict.
    # ────────────────────────────────────────────────────────────────────
    def _run_promptflow_health_test(test_params_template, label, threshold_key, expected_audiences):
        """Run promptflow_local with unique IDs and return a health-check result dict."""
        run_id = uuid4().hex[:8]
        test_params = copy.deepcopy(test_params_template)
        test_params["parameters"]["row_key"] = f"health-{label}-{run_id}"
        test_params["parameters"]["chat_session_id"] = f"health-session-{label}-{run_id}"

        class MockRequest:
            def __init__(self, json_data):
                self._json = json_data
            def get_json(self):
                return self._json

        mock_req = MockRequest(test_params)

        run_start = time.time()
        try:
            output, status_code = promptflow_local(test_num=None, req=mock_req)
            run_latency = round(time.time() - run_start, 3)

            if status_code != 200:
                raise ValueError(f"Non-200 status code returned: {status_code}")

            responses = output.get("responses", [])
            if not responses:
                raise ValueError("No responses returned")

            # Validate each audience response
            for idx, resp in enumerate(responses):
                reply = resp.get("reply", "")
                if not reply or len(reply) < EXPECTED_RESPONSE_CRITERIA["min_length"]:
                    raise ValueError(
                        f"Audience {idx} response too short: {len(reply)} chars (min {EXPECTED_RESPONSE_CRITERIA['min_length']})"
                    )

            if len(responses) != expected_audiences:
                raise ValueError(f"Expected {expected_audiences} audience responses, got {len(responses)}")

            # Aggregate word/char counts across audiences
            total_words = sum(len(r.get("reply", "").split()) for r in responses)
            total_chars = sum(len(r.get("reply", "")) for r in responses)

            # Extract latency breakdown from llm_logs if available
            latency_breakdown = {}
            llm_logs_raw = output.get("llm_logs", {})
            llm_logs = llm_logs_raw if isinstance(llm_logs_raw, dict) else {}
            if isinstance(llm_logs_raw, str):
                try:
                    llm_logs = json.loads(llm_logs_raw)
                except (json.JSONDecodeError, TypeError):
                    pass

            individual_metrics = llm_logs.get("individual_metrics", [])
            brand_metrics = llm_logs.get("brand_guidelines_metrics", {})

            if individual_metrics:
                resp_latencies = []
                for itr in individual_metrics:
                    if isinstance(itr, list):
                        for m in itr:
                            if isinstance(m, dict) and m.get("success"):
                                resp_latencies.append(m.get("response_latency_seconds", 0))
                    elif isinstance(itr, dict) and itr.get("success"):
                        resp_latencies.append(itr.get("response_latency_seconds", 0))
                if resp_latencies:
                    latency_breakdown["response_generation_avg"] = round(
                        sum(resp_latencies) / len(resp_latencies), 3
                    )

            if isinstance(brand_metrics, dict) and brand_metrics.get("brand_guidelines_success"):
                latency_breakdown["brand_guidelines"] = round(
                    brand_metrics.get("brand_guidelines_latency_seconds", 0), 3
                )

            # Check similarities_differences for multi-audience
            sim_diff = output.get("similarities_differences", "")

            is_slow = run_latency > LATENCY_THRESHOLDS[threshold_key]

            details_parts = [f"{total_words} words ({total_chars} chars) across {len(responses)} audience(s)"]
            details_parts.append(f"Latency: {run_latency:.3f}s")
            if latency_breakdown:
                breakdown_str = ", ".join(
                    f"{k.replace('_', ' ').title()}: {v}s" for k, v in latency_breakdown.items()
                )
                details_parts.append(f"Breakdown: {breakdown_str}")
            if expected_audiences > 1:
                details_parts.append(f"Similarities/Differences: {'present' if sim_diff else 'missing'}")

            result = {
                "category": f"promptflow_{label}",
                "instance": f"{'Single' if expected_audiences == 1 else 'Multi'}-Audience Pipeline",
                "status": "healthy",
                "latency_seconds": run_latency,
                "endpoint": llm_logs.get("llm_endpoints_used", [""])[0] if isinstance(llm_logs, dict) else "",
                "details": " | ".join(details_parts),
                "is_slow": is_slow,
                "latency_breakdown": latency_breakdown,
                "num_audiences": expected_audiences
            }
            return result, test_params["parameters"]["row_key"], test_params["parameters"]["chat_session_id"]

        except Exception as e:
            run_latency = round(time.time() - run_start, 3)
            result = {
                "category": f"promptflow_{label}",
                "instance": f"{'Single' if expected_audiences == 1 else 'Multi'}-Audience Pipeline",
                "status": "unhealthy",
                "latency_seconds": run_latency,
                "endpoint": "",
                "details": "",
                "error": str(e),
                "is_slow": False,
                "latency_breakdown": {},
                "num_audiences": expected_audiences
            }
            return result, test_params["parameters"]["row_key"], test_params["parameters"]["chat_session_id"]

    def _cleanup_health_check_row(row_key):
        """Delete a health-check test row from the database to avoid pollution."""
        try:
            from utils.utils_db import GAI_Responses as _table
            cleanup_conn = get_sql_connection()
            cleanup_cursor = cleanup_conn.cursor()
            cleanup_cursor.execute(f"DELETE FROM {_table} WHERE RowKey = ?", (row_key,))
            cleanup_conn.commit()
            cleanup_cursor.close()
            cleanup_conn.close()
            logger.info(f"[HEALTH CHECK] Cleaned up test row: {row_key}")
        except Exception as cleanup_err:
            logger.warning(f"[HEALTH CHECK] Failed to clean up row {row_key}: {cleanup_err}")

    # Test 3a: Single-Audience Promptflow Pipeline
    logger.info("[HEALTH CHECK] Testing single-audience promptflow pipeline...")
    pf_single_result, pf_single_row_key, _ = _run_promptflow_health_test(
        TEST_PROMPTFLOW_PARAMS_SINGLE, "single", "promptflow_single", expected_audiences=1
    )
    health_results["checks"].append(pf_single_result)
    all_latencies.append(pf_single_result["latency_seconds"])
    if pf_single_result["status"] == "healthy":
        health_results["summary"]["passed"] += 1
        logger.info(f"[HEALTH CHECK] OK Single-audience: {pf_single_result['latency_seconds']:.3f}s")
    else:
        health_results["summary"]["failed"] += 1
        health_results["overall_status"] = "unhealthy"
        logger.error(f"[HEALTH CHECK] FAIL Single-audience: {pf_single_result.get('error', 'unknown')}")
    health_results["summary"]["total_checks"] += 1

    # Clean up single-audience test row
    _cleanup_health_check_row(pf_single_row_key)

    # Test 3b: Multi-Audience Promptflow Pipeline
    logger.info("[HEALTH CHECK] Testing multi-audience promptflow pipeline...")
    pf_multi_result, pf_multi_row_key, _ = _run_promptflow_health_test(
        TEST_PROMPTFLOW_PARAMS_MULTI, "multi", "promptflow_multi", expected_audiences=2
    )
    health_results["checks"].append(pf_multi_result)
    all_latencies.append(pf_multi_result["latency_seconds"])
    if pf_multi_result["status"] == "healthy":
        health_results["summary"]["passed"] += 1
        logger.info(f"[HEALTH CHECK] OK Multi-audience: {pf_multi_result['latency_seconds']:.3f}s")
    else:
        health_results["summary"]["failed"] += 1
        health_results["overall_status"] = "unhealthy"
        logger.error(f"[HEALTH CHECK] FAIL Multi-audience: {pf_multi_result.get('error', 'unknown')}")
    health_results["summary"]["total_checks"] += 1

    # Clean up multi-audience test row
    _cleanup_health_check_row(pf_multi_row_key)

    # Test 4: Generate Followup Function
    logger.info("[HEALTH CHECK] Testing generate_followup function...")
    start_time = time.time()
    try:
        generated_title, followup_questions, _ = generate_followup_questions(
            query=TEST_FOLLOWUP_PARAMS['query'],
            audiences_list=[{"audience_selected": TEST_FOLLOWUP_PARAMS['audience_selected'], "audience_row_key": TEST_FOLLOWUP_PARAMS["audience_row_key"]}], 
            formatted_responses=[{"reply_unformatted": TEST_FOLLOWUP_PARAMS['response_unformatted']}],
            task_type=TEST_FOLLOWUP_PARAMS['task_type'],
            conversation=TEST_FOLLOWUP_PARAMS['conversation'],
            prompt_version=TEST_FOLLOWUP_PARAMS['prompt_version'],
            rag_type=""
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

        # Calculate word counts
        total_words = 0
        for q in followup_questions:
            question_text = q.get("Question", "")
            total_words += len(question_text.split())
        
        avg_words_per_question = total_words / len(followup_questions) if followup_questions else 0

        latency = time.time() - start_time
        all_latencies.append(latency)
        is_slow = latency > LATENCY_THRESHOLDS["generate_followup"]

        health_results["checks"].append({
            "category": "generate_followup",
            "instance": "Follow-up Generation",
            "status": "healthy",
            "latency_seconds": latency,
            "endpoint": "",
            "details": f"Title: '{generated_title}', {len(followup_questions)} questions, Avg: {avg_words_per_question:.0f} words/question ({total_words} total words)",
            "is_slow": is_slow
        })
        logger.info(f"[HEALTH CHECK] OK Generate followup: OK ({latency:.3f}s, title: {generated_title}, {total_words} words)")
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

    # Check if any check is slow (but still healthy)
    has_slow_checks = any(check.get("is_slow", False) for check in health_results["checks"])
    if health_results["overall_status"] == "healthy" and has_slow_checks:
        health_results["overall_status"] = "slow"

    # Test 5: AMA Usage Statistics
    logger.info("[HEALTH CHECK] Fetching AMA usage statistics...")
    try:
        from utils.utils_db import get_ama_usage
        
        usage_data = get_ama_usage()
        
        # Separate single vs multi-audience requests
        single_audience_data = []
        multi_audience_data = []
        
        for row in usage_data:
            audience_selected = row.get('audience_selected', '')
            # Check if multi-audience (contains semicolon)
            if ';' in audience_selected:
                multi_audience_data.append(row)
            else:
                single_audience_data.append(row)
        
        # Calculate statistics for single-audience requests
        single_stats = calculate_usage_stats(single_audience_data)
        
        # Calculate statistics for multi-audience requests
        multi_stats = calculate_usage_stats(multi_audience_data)
        
        # Add to health results
        health_results["usage_statistics"] = {
            "single_audience": single_stats,
            "multi_audience": multi_stats,
            "total_requests": len(usage_data)
        }
        
        logger.info(f"[HEALTH CHECK] AMA Usage Stats: Single={single_stats['total_requests']}, Multi={multi_stats['total_requests']}")
        
    except Exception as e:
        logger.error(f"[HEALTH CHECK] Failed to fetch AMA usage statistics: {e}")
        # Don't fail the entire health check, just log the error
        health_results["usage_statistics"] = {
            "error": str(e),
            "single_audience": {},
            "multi_audience": {},
            "total_requests": 0
        }

    # Send email report
    if HEALTH_CHECK_EMAIL_RECIPIENTS:
        try:
            logger.info(f"[HEALTH CHECK] Sending email report to {len(HEALTH_CHECK_EMAIL_RECIPIENTS)} recipients...")
            email_result = send_health_check_email(HEALTH_CHECK_EMAIL_RECIPIENTS, health_results)
            logger.info(f"[HEALTH CHECK] Email result: {email_result.get('status')}")
        except Exception as e:
            logger.error(f"[HEALTH CHECK] Failed to send email: {e}")

    return health_results
