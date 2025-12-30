# Impact Tracker - Code Documentation

This document covers all the Azure Functions and utility functions related to the Impact Tracker feature.

---

## Overview

The Impact Tracker allows users to submit impact from using AMA on tasks they have completed using the AMA. It tracks business impact, cost avoidance, time savings, and associates submissions with marketing leadership.

### How It Works

There are two ways a user can be prompted to submit impact:

1. **In-Product Intercept** - When user logs into AMA, the system checks if they should see the impact tracker modal
2. **Email Intercept** - A weekly scheduled job sends reminder emails to eligible users

Both paths rely on the same Intercept Logic to determine eligibility.

```mermaid
flowchart TD
    subgraph UserFlow["In-Product Flow"]
        User([User]) --> Login{Login to AMA}
        Login -->|Yes| PushIntercept1{Push Intercept?}
        Login -->|No| EndNoLogin([End])
        PushIntercept1 -->|Yes| InProductIntercept[In Product Intercept]
        PushIntercept1 -->|No| EndNoIntercept1([No Intercept])
        InProductIntercept --> ImpactTracker[Impact Tracker Modal]
        ImpactTracker --> UserAction{User Action}
        UserAction --> FillsForm[User Fills Impact Tracker]
        UserAction --> SnoozesForm[User Snoozes for 7 days]
        FillsForm --> ImpactDB[(Impact Tracking Database)]
        SnoozesForm --> ImpactDB
    end

    subgraph EmailFlow["Email Flow"]
        WeeklyAgent[Weekly Scheduled Agent] --> PushIntercept2{Push Intercept?}
        PushIntercept2 -->|Yes| EmailIntercept[Email Intercept]
        PushIntercept2 -->|No| EndNoIntercept2([No Intercept])
        EmailIntercept --> EmailSent[/Email with link to Impact Tracker/]
    end

    subgraph InterceptLogic["Intercept Logic"]
        UsageDB[(Usage Tracking Database)] --> CheckDate{Last task date > current date - 7?}
        CheckDate -->|No| NoIntercept([No Intercept])
        CheckDate -->|Yes| CheckFilled{Impact tracker filled?}
        CheckFilled -->|Yes| NoIntercept
        CheckFilled -->|No| CheckSnoozed{Snoozed by user for 7 days?}
        CheckSnoozed -->|Yes| NoIntercept
        CheckSnoozed -->|No| ReturnYes([Push Intercept = Yes])
    end

    PushIntercept1 -.->|Intercept Logic Result| InterceptLogic
    PushIntercept2 -.->|Intercept Logic Result| InterceptLogic
```

**Intercept Logic Decision Flow:**

1. Query the Usage Tracking Database for user's last task date
2. If last task date is NOT within the last 7 days, no intercept
3. If impact tracker is already filled for those tasks, no intercept
4. If user has snoozed the intercept within the last 7 days, no intercept
5. Otherwise, push the intercept (either in-product modal or email)

---

## Azure Functions (HTTP Endpoints)

### 1. impacttracker_tasks

Retrieves pending tasks for a user that need impact feedback.

**Route:** `POST /impacttracker/tasks`

**Request Body:**
```json
{
  "parameters": {
    "user_email": "user@example.com"
  }
}
```

**Response (200):**
```json
{
  "success": true,
  "data": [ /* array of task objects */ ],
  "count": 5,
  "message": "Impact tracker tasks retrieved successfully"
}
```

**Error Response (400/500):**
```json
{
  "error": "User email is required"
}
```

---

### 2. impacttracker_leaders

Fetches the list of marketing leadership emails for the impact submission form dropdown.

**Route:** `POST /impacttracker/leadership`

**Request Body:** None required (empty POST)

**Response (200):**
```json
{
  "success": true,
  "data": [ /* array of leadership entries */ ],
  "count": 10,
  "message": "Leadership list for Impact tracker retrieved successfully"
}
```

---

### 3. impacttracker_update

