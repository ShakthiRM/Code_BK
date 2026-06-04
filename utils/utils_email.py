import os
import logging
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from jinja2 import Environment, FileSystemLoader
from azure.communication.email import EmailClient
from utils.utils_db import get_impact_tracker_tasks, db_schema
from tests.test_data import HEALTH_CHECK_EMAIL_RECIPIENTS

from utils.utils_secure_azure_credential import get_secure_credential
from utils.utils_disclaimer import RESPONSIBLE_AI_DISCLAIMER_BODY_HTML
"""
Utils Email Module
==================

This module provides email sending utilities for the AI Messaging Assistant.

Overview:
    - Sends AI-generated response emails to users
    - Supports single and multi-audience response formats
    - Sends impact tracker reminder emails
    - Sends health check report emails
    - Uses Azure Communication Services for email delivery
    - Renders HTML emails using Jinja2 templates

Functions:
    - process_impact_tracker_emails: Process and send impact tracker emails to users
    - send_email: Send AI assistant response email (single or multi-audience)
    - send_impact_tracker_email: Send impact tracker reminder email
    - send_health_check_email: Send health check report email

Dependencies:
    - Azure Communication Services Email SDK
    - Azure Identity SDK for authentication
    - Jinja2 for email template rendering
    - utils_db for impact tracker data retrieval
"""

# Initialize Jinja environment
jinja_env = Environment(loader=FileSystemLoader('templates'))

logger = logging.getLogger(__name__)

def process_impact_tracker_emails(unique_users=None):
    """
    Process and send impact tracker reminder emails to users.

    Iterates through users, retrieves their pending tasks, and sends
    reminder emails for impact tracker submissions. Tracks success,
    failure, and skipped emails.

    Args:
        unique_users (list, optional): List of user dictionaries with 'user_email' key.
            Defaults to None.

    Returns:
        tuple: (success_status, response_data) where:
            - success_status (bool): True if all emails sent successfully
            - response_data (dict): Contains:
                * success (bool): Overall operation success
                * data (dict): Statistics including total_users, successful_sends,
                  failed_sends, skipped_no_tasks, recipient lists, timestamp
                * message (str): Summary message
    """
    start_time = time.time()
    
    email_results = {
        "success": [],
        "failed": [],
        "skipped": []
    }

    for user in unique_users:
        try:
            user_email = user.get('user_email')
            if not user_email:
                logging.warning("Missing user_email in unique_users entry, skipping...")
                email_results["failed"].append({
                    "email": None,
                    "reason": "Missing user_email"
                })
                continue
            task_data = get_impact_tracker_tasks(user['user_email'])
            if not task_data or len(task_data) == 0:
                logging.info(f"No tasks found for {user_email}. Skipping email send.")
                email_results["skipped"].append(user_email)
                continue
            email_send_status = send_impact_tracker_email(user['user_email'], task_data)
            
            if email_send_status.get('status') == "Succeeded":
                email_results["success"].append(user['user_email'])
            else:
                email_results["failed"].append({
                    "email": user['user_email'],
                    "reason": email_send_status.get('error', 'Unknown error')
                })
        except Exception as e:
            logging.exception(f"Error sending email to {user['user_email']}")
            email_results["failed"].append({
                "email": user['user_email'],
                "reason": str(e)
            })

    utc_timestamp = datetime.now(timezone.utc).isoformat()
    
    response_data = {
        "success": True,
        "data": {
            "total_users": len(unique_users),
            "successful_sends": len(email_results["success"]),
            "failed_sends": len(email_results["failed"]),
            "skipped_no_tasks":len(email_results["skipped"]),
            "successful_recipients": email_results["success"],
            "failed_recipients": email_results["failed"],
            "timestamp": utc_timestamp
        },
        "message": f"Email sending completed. {len(email_results['success'])} successful, {len(email_results['failed'])} failed."
    }

    # Send summary email to core app team
    try:
        elapsed_time = time.time() - start_time
        send_impact_tracker_summary_email(HEALTH_CHECK_EMAIL_RECIPIENTS, response_data, elapsed_time)
        logging.info("Impact tracker summary email sent to core app team.")
    except Exception as e:
        logging.error(f"Failed to send impact tracker summary email to core team: {e}")

    success = len(email_results["failed"]) == 0
    return success, response_data

