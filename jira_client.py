import traceback
from datetime import datetime
from jira import JIRA
from config import Config


def get_jira_connection():
    """Create and return a JIRA client instance."""
    return JIRA(
        server=Config.JIRA_SERVER,
        basic_auth=(Config.JIRA_EMAIL, Config.JIRA_API_TOKEN),
    )


def fetch_tickets(jql=None, max_results=200):
    """Fetch Jira tickets using the given JQL query.

    Returns a list of dicts with ticket details grouped by assignee.
    """
    jql = jql or Config.JIRA_JQL
    try:
        jira = get_jira_connection()
        issues = jira.search_issues(
            jql,
            maxResults=max_results,
            fields="summary,status,priority,assignee,reporter,created,updated,issuetype,labels,components",
        )

        tickets = []
        for issue in issues:
            fields = issue.fields
            assignee = fields.assignee
            reporter = fields.reporter
            tickets.append({
                "key": issue.key,
                "summary": fields.summary,
                "status": str(fields.status),
                "priority": str(fields.priority) if fields.priority else "None",
                "issue_type": str(fields.issuetype),
                "assignee_name": assignee.displayName if assignee else "Unassigned",
                "assignee_email": assignee.emailAddress if assignee and hasattr(assignee, "emailAddress") else None,
                "assignee_account_id": assignee.accountId if assignee and hasattr(assignee, "accountId") else None,
                "reporter_name": reporter.displayName if reporter else "Unknown",
                "reporter_email": reporter.emailAddress if reporter and hasattr(reporter, "emailAddress") else None,
                "created": str(fields.created),
                "updated": str(fields.updated),
                "labels": fields.labels or [],
                "components": [str(c) for c in (fields.components or [])],
                "url": f"{Config.JIRA_SERVER}/browse/{issue.key}",
            })

        return {"success": True, "tickets": tickets, "total": len(tickets), "jql": jql}

    except Exception as e:
        traceback.print_exc()
        return {"success": False, "error": str(e), "tickets": [], "total": 0, "jql": jql}


def fetch_projects():
    """Return configured Jira projects.

    Uses JIRA_PROJECTS from .env. Optionally enriches with names from the API.
    """
    configured = Config.get_project_list()
    if not configured:
        return {"success": True, "projects": []}

    projects = []
    # Try to get project names from Jira API, fall back to key as name
    try:
        jira = get_jira_connection()
        for key in configured:
            try:
                p = jira.project(key)
                projects.append({"key": p.key, "name": p.name, "id": p.id})
            except Exception:
                projects.append({"key": key, "name": key, "id": None})
    except Exception:
        # If Jira connection fails entirely, just use the keys
        projects = [{"key": k, "name": k, "id": None} for k in configured]

    return {"success": True, "projects": projects}


def fetch_sprints(project_key=None):
    """Fetch fix versions (sprints) for a given project (or the default)."""
    try:
        jira = get_jira_connection()
        project = project_key or Config.JIRA_PROJECT or "HEMS"
        versions = jira.project_versions(project)
        sprints = []
        for v in versions:
            sprints.append({
                "id": v.id,
                "name": v.name,
                "project": project,
                "released": getattr(v, "released", False),
                "release_date": getattr(v, "releaseDate", None),
                "description": getattr(v, "description", ""),
            })
        # Sort: unreleased first (current sprints), then by name descending
        sprints.sort(key=lambda s: (s["released"], s["name"]), reverse=False)
        sprints.sort(key=lambda s: s["released"])
        return {"success": True, "sprints": sprints}
    except Exception as e:
        traceback.print_exc()
        return {"success": False, "error": str(e), "sprints": []}


def fetch_all_sprints():
    """Fetch sprints for ALL configured/accessible projects."""
    projects_result = fetch_projects()
    if not projects_result["success"]:
        return {"success": False, "error": projects_result["error"], "projects": {}}

    all_sprints = {}
    errors = []
    for p in projects_result["projects"]:
        key = p["key"]
        result = fetch_sprints(key)
        if result["success"]:
            all_sprints[key] = {
                "project_name": p["name"],
                "sprints": result["sprints"],
            }
        else:
            errors.append({"project": key, "error": result["error"]})
            all_sprints[key] = {
                "project_name": p["name"],
                "sprints": [],
                "error": result["error"],
            }

    return {
        "success": True,
        "projects": all_sprints,
        "project_list": projects_result["projects"],
        "errors": errors,
    }


def fetch_boards(project_key=None):
    """Fetch Jira boards for the given project using REST API.

    Returns a list of board dicts with id, name, and type.
    """
    import requests
    project_key = project_key or Config.JIRA_PROJECT or "HEMS"
    try:
        url = f"{Config.JIRA_SERVER.rstrip('/')}/rest/agile/1.0/board"
        resp = requests.get(
            url,
            params={"projectKeyOrId": project_key, "maxResults": 50},
            auth=(Config.JIRA_EMAIL, Config.JIRA_API_TOKEN),
        )
        if resp.status_code == 200:
            data = resp.json()
            boards = []
            for b in data.get("values", []):
                boards.append({
                    "id": b["id"],
                    "name": b.get("name", ""),
                    "type": b.get("type", ""),
                })
            return {"success": True, "boards": boards}
        else:
            return {"success": False, "error": f"HTTP {resp.status_code}", "boards": []}
    except Exception as e:
        traceback.print_exc()
        return {"success": False, "error": str(e), "boards": []}


def group_tickets_by_assignee(tickets):
    """Group a list of ticket dicts by assignee name."""
    grouped = {}
    for t in tickets:
        name = t["assignee_name"]
        if name not in grouped:
            grouped[name] = {
                "assignee_name": name,
                "assignee_email": t["assignee_email"],
                "assignee_account_id": t.get("assignee_account_id"),
                "tickets": [],
            }
        grouped[name]["tickets"].append(t)
    return grouped


def get_status_summary(tickets):
    """Return a dict counting tickets per status."""
    summary = {}
    for t in tickets:
        status = t["status"]
        summary[status] = summary.get(status, 0) + 1
    return summary


def get_priority_summary(tickets):
    """Return a dict counting tickets per priority."""
    summary = {}
    for t in tickets:
        pri = t["priority"]
        summary[pri] = summary.get(pri, 0) + 1
    return summary
