import os
import traceback
import requests
from datetime import datetime
from collections import Counter, defaultdict
from urllib.parse import quote
from config import Config

def _base_jql(sprint=None):
    project = Config.JIRA_PROJECT or "HEMS"
    sprint = sprint or Config.CURRENT_SPRINT
    return f'project = {project} AND type IN (Task, Bug, Story) AND fixversion = "{sprint}"'
_FREEIMAGE_API_KEY = "6d207e02198a847aa98d0a2a901485a5"  # freeimage.host free tier
_DONE_STATUSES = {"Closed", "Fixed", "Done", "Deployed-Staging", "Deployed-Integration", "Verified", "Verified-Staging", "Verified-Integration"}
_HIDE_STATUSES = {"Closed", "Verified", "Verified-Staging", "Verified-Integration"}
_RISK_STATUSES = {"Blocked", "New", "Rejected"}


def _jira_url(jql):
    return f"{Config.JIRA_SERVER}/issues/?jql={quote(jql)}"


def _filter_url(field, value, sprint=None):
    jql = f'{_base_jql(sprint)} AND {field} = "{value}" ORDER BY status ASC'
    return _jira_url(jql)


def _count_sorted(items):
    return sorted(Counter(items).items(), key=lambda x: -x[1])


# ─────────────────────── Markdown Table Builders ───────────────────────

def _status_table(tickets):
    counts = _count_sorted(t["status"] for t in tickets)
    total = len(tickets)
    lines = ["| Status | Count | % |", "|:---|---:|---:|"]
    for status, count in counts:
        pct = round(count / total * 100)
        url = _filter_url("status", status)
        lines.append(f"| [{status}]({url}) | **{count}** | {pct}% |")
    lines.append(f"| **Total** | **{total}** | **100%** |")
    return "\n".join(lines)


def _assignee_table(tickets):
    counts = _count_sorted(t["assignee_name"] for t in tickets)
    lines = ["| Assignee | Count |", "|:---|---:|"]
    for name, count in counts:
        url = _filter_url("assignee", name)
        lines.append(f"| [{name}]({url}) | **{count}** |")
    lines.append(f"| **Total** | **{len(tickets)}** |")
    return "\n".join(lines)


def _priority_table(tickets):
    counts = _count_sorted(t["priority"] for t in tickets)
    lines = ["| Priority | Count |", "|:---|---:|"]
    for priority, count in counts:
        url = _filter_url("priority", priority)
        lines.append(f"| [{priority}]({url}) | **{count}** |")
    lines.append(f"| **Total** | **{len(tickets)}** |")
    return "\n".join(lines)


def _issue_table(tickets):
    lines = [
        "| Type | Key | Summary | Assignee | Priority | Status | Updated |",
        "|:---|:---|:---|:---|:---|:---|:---|",
    ]
    for t in tickets:
        summary = t["summary"][:42].replace("|", "/")
        updated = t["updated"][:10] if t["updated"] else "-"
        name = t["assignee_name"].split()[0] if t["assignee_name"] else "-"
        lines.append(
            f"| {t['issue_type']} | [{t['key']}]({t['url']}) "
            f"| {summary} | {name} | {t['priority']} | {t['status']} | {updated} |"
        )
    return "\n".join(lines)


def _risk_table(tickets):
    blocked = [t for t in tickets if t["status"] == "Blocked"]
    high_pri = [t for t in tickets if t["priority"] in ("Highest", "High") and t["status"] not in _DONE_STATUSES]
    stale_new = [t for t in tickets if t["status"] == "New"]

    risks = []
    for t in blocked:
        risks.append(("BLOCKED", t["key"], t["url"], t["summary"][:40], t["assignee_name"], t["priority"]))
    for t in high_pri:
        if t["status"] != "Blocked":
            risks.append(("HIGH PRI", t["key"], t["url"], t["summary"][:40], t["assignee_name"], t["status"]))
    for t in stale_new:
        if t["priority"] not in ("Highest", "High"):
            risks.append(("NOT STARTED", t["key"], t["url"], t["summary"][:40], t["assignee_name"], t["priority"]))

    if not risks:
        return "No sprint risks identified."

    lines = [
        "| Risk | Key | Summary | Owner | Detail |",
        "|:---|:---|:---|:---|:---|",
    ]
    for risk_type, key, url, summary, owner, detail in risks:
        name = owner.split()[0] if owner else "-"
        lines.append(f"| **{risk_type}** | [{key}]({url}) | {summary} | {name} | {detail} |")
    return "\n".join(lines)


def _risk_summary(tickets):
    total = len(tickets)
    blocked = sum(1 for t in tickets if t["status"] == "Blocked")
    high_open = sum(1 for t in tickets if t["priority"] in ("Highest", "High") and t["status"] not in _DONE_STATUSES)
    new_count = sum(1 for t in tickets if t["status"] == "New")
    done_count = sum(1 for t in tickets if t["status"] in _DONE_STATUSES)
    pct_done = round(done_count / total * 100) if total else 0

    if blocked >= 3 or high_open >= 4:
        level = "HIGH"
    elif blocked >= 1 or high_open >= 2 or new_count > total * 0.4:
        level = "MEDIUM"
    else:
        level = "LOW"

    return level, blocked, high_open, new_count, done_count, pct_done


# ─────────────────────── Color Maps ───────────────────────