def send_email(user_email, user_name, query, audience_selected, start_time, end_time, reply_formatted, no_of_iterations, similarities_differences="", combined_audience="", brief_html=None):
    """
    Send email with AI assistant response.
    Supports both single and multi-audience responses.

    Args:
        user_email: Recipient email address
        user_name: Recipient name
        query: User's question (used when brief_html is not provided)
        audience_selected: Selected audience (can be semicolon-separated for multi-audience)
        start_time: Request start time
        end_time: Request end time
        reply_formatted: Formatted AI response (string for single, JSON object string for multi-audience)
        no_of_iterations: Number of iterations
        similarities_differences: HTML content for similarities/differences comparison (multi-audience only)
        combined_audience: HTML content for combined audience view (multi-audience only)
        brief_html: Brief HTML from frontend (used in place of query when form_values is present)

    Returns:
        dict: Status of email send operation
    """
    logging.info("Processing email sending request.")

    try:
        import json

        client = EmailClient(
            endpoint="https://cap-dev-dms-gai-communication-service.unitedstates.communication.azure.com",
            credential=get_secure_credential()
        )

        now_pacific = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles"))
        now_pacific_str = now_pacific.strftime("%Y-%m-%d %H:%M:%S")
        latency = (end_time - start_time).total_seconds()

        # Check if this is a multi-audience response
        is_multi_audience = False
        multi_audience_responses = None

        try:
            # Try to parse reply_formatted as JSON (multi-audience format)
            parsed_response = json.loads(reply_formatted)
            if isinstance(parsed_response, dict) and len(parsed_response) > 0:
                # Check if all values are strings (audience_id -> response mapping)
                if all(isinstance(v, str) for v in parsed_response.values()):
                    is_multi_audience = True
                    multi_audience_responses = parsed_response
                    logging.info(f"Detected multi-audience response with {len(parsed_response)} audiences")
        except (json.JSONDecodeError, ValueError):
            # Not JSON, treat as single audience
            pass

        # Load and render the appropriate Jinja template
        if is_multi_audience:
            # Use multi-audience email template
            template = jinja_env.get_template('response_email_multi.jinja')

            template_context = {
                'user_name': user_name,
                'query': query,
                'brief_html': brief_html,
                'audience_selected': audience_selected,
                'multi_audience_responses': [(audience_formatted_name, id_responsehtml[0], id_responsehtml[1]) for audience_formatted_name, id_responsehtml in zip(audience_selected.split(";"), multi_audience_responses.items())],
                'similarities_differences': similarities_differences,
                'combined_audience': combined_audience,
                'timestamp': now_pacific_str,
                'responsible_ai_disclaimer_html': RESPONSIBLE_AI_DISCLAIMER_BODY_HTML,
            }

            # Format audience names for subject line
            audience_list = ", ".join(audience_selected.split(";"))
            subject = f"AI Messaging Assistant - {audience_list} - {now_pacific_str}"
        else:
            # Use single-audience email template
            template = jinja_env.get_template('response_email.jinja')

            template_context = {
                'user_name': user_name,
                'query': query,
                'brief_html': brief_html,
                'audience_selected': audience_selected,
                'reply_formatted': reply_formatted,
                'timestamp': now_pacific_str,
                'responsible_ai_disclaimer_html': RESPONSIBLE_AI_DISCLAIMER_BODY_HTML,
            }

            subject = f"AI Messaging Assistant - {audience_selected} - {now_pacific_str}"

        html_content = template.render(template_context)

        message = {
            "senderAddress": "notifications@mail.ama.microsoft.com",
            "recipients": {
                "to": [{"address": user_email}]
            },
            "content": {
                "subject": subject,
                "html": html_content
            },
        }

        poller = client.begin_send(message)
        result = poller.result()

        logging.info("Email sent successfully.")
        return {
            "status": "success",
            "message": "Email sent successfully."
        }

    except Exception as ex:
        logging.error(f"Exception occurred: {str(ex)}")
        return {
            "status": "error",
            "message": "Failed to send email.",
            "details": str(ex)
        }