Submits impact feedback for one or more tasks.

**Route:** `POST /impacttracker/update`

**Request Body:**
```json
{
  "parameters": {
    "user_email": "user@example.com",
    "task_submissions": [
      {
        "impact_group_id": "uuid-string",
        "tasks": "Task description",
        "task_type": "Type of task",
        "audience_selected": "Target audience",
        "task_date": "2025-12-01",
        "business_impact": "Description of business impact",
        "cost_avoidance": "Cost savings description",
        "time_saving": "Time saved description",
        "marketing_leadership_email": "leader@example.com"
      }
    ]
  }
}
```

**Response (200):**
```json
{
  "success": true,
  "data": {
    "submission_id": "generated-uuid",
    "submitted_at": "2025-12-12T10:30:00",
    "tasks_submitted": 3,
    "tasks_not_submitted": 0
  },
  "message": "Impact feedback submitted successfully"
}
```

**Critical Logic:**
- Each task in `task_submissions` is processed individually
- If a single task fails, it is tracked in `failed` array but other tasks continue processing
- Returns 500 only if ALL submissions fail (success array is empty)

---

### 4. impacttracker_snooze

Allows users to snooze the impact tracker modal for a specified number of days.

**Route:** `POST /impacttracker/snooze`

**Request Body:**
```json
{
  "parameters": {
    "user_email": "user@example.com",
    "snooze_days": 7,
    "snooze_reason": "Will submit next week"
  }
}
```

**Response (200):**
```json
{
  "success": true,
  "data": {
    "snooze_until": "2025-12-19T10:30:00"
  },
  "message": "Modal snoozed for 7 days"
}
```

**Validation:**
- `snooze_days` must be a valid integer, returns 400 if not

---

### 5. impacttracker_mail

Manually triggers impact tracker reminder email for a specific user.

**Route:** `POST /impacttracker/mail`

**Request Body:**
```json
{
  "parameters": {
    "user_email": "user@example.com"
  }
}
```

**Response (200/207):**
```json
{
  "success": true,
  "data": {
    "total_users": 1,
    "successful_sends": 1,
    "failed_sends": 0,
    "skipped_no_tasks": 0,
    "successful_recipients": ["user@example.com"],
    "failed_recipients": [],
    "timestamp": "2025-12-12T10:30:00Z"
  },
  "message": "Email sending completed. 1 successful, 0 failed."
}
```

**Note:** Returns HTTP 207 (Multi-Status) when some emails failed but others succeeded.

---

## Timer Triggered Function

### 6. impacttracker_mail_trigger

Automated timer trigger that sends impact tracker reminder emails to all eligible users.

**Schedule:** `0 0 9 * * 5` (Every Friday at 9:00 AM UTC)

**Critical Logic:**
- Controlled by environment variable `trigger_impact_intercept`
- Only runs if `trigger_impact_intercept == "1"`
- Fetches all unique AMA users via `get_unique_ama_users()`
- Sends individual emails to each user with pending tasks
- After processing all users, sends a summary email to core app team (defined in `HEALTH_CHECK_EMAIL_RECIPIENTS`)

**Environment Variable:**
```
trigger_impact_intercept=1   # Enable the trigger
trigger_impact_intercept=0   # Disable the trigger (default)
```

---

## Utility Functions (utils/utils_db.py)

### get_impact_tracker_tasks(user_email)

Fetches tasks that need impact feedback for a specific user.

**Input:**
- `user_email` (string): User's email address

**Output:**
- List of dictionaries containing task data

**Database Call:**
```sql
EXEC {db_schema}.GetAMAUserTasks @user_email
```

---

### get_impact_leadership()

Retrieves the list of marketing leadership for the dropdown.

**Input:** None

**Output:**
- List of dictionaries containing leadership data

**Database Call:**
```sql
EXEC {db_schema}.GetAMALeaders
```

---

### get_unique_ama_users()

Fetches all users who should receive impact tracker emails.