_STATUS_COLORS = {
    "New": "#94a3b8", "In Progress": "#3b82f6", "Blocked": "#ef4444",
    "Dev-Complete": "#8b5cf6", "Deployed-Staging": "#6366f1",
    "Deployed-Integration": "#4f46e5", "Closed": "#10b981",
    "Fixed": "#059669", "Rejected": "#f59e0b",
}
_PRI_COLORS = {
    "Highest": "#dc2626", "High": "#ef4444", "Medium": "#f59e0b",
    "Low": "#22c55e", "Lowest": "#94a3b8",
}
_STATUS_BADGE = {
    "New": ("background:#f1f5f9;color:#475569",),
    "In Progress": ("background:#dbeafe;color:#1d4ed8",),
    "Blocked": ("background:#fee2e2;color:#dc2626",),
    "Dev-Complete": ("background:#dbeafe;color:#1d4ed8",),
    "Deployed-Staging": ("background:#dcfce7;color:#15803d",),
    "Deployed-Integration": ("background:#dcfce7;color:#15803d",),
    "Closed": ("background:#dcfce7;color:#15803d",),
    "Fixed": ("background:#dcfce7;color:#15803d",),
    "Rejected": ("background:#fef3c7;color:#92400e",),
}


def _badge_style(status):
    s = _STATUS_BADGE.get(status, ("background:#f1f5f9;color:#475569",))
    return s[0]


def _pri_style(pri):
    if pri in ("Highest", "High"):
        return "color:#dc2626;font-weight:700"
    if pri == "Medium":
        return "color:#d97706;font-weight:600"
    return "color:#059669;font-weight:600"


# ─────────────────────── HTML Report Builder ───────────────────────

