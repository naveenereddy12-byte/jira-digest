import traceback
from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from config import Config
from jira_client import fetch_tickets, group_tickets_by_assignee
from email_sender import send_digest_to_all

# Shared state so the web UI can display job history
job_history = []
scheduler = None


def daily_digest_job():
    """The scheduled job: fetch tickets, group by assignee, email each person."""
    run = {
        "started_at": datetime.now().isoformat(),
        "status": "running",
        "results": [],
        "error": None,
    }
    job_history.append(run)
    # Keep only last 50 runs
    if len(job_history) > 50:
        job_history.pop(0)

    try:
        print(f"[SCHEDULER] Daily digest job started at {run['started_at']}")

        sprint = Config.CURRENT_SPRINT
        project = Config.JIRA_PROJECT or "HEMS"
        sprint_jql = f'project = {project} AND type IN (Task, Bug, Story) AND fixversion = "{sprint}" ORDER BY status ASC, key ASC, created DESC'
        print(f"[SCHEDULER] Fetching tickets for sprint: {sprint}")
        result = fetch_tickets(jql=sprint_jql)
        if not result["success"]:
            run["status"] = "error"
            run["error"] = result["error"]
            print(f"[SCHEDULER] Failed to fetch tickets: {result['error']}")
            return

        tickets = result["tickets"]
        if not tickets:
            run["status"] = "completed"
            run["results"] = []
            print("[SCHEDULER] No tickets found – nothing to send.")
            return

        grouped = group_tickets_by_assignee(tickets)
        send_results = send_digest_to_all(grouped, sprint_name=sprint)

        run["status"] = "completed"
        run["results"] = send_results
        run["total_tickets"] = len(tickets)
        run["total_assignees"] = len(grouped)
        run["finished_at"] = datetime.now().isoformat()

        sent_ok = sum(1 for r in send_results if r.get("success"))
        print(f"[SCHEDULER] Digest sent to {sent_ok}/{len(send_results)} assignees ({len(tickets)} tickets).")

    except Exception as e:
        traceback.print_exc()
        run["status"] = "error"
        run["error"] = str(e)


def start_scheduler():
    """Start the APScheduler background scheduler."""
    global scheduler
    if scheduler and scheduler.running:
        return scheduler

    scheduler = BackgroundScheduler()

    hour, minute = Config.EOD_TIME.split(":")
    trigger = CronTrigger(hour=int(hour), minute=int(minute), timezone=Config.TIMEZONE)

    scheduler.add_job(daily_digest_job, trigger, id="daily_digest", replace_existing=True)
    scheduler.start()
    print(f"[SCHEDULER] Started – daily digest scheduled at {Config.EOD_TIME} {Config.TIMEZONE}")
    return scheduler


def stop_scheduler():
    """Shut down the scheduler gracefully."""
    global scheduler
    if scheduler and scheduler.running:
        scheduler.shutdown(wait=False)
        print("[SCHEDULER] Stopped")
