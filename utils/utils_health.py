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
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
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
        latency_seconds = row.get('latency_seconds', 0)
        if latency_seconds:
            latency_sum += latency_seconds
        
        latency_status = row.get('latency', '')
        if latency_status == 'OK':
            latency_ok_count += 1
        else:
            latency_not_ok_count += 1
        
        output_status = row.get('output_status', '')
        if output_status == 'OK':
            output_ok_count += 1
        else:
            output_failed_count += 1
        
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
        HEALTH_CHECK_EMAIL_RECIPIENTS,
        HEALTH_CHECK_NUM_RUNS
    )
    from utils.utils_connections import get_sql_connection
    from utils.utils_openai import AzOAImodels,get_llm_chat_instance,get_llm_embed_instance,get_task_config
    from utils.utils_chat import generate_followup_questions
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

    # Read test prompt from file once (used by both LLM and Embedding tests)
    test_prompt_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tests", "test_prompt.txt")
    with open(test_prompt_path, 'r') as f:
        test_prompt = f.read().strip()

    # Test LLM instances
    for instance_idx in llm_instances_to_test:
        logger.info(f"[HEALTH CHECK] Testing LLM instance {instance_idx}...")
        deployment_name = f"LLM Instance {instance_idx}"
        start_time = time.time()
        try:
            llm, llm_endpoint, deployment_name = get_llm_chat_instance(
                selected_instance=instance_idx,
                maxTokens=100
            )
            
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
            _dep_name = deployment_name if 'deployment_name' in dir() else "unknown"
            health_results["checks"].append({
                "category": "openai_llm",
                "instance": f"{_dep_name} Instance {instance_idx}",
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
        deployment_name = f"Embedding Instance {instance_idx}"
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
            _dep_name = deployment_name if 'deployment_name' in dir() else "unknown"
            health_results["checks"].append({
                "category": "openai_embedding",
                "instance": f"{_dep_name} Embedding Instance {instance_idx}",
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
    # Helper: run a single orchestrator submit→poll cycle for a test config
    # and return a standardised health-check result dict.
    # ────────────────────────────────────────────────────────────────────
    # Build base URL and auth headers for internal HTTP calls
    hostname = os.getenv("WEBSITE_HOSTNAME", "localhost:7071")
    scheme = "https" if "azurewebsites.net" in hostname else "http"
    _base_url = f"{scheme}://{hostname}"
    _function_key = os.getenv("HEALTH_CHECK_FUNCTION_KEY", "")
    _http_headers = {"Content-Type": "application/json"}
    if _function_key:
        _http_headers["x-functions-key"] = _function_key

    def _run_orchestrator_health_test(test_params_template, label, threshold_key, expected_audiences):
        """Submit to orchestrator via HTTP and poll status until completion."""
        run_id = uuid4().hex[:8]
        test_params = copy.deepcopy(test_params_template)
        row_key = f"health-{label}-{run_id}"
        chat_session_id = f"health-session-{label}-{run_id}"
        test_params["parameters"]["row_key"] = row_key
        test_params["parameters"]["chat_session_id"] = chat_session_id

        run_start = time.time()
        try:
            # Step 1: Submit to orchestrator
            submit_url = f"{_base_url}/api/promptflow/submit"
            logger.info(f"[HEALTH CHECK] Submitting {label} to orchestrator: {submit_url}")
            submit_resp = requests.post(submit_url, json=test_params, headers=_http_headers, timeout=30)

            if submit_resp.status_code != 202:
                raise ValueError(f"Submit returned status {submit_resp.status_code}: {submit_resp.text[:200]}")

            submit_data = submit_resp.json()
            if not submit_data.get("success"):
                raise ValueError(f"Submit failed: {submit_data.get('message', 'unknown')}")

            logger.info(f"[HEALTH CHECK] {label} submitted successfully, polling status...")

            # Step 2: Poll status until completion
            status_url = f"{_base_url}/api/promptflow/status"
            poll_params = {"chat_session_id": chat_session_id, "row_key": row_key}
            max_wait = 300  # 5 minutes max per run
            poll_interval = 3  # seconds between polls

            while time.time() - run_start < max_wait:
                time.sleep(poll_interval)
                status_resp = requests.get(
                    status_url, params=poll_params, headers=_http_headers, timeout=30
                )
                status_data = status_resp.json()
                job_status = status_data.get("status")

                if job_status == "completed":
                    run_latency = round(time.time() - run_start, 3)
                    data = status_data.get("data", {})

                    # Validate response
                    responses = data.get("responses", [])
                    if not responses:
                        raise ValueError("No responses in completed result")

                    for idx, resp in enumerate(responses):
                        # Check per-audience success status
                        audience_status = resp.get("status", "failure")
                        audience_name = resp.get("audience_selected", f"Audience {idx}")
                        if audience_status != "success":
                            error_msg = resp.get("llm_error_message", "unknown error")
                            raise ValueError(
                                f"{audience_name} failed: status={audience_status}, error={error_msg}"
                            )

                        reply = resp.get("reply", "")
                        if not reply or len(reply) < EXPECTED_RESPONSE_CRITERIA["min_length"]:
                            raise ValueError(
                                f"{audience_name} response too short: {len(reply)} chars "
                                f"(min {EXPECTED_RESPONSE_CRITERIA['min_length']})"
                            )

                    if len(responses) != expected_audiences:
                        raise ValueError(
                            f"Expected {expected_audiences} audience responses, got {len(responses)}"
                        )

                    total_words = sum(len(r.get("reply", "").split()) for r in responses)
                    total_chars = sum(len(r.get("reply", "")) for r in responses)
                    is_slow = run_latency > LATENCY_THRESHOLDS[threshold_key]

                    sim_diff = data.get("similarities_differences", "")

                    details_parts = [
                        f"{total_words} words ({total_chars} chars) across {len(responses)} audience(s)",
                        f"Latency: {run_latency:.3f}s",
                    ]
                    if expected_audiences > 1:
                        details_parts.append(
                            f"Similarities/Differences: {'present' if sim_diff else 'missing'}"
                        )

                    result = {
                        "category": f"promptflow_{label}",
                        "instance": f"{'Single' if expected_audiences == 1 else 'Multi'}-Audience Pipeline",
                        "status": "healthy",
                        "latency_seconds": run_latency,
                        "endpoint": _base_url,
                        "details": " | ".join(details_parts),
                        "is_slow": is_slow,
                        "num_audiences": expected_audiences,
                    }
                    return result, row_key, chat_session_id

                elif job_status == "failed":
                    raise ValueError(
                        f"Orchestrator failed: {status_data.get('message', status_data.get('error', 'unknown'))}"
                    )

                # Still processing — continue polling
                elapsed = time.time() - run_start
                if elapsed > 60:
                    stage = status_data.get("stage", "unknown")
                    logger.info(f"[HEALTH CHECK] {label} still processing (stage: {stage}, {elapsed:.0f}s)")

            raise ValueError(f"Orchestrator timed out after {max_wait}s")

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
                "num_audiences": expected_audiences,
            }
            return result, row_key, chat_session_id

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

    def _bulk_cleanup_health_check_rows():
        """Delete ALL health-check test rows from the database (stale WIP cleanup)."""
        try:
            from utils.utils_db import GAI_Responses as _table
            cleanup_conn = get_sql_connection()
            cleanup_cursor = cleanup_conn.cursor()
            cleanup_cursor.execute(
                f"DELETE FROM {_table} WHERE user_email = ?",
                ("health-check@system.test",)
            )
            deleted_count = cleanup_cursor.rowcount
            cleanup_conn.commit()
            cleanup_cursor.close()
            cleanup_conn.close()
            if deleted_count > 0:
                logger.info(f"[HEALTH CHECK] Bulk cleanup removed {deleted_count} stale health-check row(s)")
        except Exception as cleanup_err:
            logger.warning(f"[HEALTH CHECK] Bulk cleanup failed: {cleanup_err}")

    # ── Phase 3: Clean up any stale health-check rows before running tests ──
    _bulk_cleanup_health_check_rows()

    # ── Helper: run N orchestrator tests and return an aggregated check result ──
    def _run_promptflow_test_batch(test_params_template, label, threshold_key, expected_audiences, num_runs):
        """Run orchestrator submit→poll N times in parallel and return aggregated result."""
        run_latencies = []
        passed = 0
        failed = 0
        errors = []
        row_keys_to_cleanup = []

        def _execute_single_run(run_idx):
            """Thread target: submit one orchestrator run and return result + row_key."""
            logger.info(f"[HEALTH CHECK] {label} run {run_idx + 1}/{num_runs} started...")
            result, row_key, _ = _run_orchestrator_health_test(
                test_params_template, label, threshold_key, expected_audiences
            )
            logger.info(f"[HEALTH CHECK] {label} run {run_idx + 1}/{num_runs} finished: {result['status']} ({result['latency_seconds']:.3f}s)")
            return run_idx, result, row_key

        # Run sequentially (max_workers=1) to avoid concurrent DB connection issues
        with ThreadPoolExecutor(max_workers=1) as executor:
            futures = [executor.submit(_execute_single_run, i) for i in range(num_runs)]

            try:
                for future in as_completed(futures, timeout=600):
                    run_idx, result, row_key = future.result()
                    run_latencies.append(result["latency_seconds"])
                    row_keys_to_cleanup.append(row_key)

                    if result["status"] == "healthy":
                        passed += 1
                    else:
                        failed += 1
                        errors.append(f"Run {run_idx + 1}: {result.get('error', 'unknown')}")
            except TimeoutError:
                # Cancel any futures that haven't started yet
                for future in futures:
                    future.cancel()
                remaining = num_runs - passed - failed
                failed += remaining
                errors.append(f"{remaining} run(s) timed out after 600s")

        # Clean up all test rows after parallel runs complete
        for row_key in row_keys_to_cleanup:
            _cleanup_health_check_row(row_key)

        avg_latency = sum(run_latencies) / len(run_latencies) if run_latencies else 0.0
        min_latency = min(run_latencies) if run_latencies else 0.0
        max_latency = max(run_latencies) if run_latencies else 0.0
        is_slow = avg_latency > LATENCY_THRESHOLDS[threshold_key]

        # Category is unhealthy if ANY run failed
        status = "unhealthy" if failed > 0 else "healthy"

        details_parts = [f"{passed}/{num_runs} passed"]
        details_parts.append(f"Avg: {avg_latency:.3f}s, Min: {min_latency:.3f}s, Max: {max_latency:.3f}s")
        if errors:
            details_parts.append(f"Errors: {'; '.join(errors)}")

        check_result = {
            "category": f"promptflow_{label}",
            "instance": f"{'Single' if expected_audiences == 1 else 'Multi'}-Audience Pipeline",
            "status": status,
            "latency_seconds": avg_latency,
            "min_latency": min_latency,
            "max_latency": max_latency,
            "num_runs": num_runs,
            "endpoint": "",
            "details": " | ".join(details_parts),
            "is_slow": is_slow,
            "num_audiences": expected_audiences,
            "error": "; ".join(errors) if errors else None
        }

        stats = {
            "total_runs": num_runs,
            "passed": passed,
            "failed": failed,
            "avg_latency": round(avg_latency, 3),
            "min_latency": round(min_latency, 3),
            "max_latency": round(max_latency, 3)
        }

        return check_result, run_latencies, stats

    # Test 3a: Single-Audience Promptflow Pipeline (N runs)
    logger.info(f"[HEALTH CHECK] Testing single-audience promptflow pipeline ({HEALTH_CHECK_NUM_RUNS} runs)...")
    pf_single_check, pf_single_latencies, pf_single_stats = _run_promptflow_test_batch(
        TEST_PROMPTFLOW_PARAMS_SINGLE, "single", "promptflow_single",
        expected_audiences=1, num_runs=HEALTH_CHECK_NUM_RUNS
    )
    health_results["checks"].append(pf_single_check)
    all_latencies.extend(pf_single_latencies)
    if pf_single_check["status"] == "healthy":
        health_results["summary"]["passed"] += 1
        logger.info(f"[HEALTH CHECK] OK Single-audience: {pf_single_stats['passed']}/{pf_single_stats['total_runs']} passed, Avg: {pf_single_stats['avg_latency']:.3f}s")
    else:
        health_results["summary"]["failed"] += 1
        health_results["overall_status"] = "unhealthy"
        logger.error(f"[HEALTH CHECK] FAIL Single-audience: {pf_single_stats['failed']}/{pf_single_stats['total_runs']} failed")
    health_results["summary"]["total_checks"] += 1

    # Test 3b: Multi-Audience Promptflow Pipeline (N runs)
    logger.info(f"[HEALTH CHECK] Testing multi-audience promptflow pipeline ({HEALTH_CHECK_NUM_RUNS} runs)...")
    pf_multi_check, pf_multi_latencies, pf_multi_stats = _run_promptflow_test_batch(
        TEST_PROMPTFLOW_PARAMS_MULTI, "multi", "promptflow_multi",
        expected_audiences=2, num_runs=HEALTH_CHECK_NUM_RUNS
    )
    health_results["checks"].append(pf_multi_check)
    all_latencies.extend(pf_multi_latencies)
    if pf_multi_check["status"] == "healthy":
        health_results["summary"]["passed"] += 1
        logger.info(f"[HEALTH CHECK] OK Multi-audience: {pf_multi_stats['passed']}/{pf_multi_stats['total_runs']} passed, Avg: {pf_multi_stats['avg_latency']:.3f}s")
    else:
        health_results["summary"]["failed"] += 1
        health_results["overall_status"] = "unhealthy"
        logger.error(f"[HEALTH CHECK] FAIL Multi-audience: {pf_multi_stats['failed']}/{pf_multi_stats['total_runs']} failed")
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

    # Test 5: Document Processing (Validate & Extract Pipeline)
    logger.info("[HEALTH CHECK] Testing document processing pipeline (validate_and_extract)...")
    start_time = time.time()
    try:
        from tests.test_data import (
            TEST_DOCUMENT_PROCESSING_PARAMS,
            EXPECTED_DOCUMENT_PROCESSING_CRITERIA,
        )
        from utils.utils_sharepoint import validate_and_extract_content
        from utils.utils_db import load_prompt_schema_config

        tile_name = TEST_DOCUMENT_PROCESSING_PARAMS["tile_name"]
        prompt_id = TEST_DOCUMENT_PROCESSING_PARAMS["prompt_id"]
        schema_config = load_prompt_schema_config(tile_name=tile_name, prompt_id=prompt_id)

        if not schema_config or schema_config == [{}]:
            raise ValueError(f"Schema not found for tile_name='{tile_name}', prompt_id='{prompt_id}'")

        test_file_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', TEST_DOCUMENT_PROCESSING_PARAMS["test_file"])
        with open(test_file_path, 'rb') as f:
            file_content = f.read()

        file_name = os.path.basename(test_file_path)

        doc_result = validate_and_extract_content(
            file_content=file_content,
            file_name=file_name,
            schema_config=schema_config if isinstance(schema_config, list) else [schema_config],
            max_pages=TEST_DOCUMENT_PROCESSING_PARAMS.get("max_pages", 10)
        )

        if not doc_result.get("success"):
            raise ValueError(f"Document extraction failed: {doc_result.get('error', 'unknown error')}")

        for field in EXPECTED_DOCUMENT_PROCESSING_CRITERIA["required_fields"]:
            if field not in doc_result:
                raise ValueError(f"Document result missing field: {field}")

        values = doc_result.get("values", {})
        if not values:
            raise ValueError("Document extraction returned empty values")

        pillar_count = (doc_result.get("instanceCounts") or {}).get("pillar", 0)

        latency = time.time() - start_time
        all_latencies.append(latency)
        is_slow = latency > LATENCY_THRESHOLDS["document_processing"]

        health_results["checks"].append({
            "category": "document_processing",
            "instance": "Validate & Extract Pipeline",
            "status": "healthy",
            "latency_seconds": latency,
            "endpoint": "",
            "details": f"Schema: {tile_name}/{prompt_id}, File: {file_name}, {len(values)} fields, {pillar_count} pillars",
            "is_slow": is_slow
        })
        logger.info(f"[HEALTH CHECK] OK Document processing: OK ({latency:.3f}s, {len(values)} fields, {pillar_count} pillars)")
        health_results["summary"]["passed"] += 1

    except Exception as e:
        latency = time.time() - start_time
        all_latencies.append(latency)
        health_results["checks"].append({
            "category": "document_processing",
            "instance": "Validate & Extract Pipeline",
            "status": "unhealthy",
            "latency_seconds": latency,
            "endpoint": "",
            "details": "",
            "error": str(e),
            "is_slow": False
        })
        logger.error(f"[HEALTH CHECK] FAIL Document processing FAILED: {e}")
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

    # Build test statistics from the N-run results
    health_results["test_statistics"] = {
        "single_audience": pf_single_stats,
        "multi_audience": pf_multi_stats
    }

    # Test 5: AMA Usage Statistics (application-level)
    logger.info("[HEALTH CHECK] Fetching AMA usage statistics...")
    try:
        from utils.utils_db import get_ama_usage

        usage_data = get_ama_usage()

        # Separate single vs multi-audience requests
        single_audience_data = []
        multi_audience_data = []

        for row in usage_data:
            audience_selected = row.get('audience_selected', '')
            if ';' in audience_selected:
                multi_audience_data.append(row)
            else:
                single_audience_data.append(row)

        single_stats = calculate_usage_stats(single_audience_data)
        multi_stats = calculate_usage_stats(multi_audience_data)

        health_results["usage_statistics"] = {
            "single_audience": single_stats,
            "multi_audience": multi_stats,
            "total_requests": len(usage_data)
        }

        logger.info(f"[HEALTH CHECK] AMA Usage Stats: Single={single_stats['total_requests']}, Multi={multi_stats['total_requests']}")

    except Exception as e:
        logger.error(f"[HEALTH CHECK] Failed to fetch AMA usage statistics: {e}")
        health_results["usage_statistics"] = {
            "error": str(e),
            "single_audience": {},
            "multi_audience": {},
            "total_requests": 0
        }

    # Final bulk cleanup of any remaining health-check rows
    _bulk_cleanup_health_check_rows()

    # Send email report
    if HEALTH_CHECK_EMAIL_RECIPIENTS:
        try:
            logger.info(f"[HEALTH CHECK] Sending email report to {len(HEALTH_CHECK_EMAIL_RECIPIENTS)} recipients...")
            email_result = send_health_check_email(HEALTH_CHECK_EMAIL_RECIPIENTS, health_results)
            logger.info(f"[HEALTH CHECK] Email result: {email_result.get('status')}")
        except Exception as e:
            logger.error(f"[HEALTH CHECK] Failed to send email: {e}")

    return health_results