def _build_html_report(all_tickets):
    """Build a full HTML report matching the app Dashboard UI design:
    blue header, 6 KPI cards with colored top bars, risk banner,
    risk items table, 3 bar charts, and footer."""
    today = datetime.now().strftime("%d %b %Y")
    now_time = datetime.now().strftime("%I:%M %p")
    total = len(all_tickets)
    assignee_total = len(set(t["assignee_name"] for t in all_tickets))

    status_counts = _count_sorted(t["status"] for t in all_tickets)
    assignee_counts = _count_sorted(t["assignee_name"] for t in all_tickets)
    priority_counts = _count_sorted(t["priority"] for t in all_tickets)

    sprint_name = Config.CURRENT_SPRINT
    board_url = _jira_url(_base_jql() + " ORDER BY status ASC")
    blocked_url = _jira_url(_base_jql() + ' AND status = "Blocked" ORDER BY priority DESC')

    risk_level, blocked, high_open, new_count, done_count, pct_done = _risk_summary(all_tickets)
    risk_color = {"HIGH": "#dc2626", "MEDIUM": "#d97706", "LOW": "#059669"}[risk_level]
    risk_bg = {"HIGH": "#fee2e2", "MEDIUM": "#fef3c7", "LOW": "#dcfce7"}[risk_level]

    # ── KPI Cards (with colored top bar, matching dashboard) ──
    kpis = [
        (str(total), "TOTAL", "#1e293b", "#059669"),
        (str(done_count), "DONE", "#059669", "#059669"),
        (f"{pct_done}%", "COMPLETE", "#2563eb", "#2563eb"),
        (str(blocked), "BLOCKED", "#dc2626", "#dc2626"),
        (str(high_open), "HIGH PRI OPEN", "#ea580c", "#ea580c"),
        (risk_level, "SPRINT RISK", risk_color, risk_color),
    ]
    kpi_html = ""
    for val, label, color, top_color in kpis:
        kpi_html += f'''<td style="text-align:center;padding:16px 8px;background:#fff;border:1px solid #e2e8f0;border-radius:12px;border-top:3px solid {top_color}">
            <div style="font-size:28px;font-weight:800;color:{color};line-height:1">{val}</div>
            <div style="font-size:10px;text-transform:uppercase;letter-spacing:0.6px;color:#94a3b8;margin-top:6px;font-weight:700">{label}</div>
        </td>'''

    # ── Risk Items ──
    risk_items = []
    for t in all_tickets:
        if t["status"] == "Blocked":
            risk_items.append(("BLOCKED", t, "#dc2626", "#fee2e2"))
        elif t["priority"] in ("Highest", "High") and t["status"] not in _DONE_STATUSES and t["status"] != "Blocked":
            risk_items.append(("HIGH PRI", t, "#d97706", "#fef3c7"))
    risk_rows = ""
    for rtype, t, rc, rbg in risk_items:
        name = t["assignee_name"].split()[0] if t["assignee_name"] else "-"
        risk_rows += f'''<tr>
            <td style="padding:8px 12px;border-bottom:1px solid #f1f5f9"><span style="display:inline-block;padding:2px 8px;border-radius:4px;font-size:10px;font-weight:700;background:{rbg};color:{rc}">{rtype}</span></td>
            <td style="padding:8px 12px;border-bottom:1px solid #f1f5f9"><a href="{t['url']}" style="color:#1d4ed8;font-weight:600;text-decoration:none">{t['key']}</a></td>
            <td style="padding:8px 12px;border-bottom:1px solid #f1f5f9;color:#374151;font-size:12px">{t['summary'][:45]}</td>
            <td style="padding:8px 12px;border-bottom:1px solid #f1f5f9;font-size:12px;color:#64748b">{name}</td>
        </tr>'''

    # ── Bar Chart Builder ──
    def bar_chart(items, colors, label_field="value"):
        max_val = max((c for _, c in items), default=1)
        rows = ""
        for val, count in items:
            pct = round(count / max_val * 100)
            dpct = round(count / total * 100)
            color = colors.get(val, "#64748b")
            rows += f'''<div style="margin-bottom:10px">
                <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:3px">
                    <span style="font-weight:600;color:#374151"><a href="{_filter_url(label_field, val)}" style="color:#374151;text-decoration:none">{val}</a></span>
                    <span style="color:#94a3b8">{count} ({dpct}%)</span>
                </div>
                <div style="width:100%;background:#f1f5f9;border-radius:5px;height:10px">
                    <div style="width:{pct}%;background:{color};border-radius:5px;height:10px"></div>
                </div>
            </div>'''
        return rows

    status_bars = bar_chart(status_counts, _STATUS_COLORS, "status")
    priority_bars = bar_chart(priority_counts, _PRI_COLORS, "priority")
    assignee_bars = bar_chart(assignee_counts, {}, "assignee")

    blocked_keys = ", ".join(t["key"] for t in all_tickets if t["status"] == "Blocked")

    html = f'''<div style="max-width:960px;margin:0 auto;font-family:'Segoe UI',system-ui,sans-serif;background:#f8fafc">

    <!-- HEADER (blue, matching dashboard) -->
    <div style="background:linear-gradient(135deg,#1e3a8a,#3b82f6);padding:18px 24px;border-radius:14px 14px 0 0">
        <div style="font-size:18px;font-weight:700;color:#ffffff">HEMS Sprint Dashboard</div>
        <div style="font-size:12px;color:#93c5fd;margin-top:4px">{sprint_name} &nbsp;&bull;&nbsp; Ticket Status Report &nbsp;&bull;&nbsp; {today}, {now_time} IST</div>
    </div>

    <!-- KPIs -->
    <div style="padding:16px 24px">
        <table style="width:100%;border-spacing:8px;border-collapse:separate"><tr>{kpi_html}</tr></table>
    </div>

    <!-- RISK BANNER -->
    <div style="margin:0 24px 16px;padding:14px 18px;border-radius:12px;background:{risk_bg};border-left:4px solid {risk_color}">
        <div style="font-weight:700;font-size:13px;color:{risk_color}">&#9888; Sprint Risk: {risk_level}</div>
        <div style="font-size:11px;color:#64748b;margin-top:4px">{blocked} blocked{' (' + blocked_keys + ')' if blocked_keys else ''} &nbsp;|&nbsp; {high_open} high-priority open &nbsp;|&nbsp; {new_count} not started &nbsp;|&nbsp; {pct_done}% complete</div>
    </div>

    <!-- RISK TABLE -->
    {f"""<div style="margin:0 24px 16px;background:#fff;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden">
        <div style="padding:12px 16px;border-bottom:1px solid #f1f5f9;font-size:12px;font-weight:700;color:#1e293b;text-transform:uppercase;letter-spacing:0.4px">Sprint Risk Items</div>
        <table style="width:100%;border-collapse:collapse;font-size:13px">
            <thead><tr style="background:#f8fafc">
                <th style="padding:8px 12px;text-align:left;font-size:10px;font-weight:700;color:#64748b;text-transform:uppercase">Risk</th>
                <th style="padding:8px 12px;text-align:left;font-size:10px;font-weight:700;color:#64748b;text-transform:uppercase">Key</th>
                <th style="padding:8px 12px;text-align:left;font-size:10px;font-weight:700;color:#64748b;text-transform:uppercase">Summary</th>
                <th style="padding:8px 12px;text-align:left;font-size:10px;font-weight:700;color:#64748b;text-transform:uppercase">Owner</th>
            </tr></thead>
            <tbody>{risk_rows}</tbody>
        </table>
    </div>""" if risk_rows else ""}

    <!-- CHARTS ROW -->
    <div style="padding:0 24px 16px">
        <table style="width:100%;border-spacing:12px;border-collapse:separate"><tr>
            <td style="vertical-align:top;width:33%;background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:0">
                <div style="padding:12px 16px;border-bottom:1px solid #f1f5f9;font-size:12px;font-weight:700;color:#1e293b;text-transform:uppercase;letter-spacing:0.4px">Status Breakdown</div>
                <div style="padding:14px 16px">{status_bars}</div>
            </td>
            <td style="vertical-align:top;width:33%;background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:0">
                <div style="padding:12px 16px;border-bottom:1px solid #f1f5f9;font-size:12px;font-weight:700;color:#1e293b;text-transform:uppercase;letter-spacing:0.4px">Priority Breakdown</div>
                <div style="padding:14px 16px">{priority_bars}</div>
            </td>
            <td style="vertical-align:top;width:33%;background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:0">
                <div style="padding:12px 16px;border-bottom:1px solid #f1f5f9;font-size:12px;font-weight:700;color:#1e293b;text-transform:uppercase;letter-spacing:0.4px">Assignee Workload</div>
                <div style="padding:14px 16px">{assignee_bars}</div>
            </td>
        </tr></table>
    </div>

    <!-- FOOTER -->
    <div style="padding:12px 24px;text-align:center">
        <a href="{board_url}" style="display:inline-block;padding:10px 22px;border-radius:10px;background:#1e40af;color:#fff;font-size:13px;font-weight:700;text-decoration:none;margin-right:8px">Open Jira Board</a>
        <a href="{blocked_url}" style="display:inline-block;padding:10px 22px;border-radius:10px;background:#fff;color:#1e293b;font-size:13px;font-weight:700;text-decoration:none;border:1px solid #e2e8f0">View Blocked</a>
        <div style="margin-top:12px;font-size:11px;color:#94a3b8">Generated {now_time} IST &nbsp;|&nbsp; {total} issues &nbsp;|&nbsp; {assignee_total} assignees</div>
    </div>
</div>'''
    return html


