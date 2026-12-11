import os
import atexit
from datetime import datetime

from flask import Flask, render_template, request, jsonify, send_file, Response
from flask_cors import CORS

from config import Config
from jira_client import (
    fetch_tickets,
    fetch_sprints,
    fetch_all_sprints,
    fetch_projects,
    fetch_boards,
    group_tickets_by_assignee,
    get_status_summary,
    get_priority_summary,
)
from email_sender import send_digest_to_all, send_to_teams, send_to_group_chat, send_test_minimal_to_group_chat, build_email_html, get_auth_status
from dashboard_image import generate_dashboard_image, save_dashboard_image
from scheduler import start_scheduler, stop_scheduler, daily_digest_job, job_history

app = Flask(__name__)
CORS(app)

# ---------------------------------------------------------------------------
# Start the background scheduler when the app boots
# ---------------------------------------------------------------------------
sched = start_scheduler()
atexit.register(stop_scheduler)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html", current_sprint=Config.CURRENT_SPRINT, current_project=Config.JIRA_PROJECT or "HEMS")


# ---------------------------------------------------------------------------
# API – Jira
# ---------------------------------------------------------------------------
def _build_sprint_jql(sprint_name, project=None):
    """Build JQL for a specific sprint (fix version) and project."""
    proj = project or Config.JIRA_PROJECT or "HEMS"
    return f'project = {proj} AND type IN (Task, Bug, Story) AND fixversion = "{sprint_name}" ORDER BY status ASC, key ASC, created DESC'


@app.route("/api/projects", methods=["GET"])
def api_get_projects():
    """Fetch all accessible Jira projects."""
    result = fetch_projects()
    return jsonify(result)


@app.route("/api/sprints", methods=["GET"])
def api_get_sprints():
    """Fetch available sprints (fix versions) for a project."""
    project = request.args.get("project", None)
    result = fetch_sprints(project_key=project)
    return jsonify(result)


@app.route("/api/all-sprints", methods=["GET"])
def api_get_all_sprints():
    """Fetch sprints for ALL projects."""
    result = fetch_all_sprints()
    return jsonify(result)


@app.route("/api/tickets", methods=["GET"])
def api_get_tickets():
    """Fetch Jira tickets using default or custom JQL."""
    sprint = request.args.get("sprint", None)
    project = request.args.get("project", None)
    jql = request.args.get("jql", None)
    if sprint and not jql:
        jql = _build_sprint_jql(sprint, project=project)
    result = fetch_tickets(jql=jql)
    if result["success"]:
        grouped = group_tickets_by_assignee(result["tickets"])
        result["grouped"] = {
            name: {
                "assignee_name": data["assignee_name"],
                "assignee_email": data["assignee_email"],
                "ticket_count": len(data["tickets"]),
                "tickets": data["tickets"],
            }
            for name, data in grouped.items()
        }
        result["status_summary"] = get_status_summary(result["tickets"])
        result["priority_summary"] = get_priority_summary(result["tickets"])
    return jsonify(result)


@app.route("/api/send-digest", methods=["POST"])
def api_send_digest():
    """Manually trigger digest emails to all assignees."""
    sprint = request.json.get("sprint") if request.is_json else None
    project = request.json.get("project") if request.is_json else None
    jql = request.json.get("jql") if request.is_json else None
    if sprint and not jql:
        jql = _build_sprint_jql(sprint, project=project)
    result = fetch_tickets(jql=jql)
    if not result["success"]:
        return jsonify({"success": False, "error": result["error"]}), 500

    if not result["tickets"]:
        return jsonify({"success": True, "message": "No tickets found", "sent": []})

    grouped = group_tickets_by_assignee(result["tickets"])
    send_results = send_digest_to_all(grouped, sprint_name=sprint)
    return jsonify({
        "success": True,
        "total_tickets": len(result["tickets"]),
        "total_assignees": len(grouped),
        "sent": send_results,
    })