**Input:** None

**Output:**
- List of dictionaries with `user_email` key

**Database Call:**
```sql
EXEC {db_schema}.GetAMAUsersForMail
```

---

### update_impact_tracker(user_email, task_submissions)

Inserts impact feedback records into the database.

**Input:**
- `user_email` (string): User's email
- `task_submissions` (list): Array of submission objects

**Output:**
- `submission_results` (dict): Contains `success` and `failed` arrays of impact_group_ids
- `inserted_uuid` (string): UUID of the last inserted record
- `impact_updated_on` (datetime): Timestamp of the update

**Database Call:**
```sql
EXEC {db_schema}.AddAMAImpactTracker 
  @impact_group_id, @user_email, @tasks, @task_type,
  @audience_selected, @task_date, @impact_updated_on,
  @business_impact, @cost_avoidance, @time_saving,
  @marketing_leadership_email
```

**Critical Logic:**
- Each submission is processed in its own try-catch block
- Database connection is opened and closed per submission
- Failed submissions do not stop processing of remaining submissions

---

### snooze_impact_tracker(user_email, snooze_days, reason)

Records a snooze request for the impact tracker modal.

**Input:**
- `user_email` (string): User's email
- `snooze_days` (int): Number of days to snooze
- `reason` (string): Reason for snoozing

**Output:**
- `snooze_until` (datetime): Date until which the modal is snoozed

**Database Call:**
```sql
EXEC {db_schema}.SnoozeImpactForm @user_email, @snooze_days, @reason
```

---

## Utility Functions (utils/utils_email.py)

### process_impact_tracker_emails(unique_users)

Processes and sends impact tracker emails to a list of users.

**Input:**
- `unique_users` (list): List of dictionaries with `user_email` key

**Output:**
- `success` (bool): True if no emails failed
- `response_data` (dict): Summary of email sending results

**Critical Logic:**
1. Iterates through each user
2. Fetches tasks for the user via `get_impact_tracker_tasks()`
3. Skips users with no pending tasks
4. Sends email via `send_impact_tracker_email()`
5. Tracks success, failed, and skipped counts
6. After all users processed, sends summary email to core app team

---

### send_impact_tracker_email(user_email, task_data)

Sends the actual impact tracker reminder email to a user.

**Input:**
- `user_email` (string): Recipient email
- `task_data` (list): Task data to include in email

**Output:**
- Result object from Azure Communication Services email client

**Template Used:** `templates/impact_email.jinja`

**Email Details:**
- Subject: "Submit your Impact"
- Sender: `notifications@mail.ama.microsoft.com`

---

### send_impact_tracker_summary_email(recipients, email_results)

Sends a summary email to the core app team after processing impact tracker emails.

**Input:**
- `recipients` (list): List of email addresses
- `email_results` (dict): Summary data from `process_impact_tracker_emails()`

**Output:**
- Status dict with success/error information

**Template Used:** `templates/impact_intercept_status_email.jinja`

**Email Subject Format:**
```
[status_icon] [db_schema] Impact Tracker Email Summary - [STATUS] - [timestamp PST]
```

---

## Related Templates

| Template File | Used By |
|---------------|---------|
| `impact_email.jinja` | `send_impact_tracker_email()` |
| `impact_intercept_status_email.jinja` | `send_impact_tracker_summary_email()` |

---

## Configuration

| Environment Variable | Default | Description |
|---------------------|---------|-------------|
| `trigger_impact_intercept` | `"0"` | Controls whether timer trigger sends emails |

---

## Database Stored Procedures

| Procedure | Purpose |
|-----------|---------|
| `GetAMAUserTasks` | Get pending tasks for a user |
| `GetAMALeaders` | Get marketing leadership list |
| `GetAMAUsersForMail` | Get users eligible for email reminders |
| `AddAMAImpactTracker` | Insert impact feedback record |
| `SnoozeImpactForm` | Record snooze request |