def _upload_dashboard_image(img_bytes):
    """Upload dashboard image to freeimage.host. Returns public URL or None."""
    try:
        import base64 as _b64
        import certifi
        resp = requests.post(
            "https://freeimage.host/api/1/upload",
            data={
                "key": _FREEIMAGE_API_KEY,
                "action": "upload",
                "source": _b64.b64encode(img_bytes).decode(),
                "format": "json",
            },
            timeout=30,
            verify=certifi.where(),
        )
        if resp.status_code == 200:
            url = resp.json()["image"]["url"]
            print(f"[IMAGE] Uploaded dashboard: {url}")
            return url
    except Exception as e:
        print(f"[IMAGE] Upload failed: {e}")
    return None


def _build_teams_compact(all_tickets):
    """Build a compact HTML dashboard for Teams (< 28KB, table-only layout).
    Matches the app Dashboard UI: header, KPIs, risk banner, risk items,
    status/priority/assignee bar charts, and footer links."""
    today = datetime.now().strftime("%d %b %Y")
    now_time = datetime.now().strftime("%I:%M %p")
    total = len(all_tickets)
    assignee_total = len(set(t["assignee_name"] for t in all_tickets))

    status_counts = _count_sorted(t["status"] for t in all_tickets)
    priority_counts = _count_sorted(t["priority"] for t in all_tickets)
    assignee_counts = _count_sorted(t["assignee_name"] for t in all_tickets)

    sprint_name = Config.CURRENT_SPRINT
    board_url = _jira_url(_base_jql() + " ORDER BY status ASC")
    blocked_url = _jira_url(_base_jql() + ' AND status = "Blocked" ORDER BY priority DESC')

    risk_level, blocked_cnt, high_open, new_count, done_count, pct_done = _risk_summary(all_tickets)
    risk_color = {"HIGH": "#dc2626", "MEDIUM": "#d97706", "LOW": "#059669"}[risk_level]
    risk_bg = {"HIGH": "#fee2e2", "MEDIUM": "#fef3c7", "LOW": "#dcfce7"}[risk_level]

    # ── KPI cards ──
    kpis = [
        (str(total), "TOTAL", "#1e293b", "#059669"),
        (str(done_count), "DONE", "#059669", "#059669"),
        (f"{pct_done}%", "COMPLETE", "#2563eb", "#2563eb"),
        (str(blocked_cnt), "BLOCKED", "#dc2626", "#dc2626"),
        (str(high_open), "HIGH PRI OPEN", "#ea580c", "#ea580c"),
        (risk_level, "SPRINT RISK", risk_color, risk_color),
    ]
    kpi_cells = ""
    for val, label, color, top_c in kpis:
        kpi_cells += (
            f'<td style="text-align:center;padding:10px 4px;background:#fff;'
            f'border:1px solid #e2e8f0;border-top:3px solid {top_c}">'
            f'<span style="font-size:22px;font-weight:bold;color:{color}">{val}</span><br>'
            f'<span style="font-size:9px;color:#94a3b8">{label}</span></td>'
        )

    # ── Risk items (blocked + high-pri open) ──
    risk_items = []
    for t in all_tickets:
        if t["status"] == "Blocked":
            risk_items.append(("BLOCKED", t, "#dc2626", "#fee2e2"))
        elif t["priority"] in ("Highest", "High") and t["status"] not in _DONE_STATUSES:
            risk_items.append(("HIGH PRI", t, "#d97706", "#fef3c7"))
    risk_rows = ""
    for rtype, t, rc, rbg in risk_items:
        name = (t["assignee_name"] or "-").split()[0]
        risk_rows += (
            f'<tr><td style="padding:4px 8px;border-bottom:1px solid #f1f5f9">'
            f'<span style="padding:1px 6px;font-size:10px;font-weight:bold;background:{rbg};color:{rc}">{rtype}</span></td>'
            f'<td style="padding:4px 8px;border-bottom:1px solid #f1f5f9">'
            f'<a href="{t["url"]}" style="color:#1d4ed8;font-weight:bold;text-decoration:none;font-size:11px">{t["key"]}</a></td>'
            f'<td style="padding:4px 8px;border-bottom:1px solid #f1f5f9;font-size:11px;color:#374151">{t["summary"][:40]}</td>'
            f'<td style="padding:4px 8px;border-bottom:1px solid #f1f5f9;font-size:11px;color:#64748b">{name}</td></tr>'
        )
    risk_table_html = ""
    if risk_rows:
        risk_table_html = (
            f'<tr><td style="padding:4px 16px;background:#f8fafc">'
            f'<table style="width:100%;border-collapse:collapse;background:#fff;border:1px solid #e2e8f0">'
            f'<tr><td colspan="4" style="padding:8px 10px;border-bottom:1px solid #f1f5f9;font-size:11px;font-weight:bold;color:#1e293b">SPRINT RISK ITEMS</td></tr>'
            f'<tr style="background:#f8fafc">'
            f'<th style="padding:4px 8px;text-align:left;font-size:10px;color:#64748b">Risk</th>'
            f'<th style="padding:4px 8px;text-align:left;font-size:10px;color:#64748b">Key</th>'
            f'<th style="padding:4px 8px;text-align:left;font-size:10px;color:#64748b">Summary</th>'
            f'<th style="padding:4px 8px;text-align:left;font-size:10px;color:#64748b">Owner</th></tr>'
            f'{risk_rows}</table></td></tr>'
        )

    # ── Bar chart builder (nested table, Teams-safe) ──
    def bars(items, colors):
        rows = ""
        mx = max((c for _, c in items), default=1)
        for v, c in items:
            p = max(round(c / mx * 100), 2)
            dp = round(c / total * 100)
            cl = colors.get(v, "#64748b")
            rows += (
                f'<tr><td style="padding:3px 0;font-size:11px;color:#374151;white-space:nowrap">{v}</td>'
                f'<td style="padding:3px 6px;width:99%">'
                f'<table style="width:100%;border-collapse:collapse"><tr>'
                f'<td style="width:{p}%;background:{cl};height:8px;font-size:1px">&nbsp;</td>'
                f'<td style="background:#f1f5f9;height:8px;font-size:1px">&nbsp;</td>'
                f'</tr></table></td>'
                f'<td style="padding:3px 0;font-size:11px;color:#94a3b8;white-space:nowrap;text-align:right">{c} ({dp}%)</td></tr>'
            )
        return f'<table style="width:100%;border-collapse:collapse">{rows}</table>'

    status_bars = bars(status_counts, _STATUS_COLORS)
    priority_bars = bars(priority_counts, _PRI_COLORS)
    assignee_bars = bars(assignee_counts, {})

    blocked_keys = ", ".join(t["key"] for t in all_tickets if t["status"] == "Blocked")

    def chart_cell(title, content):
        return (
            f'<td style="vertical-align:top;width:33%;background:#fff;border:1px solid #e2e8f0;padding:0">'
            f'<table style="width:100%;border-collapse:collapse">'
            f'<tr><td style="padding:8px 10px;border-bottom:1px solid #f1f5f9;font-size:11px;font-weight:bold;color:#1e293b">{title}</td></tr>'
            f'<tr><td style="padding:8px 10px">{content}</td></tr></table></td>'
        )

    html = f'''<table style="width:100%;max-width:900px;border-collapse:collapse;font-family:Segoe UI,Arial,sans-serif">
<tr><td style="background:#2554a7;padding:14px 20px">
<span style="font-size:18px;font-weight:bold;color:#ffffff">HEMS Sprint Dashboard</span><br>
<span style="font-size:11px;color:#a3c4fd">{sprint_name} &#8226; Ticket Status Report &#8226; {today}, {now_time} IST</span>
</td></tr>
<tr><td style="padding:12px 16px;background:#f8fafc">
<table style="width:100%;border-collapse:separate;border-spacing:6px"><tr>{kpi_cells}</tr></table>
</td></tr>
<tr><td style="padding:4px 16px;background:#f8fafc">
<table style="width:100%;border-collapse:collapse"><tr>
<td style="padding:10px 14px;background:{risk_bg};border-left:4px solid {risk_color}">
<span style="font-weight:bold;font-size:13px;color:{risk_color}">&#9888; Sprint Risk: {risk_level}</span><br>
<span style="font-size:11px;color:#64748b">{blocked_cnt} blocked{' (' + blocked_keys + ')' if blocked_keys else ''} | {high_open} high-priority open | {new_count} not started | {pct_done}% complete</span>
</td></tr></table>
</td></tr>
{risk_table_html}
<tr><td style="padding:12px 16px;background:#f8fafc">
<table style="width:100%;border-collapse:separate;border-spacing:6px"><tr>
{chart_cell("STATUS BREAKDOWN", status_bars)}
{chart_cell("PRIORITY BREAKDOWN", priority_bars)}
{chart_cell("ASSIGNEE WORKLOAD", assignee_bars)}
</tr></table>
</td></tr>
<tr><td style="padding:12px 16px;text-align:center;background:#f8fafc">
<a href="{board_url}" style="color:#1d4ed8;font-weight:bold;font-size:12px">Open Jira Board</a> &nbsp;&nbsp;|&nbsp;&nbsp;
<a href="{blocked_url}" style="color:#dc2626;font-weight:bold;font-size:12px">View Blocked</a>
<br><span style="font-size:10px;color:#94a3b8">Generated {today}, {now_time} IST | {total} issues | {assignee_total} assignees</span>
</td></tr></table>'''
    return html