@app.route("/api/send-test-teams", methods=["POST"])
def api_send_test_teams():
    """Send a test digest card to the Teams channel using real Jira tickets."""
    sprint = request.json.get("sprint") if request.is_json else None
    project = request.json.get("project") if request.is_json else None
    jql = request.json.get("jql") if request.is_json else None
    if sprint and not jql:
        jql = _build_sprint_jql(sprint, project=project)
    result = fetch_tickets(jql=jql)
    if not result["success"]:
        return jsonify({"success": False, "error": result["error"]}), 500

    if not result["tickets"]:
        return jsonify({"success": False, "error": "No tickets found"})

    grouped = group_tickets_by_assignee(result["tickets"])
    send_results = send_digest_to_all(grouped, sprint_name=sprint)
    return jsonify({
        "success": True,
        "ticket_count": len(result["tickets"]),
        "assignee_count": len(grouped),
        "results": send_results,
    })


@app.route("/api/send-test-group-chat", methods=["POST"])
def api_send_test_group_chat():
    """Send a test digest card to the Teams GROUP CHAT only."""
    if not Config.TEAMS_GROUP_CHAT_URL:
        return jsonify({"success": False, "error": "TEAMS_GROUP_CHAT_URL not set in .env. Create a separate Power Automate workflow for group chat."}), 400
    sprint = request.json.get("sprint") if request.is_json else None
    project = request.json.get("project") if request.is_json else None
    jql = request.json.get("jql") if request.is_json else None
    if sprint and not jql:
        jql = _build_sprint_jql(sprint, project=project)
    result = fetch_tickets(jql=jql)
    if not result["success"]:
        return jsonify({"success": False, "error": result["error"]}), 500
    if not result["tickets"]:
        return jsonify({"success": False, "error": "No tickets found"})
    gc_result = send_to_group_chat(result["tickets"], sprint_name=sprint)
    return jsonify(gc_result)


@app.route("/api/send-minimal-group-chat", methods=["POST"])
def api_send_minimal_group_chat():
    """Send a tiny test Adaptive Card to group chat to verify the flow works."""
    if not Config.TEAMS_GROUP_CHAT_URL:
        return jsonify({"success": False, "error": "TEAMS_GROUP_CHAT_URL not set"}), 400
    result = send_test_minimal_to_group_chat()
    return jsonify(result)


@app.route("/api/trigger-now", methods=["POST"])
def api_trigger_now():
    """Manually run the scheduled digest job immediately."""
    daily_digest_job()
    latest = job_history[-1] if job_history else {}
    return jsonify({"success": True, "run": latest})


# ---------------------------------------------------------------------------
# API – Scheduler / Config
# ---------------------------------------------------------------------------
@app.route("/api/history", methods=["GET"])
def api_history():
    """Return recent job run history."""
    return jsonify({"history": list(reversed(job_history))})


@app.route("/api/auth-status", methods=["GET"])
def api_auth_status():
    """Return notification delivery status."""
    return jsonify(get_auth_status())


@app.route("/api/jira-board", methods=["GET"])
def api_jira_board():
    """Return Jira board URLs for a project."""
    server = Config.JIRA_SERVER.rstrip("/")
    project = request.args.get("project", None) or Config.JIRA_PROJECT or "HEMS"
    sprint = request.args.get("sprint", None) or Config.CURRENT_SPRINT

    # Fetch actual board IDs from Jira Agile API
    boards_result = fetch_boards(project)
    boards = boards_result.get("boards", [])
    board_id = boards[0]["id"] if boards else None

    # Build URLs — use board ID if found, otherwise use /browse/ patterns
    if board_id:
        board_url = f"{server}/jira/software/projects/{project}/boards/{board_id}"
        backlog_url = f"{server}/jira/software/projects/{project}/boards/{board_id}/backlog"
        timeline_url = f"{server}/jira/software/projects/{project}/boards/{board_id}/timeline"
    else:
        # Fallback: use /browse/ which always works on Atlassian Cloud
        board_url = f"{server}/browse/{project}"
        backlog_url = f"{server}/browse/{project}"
        timeline_url = f"{server}/browse/{project}"

    # Sprint-specific JQL search URL (always works)
    sprint_jql = f'project = {project} AND fixversion = "{sprint}"' if sprint else f'project = {project}'
    sprint_search_url = f"{server}/issues/?jql={sprint_jql}"

    return jsonify({
        "server": server,
        "project": project,
        "board_id": board_id,
        "boards": boards,
        "current_sprint": sprint,
        "board_url": board_url,
        "backlog_url": backlog_url,
        "timeline_url": timeline_url,
        "project_url": f"{server}/browse/{project}",
        "sprint_url": sprint_search_url,
        "create_url": f"{server}/secure/CreateIssueAction!default.jspa",
    })


