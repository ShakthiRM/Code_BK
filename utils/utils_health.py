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
from concurrent.futures import ThreadPoolExecutor, as_completed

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
    from utils.utils_openai import AzOAImodels,get_llm_chat_instance,get_llm_embed_instance,get_task_config
    from utils.utils_chat import prepare_query, format_conversation, run_marketingMessagesRAGSimple, generate_followup_questions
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

    # Test 3: Promptflow Function - Run 5 times in parallel for statistics
    logger.info("[HEALTH CHECK] Testing promptflow function (5 parallel runs)...")
    promptflow_latencies = []
    promptflow_word_counts = []
    promptflow_char_counts = []
    promptflow_error = None
    promptflow_status = "healthy"
    promptflow_endpoint = ""
    
    try:
        # Extract parameters from the new format
        params = TEST_PROMPTFLOW_PARAMS['parameters']
        audience_info = params['audiences_list'][0]  # Get first audience for health check
        
        query = prepare_query(
            params['query'],
            params['task_type'],
            params
        )

        chat_history = []
        res_format_conversation,trimmed_conversation = format_conversation(
            history=chat_history
        )

        # Define function to run a single promptflow test
        def run_single_promptflow(run_idx):
            """
            Execute a single promptflow test run for health check validation.

            Args:
                run_idx (int): Index of the current test run (0-4).

            Returns:
                dict: Result dictionary containing:
                    - success (bool): Whether the run completed successfully
                    - latency (float): Execution time in seconds
                    - word_count (int): Number of words in response
                    - char_count (int): Number of characters in response
                    - endpoint (str): Azure OpenAI endpoint used
                    - llm_logs (dict): Parsed LLM metrics and logs
                    - error (str or None): Error message if failed
            """
            run_start = time.time()
            try:
                res_llm_response = run_marketingMessagesRAGSimple(
                    audience_row_key=audience_info['audience_row_key'],
                    query=query,
                    conversation=trimmed_conversation,
                    no_of_iterations=1,
                    prompt_version=params['prompt_version'] 
                )

                response_text = res_llm_response.get("reply", "")
                
                if not response_text or len(response_text) < EXPECTED_RESPONSE_CRITERIA["min_length"]:
                    raise ValueError(f"Response too short: {len(response_text)} characters")

                run_latency = time.time() - run_start
                word_count = len(response_text.split())
                char_count = len(response_text)
                endpoint = res_llm_response.get("aoai_endpoint", "")
                
                # Parse llm_logs to extract detailed latency breakdown
                llm_logs_raw = res_llm_response.get("llm_logs", "{}")
                llm_logs = {}
                try:
                    llm_logs = json.loads(llm_logs_raw) if isinstance(llm_logs_raw, str) else llm_logs_raw
                except json.JSONDecodeError:
                    logger.warning(f"[HEALTH CHECK] Run {run_idx + 1}: Could not parse llm_logs")
                
                logger.info(f"[HEALTH CHECK] Run {run_idx + 1}: {run_latency:.3f}s, {word_count} words, {char_count} chars")
                
                return {
                    "success": True,
                    "latency": run_latency,
                    "word_count": word_count,
                    "char_count": char_count,
                    "endpoint": endpoint,
                    "llm_logs": llm_logs,
                    "error": None
                }
                
            except Exception as run_error:
                run_latency = time.time() - run_start
                logger.error(f"[HEALTH CHECK] Run {run_idx + 1} failed: {run_error}")
                return {
                    "success": False,
                    "latency": run_latency,
                    "word_count": 0,
                    "char_count": 0,
                    "endpoint": "",
                    "llm_logs": {},
                    "error": str(run_error)
                }

        # Run 5 promptflow tests in parallel using ThreadPoolExecutor
        promptflow_all_llm_logs = []
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(run_single_promptflow, i): i for i in range(5)}
            
            for future in as_completed(futures):
                result = future.result()
                promptflow_latencies.append(result["latency"])
                
                if result["success"]:
                    promptflow_word_counts.append(result["word_count"])
                    promptflow_char_counts.append(result["char_count"])
                    if result["endpoint"]:
                        promptflow_endpoint = result["endpoint"]
                    if result.get("llm_logs"):
                        promptflow_all_llm_logs.append(result["llm_logs"])
                else:
                    if promptflow_error is None:  # Store first error
                        promptflow_error = result["error"]
                        promptflow_status = "unhealthy"

        # Calculate statistics if we have any successful runs
        if promptflow_latencies:
            avg_latency = sum(promptflow_latencies) / len(promptflow_latencies)
            min_latency = min(promptflow_latencies)
            max_latency = max(promptflow_latencies)
            all_latencies.extend(promptflow_latencies)
            is_slow = avg_latency > LATENCY_THRESHOLDS["promptflow"]
            
            # Calculate average word count
            avg_word_count = sum(promptflow_word_counts) / len(promptflow_word_counts) if promptflow_word_counts else 0
            avg_char_count = sum(promptflow_char_counts) / len(promptflow_char_counts) if promptflow_char_counts else 0

            # Extract and aggregate latency breakdown from llm_logs
            latency_breakdown = {}
            if promptflow_all_llm_logs:
                # Collect individual metrics and brand guidelines metrics
                individual_metrics_list = []
                brand_guidelines_list = []
                
                for log in promptflow_all_llm_logs:
                    if log.get("individual_metrics"):
                        individual_metrics_list.extend(log["individual_metrics"])
                    if log.get("brand_guidelines_metrics"):
                        brand_guidelines_list.append(log["brand_guidelines_metrics"])
                
                # Calculate average response generation latency
                if individual_metrics_list:
                    response_latencies = [m[0].get("response_latency_seconds", 0) for m in individual_metrics_list if m[0].get("success")]
                    if response_latencies:
                        latency_breakdown["response_generation_avg"] = round(sum(response_latencies) / len(response_latencies), 3)
                
                # Calculate average brand guidelines latency
                if brand_guidelines_list:
                    bg_latencies = [bg.get("brand_guidelines_latency_seconds", 0) for bg in brand_guidelines_list if bg.get("brand_guidelines_success")]
                    if bg_latencies:
                        latency_breakdown["brand_guidelines_avg"] = round(sum(bg_latencies) / len(bg_latencies), 3)

            # Build detailed description with latency breakdown
            details_parts = [f"Avg: {avg_word_count:.0f} words ({avg_char_count:.0f} chars)"]
            details_parts.append(f"Min: {min_latency:.3f}s, Max: {max_latency:.3f}s, Avg: {avg_latency:.3f}s")
            
            if latency_breakdown:
                breakdown_str = ", ".join([f"{k.replace('_', ' ').title()}: {v}s" for k, v in latency_breakdown.items()])
                details_parts.append(f"Breakdown: {breakdown_str}")

            if promptflow_status == "healthy":
                health_results["checks"].append({
                    "category": "promptflow",
                    "instance": "End-to-End promptflow Pipeline",
                    "status": "healthy",
                    "latency_seconds": avg_latency,
                    "min_latency": min_latency,
                    "max_latency": max_latency,
                    "num_runs": 5,
                    "endpoint": promptflow_endpoint,
                    "details": " | ".join(details_parts),
                    "is_slow": is_slow,
                    "latency_breakdown": latency_breakdown
                })
                logger.info(f"[HEALTH CHECK] OK Promptflow: OK (Avg: {avg_latency:.3f}s, Min: {min_latency:.3f}s, Max: {max_latency:.3f}s)")
                health_results["summary"]["passed"] += 1
            else:
                # For unhealthy status, show breakdown in error details
                error_details = promptflow_error
                if latency_breakdown:
                    breakdown_str = ", ".join([f"{k.replace('_', ' ').title()}: {v}s" for k, v in latency_breakdown.items()])
                    error_details = f"{promptflow_error} | Latency Breakdown: {breakdown_str}"
                
                health_results["checks"].append({
                    "category": "promptflow",
                    "instance": "End-to-End promptflow Pipeline",
                    "status": "unhealthy",
                    "latency_seconds": avg_latency,
                    "min_latency": min_latency,
                    "max_latency": max_latency,
                    "num_runs": 5,
                    "endpoint": promptflow_endpoint,
                    "details": "",
                    "error": error_details,
                    "is_slow": False,
                    "latency_breakdown": latency_breakdown
                })
                logger.error(f"[HEALTH CHECK] FAIL Promptflow FAILED: {promptflow_error}")
                health_results["overall_status"] = "unhealthy"
                health_results["summary"]["failed"] += 1
        else:
            raise ValueError("All 5 promptflow runs failed")

    except Exception as e:
        latency = time.time() - start_time if 'start_time' in locals() else 0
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