def _adaptive_risk_items(all_tickets):
    """Build Adaptive Card elements for risk items (blocked + high-priority open)."""
    items = []
    for t in all_tickets:
        rtype = None
        if t["status"] == "Blocked":
            rtype = "🔴 BLOCKED"
        elif t["priority"] in ("Highest", "High") and t["status"] not in _DONE_STATUSES and t["status"] != "Blocked":
            rtype = "🟠 HIGH PRI"
        if rtype:
            name = (t["assignee_name"] or "Unassigned").split()[0]
            items.append({
                "type": "TextBlock",
                "text": f"{rtype} — [{t['key']}]({t['url']}) {t['summary'][:50]} ({t['priority']}, {name})",
                "wrap": True,
                "size": "Small",
            })
    if not items:
        items.append({"type": "TextBlock", "text": "No risk items", "size": "Small", "color": "Good"})
    return items


def _adaptive_table(label, field, all_tickets):
    """Build an Adaptive Card FactSet for a breakdown table."""
    total = len(all_tickets)
    counts = _count_sorted(t[field] for t in all_tickets)
    facts = []
    for value, count in counts:
        pct = round(count / total * 100)
        # Map field name to Jira filter field
        filter_field = field
        if field == "assignee_name":
            filter_field = "assignee"
        url = _filter_url(filter_field, value)
        facts.append({"title": f"[{value}]({url})", "value": f"**{count}** ({pct}%)"})
    return [{"type": "FactSet", "facts": facts}]