def send_impact_tracker_email(user_email, task_data=None,custom_db_schema=None):
    """
    Send impact tracker reminder email.

    Args:
        user_email: Recipient email address
        task_data: List of task data to include in email

    Returns:
        Result from email client
    """
    logging.info("Processing impact tracker email sending request.")

    client = EmailClient(
        endpoint="https://cap-dev-dms-gai-communication-service.unitedstates.communication.azure.com",
        credential=get_secure_credential()
    )

    # Load and render the Jinja template
    template = jinja_env.get_template('impact_email.jinja')

    # Use custom schema if provided, otherwise use the imported default
    schema = custom_db_schema if custom_db_schema else db_schema

    # Determine APP_URL based on environment
    app_url = 'https://qa.ama.microsoft.com/impact-tracker' if schema and schema.lower() == 'staging' else 'https://ama.microsoft.com/impact-tracker'

    # Prepare template context
    template_context = {
        'user_name': 'AMA User',
        'tasks': task_data if task_data else [],
        'task_count': len(task_data) if task_data else 0,
        'APP_URL': app_url
    }

    html_content = template.render(template_context)
    message = {
        "senderAddress": "notifications@mail.ama.microsoft.com",
        "recipients": {
            "to": [{"address": user_email}]
        },
        "content": {
            "subject": "Submit your Impact",
            "html": html_content
        },
    }

    logging.info(f"Sending Impact Tracker Reminder Mail to {user_email}")

    poller = client.begin_send(message)
    result = poller.result()

    return result


def send_impact_tracker_summary_email(recipients, email_results, elapsed_time=None):
    """
    Send impact tracker email summary to core app team.

    Args:
        recipients: List of email addresses to send summary to
        email_results: Dictionary containing the email sending results
        elapsed_time: Time taken in seconds to send all emails

    Returns:
        dict: Status of email send operation
    """
    logging.info(f"Sending impact tracker summary email to {len(recipients)} recipient(s).")

    try:
        client = EmailClient(
            endpoint="https://cap-dev-dms-gai-communication-service.unitedstates.communication.azure.com",
            credential=get_secure_credential()
        )

        # Convert timestamp to PST for display
        now_pst = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles"))
        timestamp_pst = now_pst.strftime("%Y-%m-%d %H:%M:%S PST")

        data = email_results.get("data", {})
        total_users = data.get("total_users", 0)
        successful_sends = data.get("successful_sends", 0)
        failed_sends = data.get("failed_sends", 0)
        skipped_no_tasks = data.get("skipped_no_tasks", 0)
        successful_recipients = data.get("successful_recipients", [])
        failed_recipients = data.get("failed_recipients", [])

        # Determine status icon
        if failed_sends == 0:
            status_icon = "✅"
            status_text = "SUCCESS"
        elif successful_sends > 0:
            status_icon = "🟡"
            status_text = "PARTIAL SUCCESS"
        else:
            status_icon = "❌"
            status_text = "FAILED"

        # Load and render the Jinja template
        template = jinja_env.get_template('impact_intercept_status_email.jinja')

        # Format elapsed time
        elapsed_time_str = f"{elapsed_time / 60:.2f} minutes" if elapsed_time is not None else "N/A"

        template_context = {
            'status_icon': status_icon,
            'status_text': status_text,
            'timestamp_pst': timestamp_pst,
            'total_users': total_users,
            'successful_sends': successful_sends,
            'failed_sends': failed_sends,
            'skipped_no_tasks': skipped_no_tasks,
            'successful_recipients': successful_recipients,
            'failed_recipients': failed_recipients,
            'elapsed_time': elapsed_time_str
        }

        html_content = template.render(template_context)

        # Add db_schema to subject if it exists
        schema_prefix = ""
        if db_schema and db_schema.strip():
            schema_prefix = f"[{db_schema}] "

        subject = f"{status_icon} {schema_prefix}Impact Tracker Email Summary - {status_text} - {timestamp_pst}"

        # Prepare recipients list
        recipient_list = [{"address": email} for email in recipients]

        message = {
            "senderAddress": "notifications@mail.ama.microsoft.com",
            "recipients": {
                "to": recipient_list
            },
            "content": {
                "subject": subject,
                "html": html_content
            },
        }

        poller = client.begin_send(message)
        result = poller.result()

        logging.info(f"Impact tracker summary email sent successfully. Status: {result['status']}")

        return {
            "status": "success",
            "message": f"Impact tracker summary email sent to {len(recipients)} recipient(s).",
            "email_status": result['status']
        }

    except Exception as ex:
        logging.error(f"Failed to send impact tracker summary email: {str(ex)}")
        return {
            "status": "error",
            "message": "Failed to send impact tracker summary email.",
            "details": str(ex)
        }


