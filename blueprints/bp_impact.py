import azure.functions as func
from datetime import datetime, timezone
import json
import logging
import os

from utils.utils_db import get_impact_tracker_tasks, get_impact_submission_summary, get_unique_ama_users, get_impact_leadership, update_impact_tracker, snooze_impact_tracker
from utils.utils_email import process_impact_tracker_emails

bp_impact = func.Blueprint()

trigger_impact_intercept = os.getenv("trigger_impact_intercept","0")

## Impact Tracker APIs

@bp_impact.function_name(name="impacttracker_tasks")
@bp_impact.route(route="impacttracker/tasks", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_tasks(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves impact tracker tasks for a specific user.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - user_email (str, required): User's email address to filter tasks.
    
    Request:
        POST /api/impacttracker/tasks
        Headers: x-functions-key (required), Content-Type: application/json
        Body:
        {
            "parameters": {
                "user_email": "string"
            }
        }
    
    Response:
        HTTP 200:
            {
                "success": true,
                "data": [{...}],
                "count": int,
                "message": "Impact tracker tasks retrieved successfully"
            }
    
    Error:
        HTTP 400: {"error": "User email is required"}
        HTTP 500: {"error": "Something went wrong.", "details": "<error_message>"}
    """
    logging.info('Python HTTP trigger function processed a request for Prompt History from AAV2.')

    try:
        req_json = req.get_json()
        parameters = req_json["parameters"]
        
        user_email = parameters.get('user_email')
        
        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "User email  is required"}),
                mimetype="application/json",
                status_code=400
            )
        data = get_impact_tracker_tasks(user_email)
        
        summary_raw = get_impact_submission_summary(user_email)

        # Aggregate summary data
        total_tasks_completed = sum(row.get('CountOfTask', 0) or 0 for row in summary_raw)
        impact_submitted = sum(row.get('ImpactSubmission', 0) or 0 for row in summary_raw)
        total_cost_avoidance = sum(row.get('TotalCostAvoidance', 0) or 0 for row in summary_raw)
        total_cost_avoidance_k = int(total_cost_avoidance / 1000) if total_cost_avoidance else 0
        total_time_saving_days = sum(row.get('TotalTimeSavingDays', 0) or 0 for row in summary_raw)
        total_time_saving_weeks = total_time_saving_days // 7

        summary = {
            "total_tasks_completed": total_tasks_completed,
            "impact_submitted": impact_submitted,
            "impact_yet_to_submit": total_tasks_completed - impact_submitted,
            "total_cost_avoidance": f"${total_cost_avoidance_k}K" if total_cost_avoidance_k else "$0K",
            "total_time_saving": f"{total_time_saving_weeks} Weeks" if total_time_saving_weeks else "0 Weeks"
        }

        final_output = {
            "success": True,
            "data": data,
            "summary": summary,
            "message": "Impact tracker tasks retrieved successfully"
        } 

        final_output_json = json.dumps(final_output, default=str, indent=4)     
        
    
        logging.info("Successfully processed and generated task history output.")
    
        return func.HttpResponse(
            final_output_json,
            mimetype="application/json",
            status_code=200
        )

    
    except Exception as e:
        logging.exception("An unexpected error occurred in main function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )
        
       
@bp_impact.function_name(name="impacttracker_leaders")
@bp_impact.route(route="impacttracker/leadership", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_leaders(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves the list of leadership contacts for impact tracker submissions.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - No parameters required.
    
    Request:
        POST /api/impacttracker/leadership
        Headers: x-functions-key (required), Content-Type: application/json
        Body: {} or {"parameters": {}}
    
    Response:
        HTTP 200:
            {
                "success": true,
                "data": [{...}],
                "count": int,
                "message": "Leadership list for Impact tracker retrieved successfully"
            }
    
    Error:
        HTTP 500: {"error": "Something went wrong.", "details": "<error_message>"}
    """
    logging.info('Python HTTP trigger function processed a request for Prompt History from AAV2.')

    try:        
        data = get_impact_leadership()

        final_output = {
            "success": True,
            "data": data,
            "count": len(data),
            "message": "Leadership list for Impact tracker retrieved successfully"
        } 

        final_output_json = json.dumps(final_output, default=str, indent=4)     
        
    
        logging.info("Successfully processed and generated Leadership list for Impact tracker.")
    
        return func.HttpResponse(
            final_output_json,
            mimetype="application/json",
            status_code=200
        )

    
    except Exception as e:
        logging.exception("An unexpected error occurred in main function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )



@bp_impact.function_name(name="impacttracker_update")
@bp_impact.route(route="impacttracker/update", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_update(req: func.HttpRequest) -> func.HttpResponse:
    """
    Submits impact tracker feedback and task submissions for a user.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - user_email (str, required): User's email address.
            - task_submissions (list, required): List of task submission objects with impact data.
    
    Request:
        POST /api/impacttracker/update
        Headers: x-functions-key (required), Content-Type: application/json
        Body:
        {
            "parameters": {
                "user_email": "string",
                "task_submissions": [
                    {
                        "task_id": "string",
                        "impact_description": "string",
                        "leader_id": "string"
                    }
                ]
            }
        }
    
    Response:
        HTTP 200:
            {
                "success": true,
                "data": {
                    "submission_id": "string",
                    "submitted_at": "string",
                    "tasks_submitted": int,
                    "tasks_not_submitted": int
                },
                "message": "Impact feedback submitted successfully"
            }
    
    Error:
        HTTP 400: {"error": "User email is required"}
        HTTP 500: {"error": "Failed to submit impact"} | {"error": "Something went wrong.", "details": "<error_message>"}
    """
    logging.info('Python HTTP trigger function processed a request for Impact Tracker Update.')

    try:
        req_json = req.get_json()
        parameters = req_json["parameters"]

        user_email = parameters.get('user_email')
        task_submissions = parameters.get('task_submissions')

        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "User email is required"}),
                mimetype="application/json",
                status_code=400
            )

        # Call the utility function to update impact tracker
        submission_results, inserted_uuid, impact_updated_on = update_impact_tracker(user_email, task_submissions)

        if len(submission_results["success"]) == 0:
            return func.HttpResponse(
                json.dumps({"error": "Failed to submit impact"}),
                mimetype="application/json",
                status_code=500
            )

        final_output = {
            "success": True,
            "data": {
                "submission_id": inserted_uuid,
                "submitted_at": impact_updated_on,
                "tasks_submitted": len(submission_results["success"]),
                "tasks_not_submitted": len(submission_results["failed"])
            },
            "message": "Impact feedback submitted successfully"
        }

        final_output_json = json.dumps(final_output, default=str, indent=4)

        logging.info("Successfully submitted task impact.")

        return func.HttpResponse(
            final_output_json,
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        logging.exception("An unexpected error occurred in impacttracker_update function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )



@bp_impact.function_name(name="impacttracker_snooze")
@bp_impact.route(route="impacttracker/snooze", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_snooze(req: func.HttpRequest) -> func.HttpResponse:
    logging.info('Python HTTP trigger function processed a request for Impact Tracker Snooze.')

    try:
        req_json = req.get_json()
        parameters = req_json["parameters"]

        user_email = parameters.get('user_email')
        snooze_days = parameters.get('snooze_days')
        reason = parameters.get('snooze_reason')

        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "User email is required"}),
                mimetype="application/json",
                status_code=400
            )

        try:
            snooze_days = int(snooze_days)
        except ValueError:
            return func.HttpResponse(
                json.dumps({"error": "snooze_days should be a number"}),
                mimetype="application/json",
                status_code=400
            )

        # Call the utility function to snooze impact tracker
        snooze_until = snooze_impact_tracker(user_email, snooze_days, reason)

        final_output = {
            "success": True,
            "data": {
                "snooze_until": snooze_until
            },
            "message": f"Modal snoozed for {snooze_days} days"
        }

        final_output_json = json.dumps(final_output, default=str, indent=4)

        logging.info("Successfully processed impact tracker snooze.")

        return func.HttpResponse(
            final_output_json,
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        logging.exception("An unexpected error occurred in impacttracker_snooze function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )



@bp_impact.function_name(name="impacttracker_mail_trigger")
@bp_impact.timer_trigger(schedule="0 0 9 * * 5",arg_name="impact_mail_timer",run_on_startup=False)
def impacttracker_mail_trigger(impact_mail_timer: func.TimerRequest) -> None:
    
    if impact_mail_timer.past_due:
        logging.info('The timer is past due!')

    unique_users = get_unique_ama_users()  

    if(int(trigger_impact_intercept)==1):  
        success, response_data = process_impact_tracker_emails(unique_users)
        utc_timestamp = datetime.now(timezone.utc).isoformat()
    
        logging.info('Impact Tracker email trigger function ran at %s', utc_timestamp)
        logging.info('Email sending results: %s', json.dumps(response_data))
    else:
        logging.info('Impact Tracker email trigger function skipped at %s as per configuration settings', utc_timestamp)


@bp_impact.function_name(name="impacttracker_mail")
@bp_impact.route(route="impacttracker/mail", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_mail(req: func.HttpRequest) -> func.HttpResponse:
    try:
        
        req_json = req.get_json()
        parameters = req_json["parameters"]
        
        
        user_email = parameters.get('user_email')
        
        if not user_email:
            unique_users = get_unique_ama_users()  
        else:
            unique_users = [{'user_email':user_email}]      
       
        success, response_data = process_impact_tracker_emails(unique_users)
        utc_timestamp = datetime.now(timezone.utc).isoformat()
    
        logging.info('Impact Tracker email trigger function ran at %s', utc_timestamp)
        logging.info('Email sending results: %s', json.dumps(response_data))
      
        return func.HttpResponse(
            json.dumps(response_data, default=str),
            mimetype="application/json",
            status_code=200 if success else 207  # Use 207 Multi-Status when some emails failed
        )
        
    except Exception as e:
        logging.exception("An unexpected error occurred in impacttracker_mail function")
        return func.HttpResponse(
            json.dumps({
                "success": False,
                "error": "Something went wrong",
                "details": str(e)
            }),
            mimetype="application/json",
            status_code=500
        )