def _build_summary_card(all_tickets, sprint_name=None):
    """Build a Teams message with dashboard image + clickable markdown tables."""
    sprint_name = sprint_name or Config.CURRENT_SPRINT
    from dashboard_image import generate_dashboard_image
    img_bytes, _ = generate_dashboard_image(all_tickets, sprint_name=sprint_name)
    print(f"[DASHBOARD] Image generated: {len(img_bytes)} bytes")

    dashboard_url = _upload_dashboard_image(img_bytes)
    if not dashboard_url:
        raise Exception("Dashboard image upload failed")

    today = datetime.now().strftime("%d %b %Y")
    now_time = datetime.now().strftime("%I:%M %p")
    total = len(all_tickets)
    assignee_total = len(set(t["assignee_name"] for t in all_tickets))
    board_url = _jira_url(_base_jql(sprint_name) + " ORDER BY status ASC")
    blocked_url = _jira_url(_base_jql(sprint_name) + ' AND status = "Blocked" ORDER BY priority DESC')

    print(f"[TEAMS] Using dashboard image: {dashboard_url}")

    # ── Build compact markdown tables ──
    def _md_tbl(headers, rows):
        lines = ["| " + " | ".join(headers) + " |"]
        lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
        for row in rows:
            lines.append("| " + " | ".join(str(c) for c in row) + " |")
        return "\n".join(lines)

    # Filtered tickets (exclude Closed/Verified — used everywhere except Status table)
    active = [t for t in all_tickets if t["status"] not in _HIDE_STATUSES]
    active_total = len(active)

    # Risk Items (filtered)
    risk_rows = []
    for t in active:
        rtype = None
        if t["status"] == "Blocked":
            rtype = "**BLOCKED**"
        elif t["priority"] in ("Highest", "High") and t["status"] not in _DONE_STATUSES and t["status"] != "Blocked":
            rtype = "**HIGH PRI**"
        if rtype:
            name = (t["assignee_name"] or "Unassigned").split()[0]
            risk_rows.append([rtype, f"[{t['key']}]({t['url']})", t["summary"][:45], t["priority"], name])
    risk_md = _md_tbl(["Risk", "Key", "Summary", "Priority", "Owner"], risk_rows) if risk_rows else "No risk items"

    # Status (ALL tickets including Closed/Verified)
    status_counts = _count_sorted(t["status"] for t in all_tickets)
    status_md = _md_tbl(["Status", "Count", "%"],
        [[f"[{s}]({_filter_url('status', s, sprint_name)})", str(c), f"{round(c/total*100)}%"] for s, c in status_counts])

    # Priority (filtered)
    pri_counts = _count_sorted(t["priority"] for t in active)
    pri_md = _md_tbl(["Priority", "Count", "%"],
        [[f"[{p}]({_filter_url('priority', p, sprint_name)})", str(c), f"{round(c/active_total*100)}%"] for p, c in pri_counts])

    # Assignee (filtered)
    asgn_counts = _count_sorted(t["assignee_name"] for t in active)
    asgn_md = _md_tbl(["Assignee", "Count", "%"],
        [[f"[{a}]({_filter_url('assignee', a, sprint_name)})", str(c), f"{round(c/active_total*100)}%"] for a, c in asgn_counts])

    # Message 1: Plain HTML image (renders as native Teams image — clickable)
    image_card = {
        "type": "message",
        "text": (
            f'<b>HEMS Sprint Dashboard</b> — {sprint_name}<br>'
            f'<img src="{dashboard_url}" alt="Dashboard" width="900"><br>'
            f'<i style="font-size:small;color:gray">Generated {now_time} IST | {total} issues | {assignee_total} assignees</i>'
        ),
    }

    # Card 2: Tables + actions
    tables_card = {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "contentUrl": None,
            "content": {
                "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                "type": "AdaptiveCard", "version": "1.4",
                "msteams": {"width": "Full"},
                "body": [
                    {"type": "TextBlock", "text": "**Sprint Risk Items**", "size": "Medium", "weight": "Bolder", "wrap": True},
                    {"type": "TextBlock", "text": risk_md, "wrap": True, "size": "Small"},
                    {"type": "TextBlock", "text": "**Status Details**", "size": "Medium", "weight": "Bolder", "separator": True, "spacing": "Medium", "wrap": True},
                    {"type": "TextBlock", "text": status_md, "wrap": True, "size": "Small"},
                    {"type": "TextBlock", "text": "**Priority Details**", "size": "Medium", "weight": "Bolder", "separator": True, "spacing": "Medium", "wrap": True},
                    {"type": "TextBlock", "text": pri_md, "wrap": True, "size": "Small"},
                    {"type": "TextBlock", "text": "**Assignee Details**", "size": "Medium", "weight": "Bolder", "separator": True, "spacing": "Medium", "wrap": True},
                    {"type": "TextBlock", "text": asgn_md, "wrap": True, "size": "Small"},
                ],
                "actions": [
                    {"type": "Action.OpenUrl", "title": "Open Jira Board", "url": board_url},
                    {"type": "Action.OpenUrl", "title": "View Blocked", "url": blocked_url},
                ],
            },
        }],
    }

    # Combined single card for group chat (image + tables in one Adaptive Card)
    combined_card = {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "contentUrl": None,
            "content": {
                "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                "type": "AdaptiveCard", "version": "1.4",
                "msteams": {"width": "Full"},
                "body": [
                    {"type": "TextBlock", "text": f"**HEMS Sprint Dashboard** — {sprint_name}", "size": "Medium", "weight": "Bolder", "wrap": True},
                    {"type": "Image", "url": dashboard_url, "size": "Stretch"},
                    {"type": "TextBlock", "text": "**Sprint Risk Items**", "size": "Medium", "weight": "Bolder", "separator": True, "spacing": "Medium", "wrap": True},
                    {"type": "TextBlock", "text": risk_md, "wrap": True, "size": "Small"},
                    {"type": "TextBlock", "text": "**Status Details**", "size": "Medium", "weight": "Bolder", "separator": True, "spacing": "Medium", "wrap": True},
                    {"type": "TextBlock", "text": status_md, "wrap": True, "size": "Small"},
                    {"type": "TextBlock", "text": "**Priority Details**", "size": "Medium", "weight": "Bolder", "separator": True, "spacing": "Medium", "wrap": True},
                    {"type": "TextBlock", "text": pri_md, "wrap": True, "size": "Small"},
                    {"type": "TextBlock", "text": "**Assignee Details**", "size": "Medium", "weight": "Bolder", "separator": True, "spacing": "Medium", "wrap": True},
                    {"type": "TextBlock", "text": asgn_md, "wrap": True, "size": "Small"},
                    {"type": "TextBlock", "text": f"Generated {now_time} IST | {total} issues | {assignee_total} assignees", "wrap": True, "size": "Small", "isSubtle": True, "horizontalAlignment": "Center", "separator": True},
                ],
                "actions": [
                    {"type": "Action.OpenUrl", "title": "Open Jira Board", "url": board_url},
                    {"type": "Action.OpenUrl", "title": "View Blocked", "url": blocked_url},
                ],
            },
        }],
    }

    return image_card, combined_card, tables_card