def send_health_check_email(recipients, health_results):
    """
    Send health check report email with detailed performance metrics.

    Generates an HTML email with health check results, including status icons,
    failed checks alerts, and usage statistics.

    Args:
        recipients (list): List of recipient email addresses.
        health_results (dict): Health check results containing:
            - overall_status: "healthy", "slow", or "unhealthy"
            - summary: dict with total_checks, passed, failed, avg_latency
            - checks: list of individual check results
            - usage_statistics: optional usage metrics

    Returns:
        dict: Status of email send operation with 'status', 'message', and optional 'details'.
    """
    logging.info(f"Processing health check email for {len(recipients)} recipient(s).")

    try:
        client = EmailClient(
            endpoint="https://cap-dev-dms-gai-communication-service.unitedstates.communication.azure.com",
            credential=get_secure_credential()
        )

        # Calculate next check time (1 hour from now)
        from datetime import timedelta
        next_check = datetime.now(timezone.utc) + timedelta(hours=1)
        next_check_str = next_check.strftime("%Y-%m-%d %H:%M:%S UTC")

        # Convert timestamp to PST
        now_pst = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles"))
        timestamp_pst = now_pst.strftime("%Y-%m-%d %H:%M:%S PST")

        # Prepare failed checks for alert section
        failed_checks = [
            {
                "category": check["category"],
                "instance": check["instance"],
                "error": check.get("error", "Unknown error")
            }
            for check in health_results.get("checks", [])
            if check.get("status") != "healthy"
        ]

        # Load and render the Jinja template
        template = jinja_env.get_template('health_check_email.jinja')

        template_context = {
            'timestamp': health_results.get("timestamp", ""),
            'timestamp_pst': timestamp_pst,
            'overall_status': health_results.get("overall_status", "unknown"),
            'trigger': health_results.get("trigger", "unknown"),
            'summary': health_results.get("summary", {
                "total_checks": 0,
                "passed": 0,
                "failed": 0,
                "avg_latency": 0.0
            }),
            'checks': health_results.get("checks", []),
            'failed_checks': failed_checks,
            'next_check_time': next_check_str,
            'test_statistics': health_results.get("test_statistics", None),
            'usage_statistics': health_results.get("usage_statistics", None)
        }

        html_content = template.render(template_context)

        # Determine subject line based on status
        status_text = health_results.get("overall_status", "UNKNOWN").upper()
        
        # Convert timestamp to PST for subject line
        now_pst = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles"))
        timestamp_short_pst = now_pst.strftime("%Y-%m-%d %H:%M PST")
        
        # Add status icon based on overall status
        overall_status = health_results.get("overall_status")
        if overall_status == "healthy":
            status_icon = "✅"
        elif overall_status == "slow":
            status_icon = "🟡"
        else:
            status_icon = "❌"

        # Add db_schema to subject if it exists and is not empty
        schema_prefix = ""
        if db_schema and db_schema.strip():
            schema_prefix = f"[{db_schema}] "

        subject = f"{status_icon} {schema_prefix}[Health Check] Critical Functions - {status_text} - {timestamp_short_pst}"

        # Prepare recipients list
        recipient_list = [{"address": email} for email in recipients]

        message = {
            "senderAddress": "notifications@mail.ama.microsoft.com",
            "recipients": {
                "to": recipient_list
            },
            "content": {
                "subject": subject,
                "html": html_content
            },
        }

        logging.info(f"Sending health check email to {len(recipients)} recipients: {recipients}")

        poller = client.begin_send(message)
        result = poller.result()

        logging.info(f"Health check email sent successfully. Status: {result['status']}")

        return {
            "status": "success",
            "message": f"Health check email sent successfully to {len(recipients)} recipient(s).",
            "email_status": result['status']
        }

    except Exception as ex:
        logging.error(f"Failed to send health check email: {str(ex)}")
        return {
            "status": "error",
            "message": "Failed to send health check email.",
            "details": str(ex)
        }
