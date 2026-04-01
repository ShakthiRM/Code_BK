import azure.functions as func
import concurrent.futures
from datetime import datetime
import json
import logging
import os
from pprint import pformat
import time

from utils.utils_blob import upload_blob_data,blob_service_client
from utils.utils_connections import get_sql_connection
from utils.utils_promptflow import promptflow_local
from utils.utils_testing import TESTING_KEYS, calculate_latency_metrics

from tests.test_data import TEST_PROMPTFLOW_PARAMS

bp_testing = func.Blueprint()

#----------- Stress Testing ------------------------------------

@bp_testing.function_name(name="RunParallelTests")
@bp_testing.route(route="run_parallel_tests", methods=["POST"])
def run_parallel_tests(req: func.HttpRequest) -> func.HttpResponse:
    """
    POST Body Example:
    {
        "total_tests": 5,
        "num_workers": 3,
        "base_payload": { ... }      
    }
    """
    start_time = time.time()
    file_name = datetime.fromtimestamp(start_time).strftime("%Y%m%d%H%M%S")
    try:
        body = req.get_json()
    except Exception:
        return func.HttpResponse("Invalid JSON body.", status_code=400)

    total_tests = int(body.get("total_tests"))
    num_workers = int(body.get("num_workers"))
    custom_payload = body.get("base_payload")

    # Choose payload
    base_payload = custom_payload or TEST_PROMPTFLOW_PARAMS

    workers_info = f"Starting {total_tests} parallel tests with {num_workers} workers..."

    logging.info(workers_info)

    results = []
    success_count = 0
    failure_count = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
        futures = [
            executor.submit(promptflow_local, i + 1, base_payload)
            for i in range(total_tests)
        ]
        for future in concurrent.futures.as_completed(futures):
            res, _ = future.result()
            filtered_res = dict(filter(lambda item: item[0] in TESTING_KEYS, res.items()))
            results.append(filtered_res)
            success_count += res["status_percentage"]
            logging.info(f"Execution Status: {len(results)}/{total_tests} - ({round((len(results)/total_tests)*100,2)}%) completed; TestID: {res['test_num']}; Status : {res['status']}; Percentage : {res['status_percentage']}; Latency: {res['latency']}")
    
    failure_count = total_tests - success_count
    success_results = list(filter(lambda r : r["latency"] and all(i == 'success' for i in r['status']), results))
    failure_results = list(filter(lambda r : r["latency"] and all(i == 'failure' for i in r['status']), results))
    failure_exception_results = list(filter(lambda r : r["latency"] and all(i == 'Exception - failure' for i in r['status']), results))
    partial_results = list(filter(lambda r : r["latency"] and (r["status_percentage"] > 0 and r["status_percentage"] < 1), results))
    elapsed_time = time.time() - start_time

    summary = {
        "file_name": file_name,
        "execution_latency" : round(elapsed_time, 2),
        "workers_info": workers_info,
        "total_tests": total_tests,
        "successes": success_count,
        "failures": failure_count,
        "success_rate": round((success_count / total_tests) * 100, 1) if total_tests else 0,
        "average_latency_for_success": calculate_latency_metrics(success_results),
        "average_latency_for_partial": calculate_latency_metrics(partial_results),
        "average_latency_for_failure": calculate_latency_metrics(failure_results),
        "average_latency_for_failure_exceptions": calculate_latency_metrics(failure_exception_results),
    }
    logging.info(pformat(summary, indent=4))
    summary["results"] = results

    upload_blob_data(
        blob_service_client=blob_service_client, 
        container_name="ama-parallel-testing", 
        blob_name=f"{file_name}.json",
        data = json.dumps(summary, indent=2, ensure_ascii=False).encode("utf-8")
        )

    return func.HttpResponse(
        body=json.dumps(summary, indent=2),
        mimetype="application/json",
        status_code=200

    )