# ─────────────────────── HTML Preview ───────────────────────

def build_email_html(assignee_name, tickets, all_tickets=None):
    return _build_html_report(tickets)


# ─────────────────────── Delivery Functions ───────────────────────

def get_auth_status():
    configured = Config.is_teams_configured()
    return {
        "authenticated": configured,
        "account": "Teams Channel" if configured else None,
        "method": "Microsoft Teams",
    }


def send_email(to_email, subject, html_body):
    return {"success": False, "to": to_email, "error": "Use Teams webhook instead"}


def send_to_teams(assignee_name, tickets):
    webhook_url = Config.TEAMS_WEBHOOK_URL
    if not webhook_url:
        return {"success": False, "assignee": assignee_name, "error": "TEAMS_WEBHOOK_URL not set"}
    try:
        image_card, _, tables_card = _build_summary_card(tickets)
        # Post image card first (plain HTML for channel)
        resp = requests.post(webhook_url, json=image_card, timeout=30)
        if resp.status_code not in (200, 202):
            raise Exception(f"Image card HTTP {resp.status_code}: {resp.text[:200]}")
        # Post tables card
        resp2 = requests.post(webhook_url, json=tables_card, timeout=30)
        if resp2.status_code not in (200, 202):
            raise Exception(f"Tables card HTTP {resp2.status_code}: {resp2.text[:200]}")
        print(f"[TEAMS] Posted digest: image + tables ({len(tickets)} tickets)")
        return {"success": True, "assignee": assignee_name, "ticket_count": len(tickets), "via": "Teams Webhook"}
    except Exception as e:
        traceback.print_exc()
        return {"success": False, "assignee": assignee_name, "error": str(e)}


def _post_digest_to_webhook(webhook_url, image_card, tables_card, label="Channel"):
    """Post image + tables cards to a single webhook URL."""
    import time
    resp = requests.post(webhook_url, json=image_card, timeout=30)
    print(f"[TEAMS][{label}] Image card: HTTP {resp.status_code}, body: {resp.text[:200]}")
    if resp.status_code not in (200, 202):
        raise Exception(f"{label} image card HTTP {resp.status_code}: {resp.text[:300]}")
    time.sleep(1)
    resp2 = requests.post(webhook_url, json=tables_card, timeout=30)
    print(f"[TEAMS][{label}] Tables card: HTTP {resp2.status_code}, body: {resp2.text[:200]}")
    if resp2.status_code not in (200, 202):
        raise Exception(f"{label} tables card HTTP {resp2.status_code}: {resp2.text[:300]}")


def _build_group_chat_payload(combined_card):
    """Build the payload for Power Automate group chat posting.
    Sends the full attachments-wrapped format so the flow can extract
    the card via triggerBody()?['attachments']?[0]?['content']."""
    return combined_card