@app.route("/api/config", methods=["GET"])
def api_config():
    """Return non-secret configuration status."""
    auth = get_auth_status()
    return jsonify({
        "jira_configured": Config.is_jira_configured(),
        "teams_configured": Config.is_teams_configured(),
        "teams_channel_configured": bool(Config.TEAMS_WEBHOOK_URL),
        "teams_group_chat_count": len(Config.get_group_chat_urls()),
        "jira_server": Config.JIRA_SERVER,
        "jira_project": Config.JIRA_PROJECT,
        "jql": Config.JIRA_JQL,
        "eod_time": Config.EOD_TIME,
        "timezone": Config.TIMEZONE,
        "auth": auth,
    })


# ---------------------------------------------------------------------------
# API – Dashboard Image
# ---------------------------------------------------------------------------
@app.route("/api/dashboard-image", methods=["GET"])
def api_dashboard_image():
    """Generate and return the dashboard as a PNG image."""
    sprint = request.args.get("sprint", None)
    project = request.args.get("project", None)
    jql = request.args.get("jql", None)
    if sprint and not jql:
        jql = _build_sprint_jql(sprint, project=project)
    result = fetch_tickets(jql=jql)
    if not result["success"]:
        return jsonify({"success": False, "error": result["error"]}), 500
    if not result["tickets"]:
        return jsonify({"success": False, "error": "No tickets found"})
    sprint_name = sprint or Config.CURRENT_SPRINT
    img_bytes, _ = generate_dashboard_image(result["tickets"], sprint_name=sprint_name)
    return Response(img_bytes, mimetype="image/png",
                    headers={"Content-Disposition": "inline; filename=dashboard.png"})


@app.route("/dashboard-view", methods=["GET"])
def dashboard_view():
    """Fullscreen dashboard image viewer — opened from Teams digest."""
    img_url = request.args.get("img", "")
    sprint = request.args.get("sprint", "HEMS Sprint")
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{sprint} Dashboard</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{background:#0f172a;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:system-ui,sans-serif}}
img{{max-width:98vw;max-height:92vh;border-radius:12px;box-shadow:0 8px 32px rgba(0,0,0,.5);cursor:zoom-in;transition:transform .3s}}
img.zoomed{{transform:scale(1.5);cursor:zoom-out}}
.title{{color:#94a3b8;font-size:13px;padding:12px;text-align:center;letter-spacing:.5px}}
</style></head><body>
<p class="title">{sprint} — Click image to zoom</p>
<img src="{img_url}" alt="Dashboard" onclick="this.classList.toggle('zoomed')">
</body></html>"""


@app.route("/api/dashboard-html", methods=["GET"])
def api_dashboard_html():
    """Generate and return a full HTML dashboard with embedded chart image."""
    jql = request.args.get("jql", None)
    result = fetch_tickets(jql=jql)
    if not result["success"]:
        return f"<h1>Error</h1><p>{result['error']}</p>", 500
    if not result["tickets"]:
        return "<h1>No tickets found</h1>"
    _, img_b64 = generate_dashboard_image(result["tickets"])
    html = build_email_html("ALL", result["tickets"])
    chart_section = f'''<div style="max-width:960px;margin:16px auto;background:#fff;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;padding:16px">
        <img src="data:image/png;base64,{img_b64}" style="width:100%;border-radius:8px" alt="Dashboard Chart">
    </div>'''
    html = html.replace("</div><!--CHART_PLACEHOLDER-->", chart_section, 1) if "<!--CHART_PLACEHOLDER-->" in html else chart_section + html
    return html


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5002, debug=True, use_reloader=False)