def send_test_minimal_to_group_chat():
    """Send a minimal Adaptive Card to group chat to test the flow.
    Tries multiple payload formats to find which one the Teams Workflow accepts."""
    group_chat_url = Config.TEAMS_GROUP_CHAT_URL
    if not group_chat_url:
        return {"success": False, "error": "TEAMS_GROUP_CHAT_URL not set in .env"}

    import json as _json

    # Format 1: Teams Workflow format — attachments without contentUrl
    format1 = {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "content": {
                "type": "AdaptiveCard",
                "body": [
                    {"type": "TextBlock", "text": "HEMS Sprint Digest Test (Format 1)", "weight": "Bolder"},
                    {"type": "TextBlock", "text": "If you see this, Format 1 works!", "wrap": True}
                ],
                "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                "version": "1.4"
            }
        }]
    }

    # Format 2: Stringified card content
    card_content = {
        "type": "AdaptiveCard",
        "body": [
            {"type": "TextBlock", "text": "HEMS Sprint Digest Test (Format 2)", "weight": "Bolder"},
            {"type": "TextBlock", "text": "If you see this, Format 2 works!", "wrap": True}
        ],
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "version": "1.4"
    }
    format2 = {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "content": _json.dumps(card_content)
        }]
    }

    # Format 3: Raw card only (no wrapper)
    format3 = card_content

    results = []
    for i, (label, payload) in enumerate([(  "attachments-object", format1), ("attachments-string", format2), ("raw-card", format3)], 1):
        try:
            print(f"[TEAMS][GroupChat] Testing Format {i} ({label}): {_json.dumps(payload)[:200]}")
            resp = requests.post(group_chat_url, json=payload, timeout=30,
                                 headers={"Content-Type": "application/json"})
            print(f"[TEAMS][GroupChat] Format {i}: HTTP {resp.status_code}, body: {resp.text[:200]}")
            results.append({"format": label, "status": resp.status_code, "accepted": resp.status_code in (200, 202)})
            import time; time.sleep(2)
        except Exception as e:
            results.append({"format": label, "error": str(e)})

    return {"success": True, "target": "GroupChat", "test": "multi-format", "results": results}


def send_to_group_chat(tickets, sprint_name=None):
    """Send digest to all configured group chats (same 2-message format as channel)."""
    gc_urls = Config.get_group_chat_urls()
    if not gc_urls:
        return {"success": False, "error": "No group chat URLs configured. Set TEAMS_GROUP_CHAT_URL or TEAMS_GROUP_CHAT_URLS in .env"}
    try:
        image_card, _, tables_card = _build_summary_card(tickets, sprint_name=sprint_name)
        import json as _json
        card_size = len(_json.dumps(image_card)) + len(_json.dumps(tables_card))
        gc_results = []
        for idx, url in enumerate(gc_urls, 1):
            print(f"[TEAMS][GroupChat-{idx}] Posting digest ({card_size} bytes)")
            try:
                _post_digest_to_webhook(url, image_card, tables_card, f"GroupChat-{idx}")
                gc_results.append({"chat": idx, "accepted": True})
            except Exception as gc_err:
                print(f"[TEAMS][GroupChat-{idx}] FAILED: {gc_err}")
                gc_results.append({"chat": idx, "accepted": False, "error": str(gc_err)})
            if idx < len(gc_urls):
                import time; time.sleep(2)
        print(f"[TEAMS][GroupChat] Sent to {len(gc_urls)} group chat(s)")
        return {"success": True, "target": "GroupChat", "ticket_count": len(tickets), "payload_size": card_size, "chats": gc_results}
    except Exception as e:
        traceback.print_exc()
        return {"success": False, "error": str(e)}


def send_digest_to_all(grouped_tickets, sprint_name=None):
    all_tickets = []
    for data in grouped_tickets.values():
        all_tickets.extend(data["tickets"])

    if not all_tickets:
        return [{"success": False, "assignee": "ALL", "error": "No tickets found"}]

    webhook_url = Config.TEAMS_WEBHOOK_URL
    gc_urls = Config.get_group_chat_urls()
    if not webhook_url and not gc_urls:
        return [{"success": False, "assignee": "ALL", "error": "No Teams webhook URLs configured. Set TEAMS_WEBHOOK_URL (channel) and/or TEAMS_GROUP_CHAT_URL / TEAMS_GROUP_CHAT_URLS in .env"}]

    try:
        image_card, combined_card, tables_card = _build_summary_card(all_tickets, sprint_name=sprint_name)
        import json as _json
        img_size = len(_json.dumps(image_card))
        tbl_size = len(_json.dumps(tables_card))
        cmb_size = len(_json.dumps(combined_card))
        print(f"[TEAMS] Image card: {img_size} bytes, Tables card: {tbl_size} bytes, Combined card: {cmb_size} bytes")
        print(f"[TEAMS] Targets: channel={'YES' if webhook_url else 'NO'}, group_chats={len(gc_urls)}")

        results = []

        # Post to channel (plain HTML image — clickable)
        if webhook_url:
            _post_digest_to_webhook(webhook_url, image_card, tables_card, "Channel")
            results.append({"target": "Channel", "success": True})

        # Post to all configured group chats (same 2-message format as channel)
        if gc_urls:
            for idx, url in enumerate(gc_urls, 1):
                try:
                    _post_digest_to_webhook(url, image_card, tables_card, f"GroupChat-{idx}")
                    results.append({"target": f"GroupChat-{idx}", "success": True})
                except Exception as gc_err:
                    print(f"[TEAMS][GroupChat-{idx}] FAILED: {gc_err}")
                    results.append({"target": f"GroupChat-{idx}", "success": False, "error": str(gc_err)})
                if idx < len(gc_urls):
                    import time; time.sleep(2)
        else:
            print(f"[TEAMS] Skipping group chat — no group chat URLs configured")

        targets = " + ".join(r["target"] for r in results if r.get("success"))
        print(f"[TEAMS] Posted to {targets} ({len(all_tickets)} tickets, {len(grouped_tickets)} assignees)")
        return [{
            "success": True,
            "assignee": "ALL",
            "ticket_count": len(all_tickets),
            "assignee_count": len(grouped_tickets),
            "via": f"Teams Webhook ({targets})",
            "payload_size": img_size + tbl_size,
            "group_chats_configured": len(gc_urls),
        }]
    except Exception as e:
        traceback.print_exc()
        print(f"[TEAMS] Failed: {e}")
        return [{"success": False, "assignee": "ALL", "error": str(e)}]
