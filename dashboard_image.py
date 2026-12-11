"""
Dashboard image generator — produces a PNG matching the app Dashboard UI:
blue header, 6 KPI cards, risk banner, 3 horizontal bar-chart panels
(Status Breakdown, Priority Breakdown, Assignee Workload), and a footer.
"""
import io
import os
import base64
from datetime import datetime
from collections import Counter

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.gridspec import GridSpec

plt.rcParams["font.family"] = "Arial"
plt.rcParams["font.sans-serif"] = ["Arial", "Helvetica", "DejaVu Sans"]

# ── Colors (matching app Dashboard) ──
_BG = "#f8fafc"
_WHITE = "#ffffff"
_TITLE = "#1e293b"
_SUBTITLE = "#000000"
_BORDER = "#e2e8f0"
_HEADER_BG = "#2554a7"

_STATUS_COLORS = {
    "New": "#94a3b8", "In Progress": "#3b82f6", "Blocked": "#ef4444",
    "Done": "#10b981", "Closed": "#10b981", "Fixed": "#059669",
    "Dev-Complete": "#8b5cf6", "Deployed-Staging": "#6366f1",
    "Deployed-Integration": "#4f46e5", "Verified-Staging": "#22c55e",
    "Verified-Integration": "#10b981", "Rejected": "#f59e0b",
}
_PRI_COLORS = {
    "Highest": "#dc2626", "High": "#ef4444",
    "Medium": "#f59e0b", "Low": "#22c55e", "Lowest": "#94a3b8",
}

_DONE_STATUSES = {"Closed", "Fixed", "Done", "Deployed-Staging", "Deployed-Integration",
                  "Verified", "Verified-Staging", "Verified-Integration"}
_HIDE_STATUSES = {"Closed", "Verified", "Verified-Staging", "Verified-Integration"}


def _draw_rounded_rect(ax, x, y, w, h, fc, ec=None, lw=0.6, radius=0.01):
    """Draw a rounded rectangle patch."""
    r = mpatches.FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad={radius}",
                                 facecolor=fc, edgecolor=ec or fc, linewidth=lw)
    ax.add_patch(r)
    return r


_ASSIGNEE_BAR_COLOR = "#9ca3af"


def _draw_bar_rows(ax, items, colors, total, y_start, row_h, use_indicators=False):
    """Draw bar chart rows matching the app Dashboard: label+count on top, bar below."""
    mx = max((c for _, c in items), default=1)
    bar_x = 0.04
    bar_w = 0.90

    for idx, (label, count) in enumerate(items):
        y_top = y_start - idx * row_h
        pct = round(count / total * 100) if total else 0
        fill_ratio = count / mx if mx else 0

        if use_indicators:
            color = _ASSIGNEE_BAR_COLOR
        else:
            color = colors.get(label, "#64748b")

        # Label (left) + Count (right) on top line
        ax.text(bar_x, y_top, label, fontsize=7, color="#000000", va="bottom",
                fontweight="bold", fontfamily="Arial")
        ax.text(bar_x + bar_w, y_top, f"{count} ({pct}%)", fontsize=7, color="#000000",
                va="bottom", ha="right", fontweight="bold", fontfamily="Arial")

        # Bar below the text (tight gap)
        bar_y = y_top - row_h * 0.42
        bar_h = row_h * 0.18
        # Bar background
        _draw_rounded_rect(ax, bar_x, bar_y, bar_w, bar_h, "#f1f5f9", ec="#f1f5f9", radius=0.003)
        # Bar fill
        fill_w = max(bar_w * fill_ratio, 0.006)
        _draw_rounded_rect(ax, bar_x, bar_y, fill_w, bar_h, color, ec=color, radius=0.003)


def generate_dashboard_image(all_tickets, sprint_name=None):
    """Generate a dashboard PNG matching the app Dashboard UI."""
    if not sprint_name:
        from config import Config
        sprint_name = Config.CURRENT_SPRINT
    # Filtered tickets exclude Closed/Verified (used everywhere except Status Breakdown)
    active_tickets = [t for t in all_tickets if t["status"] not in _HIDE_STATUSES]
    total = len(active_tickets)
    now_str = datetime.now().strftime("%d %b %Y, %I:%M %p IST")
    assignee_total = len(set(t["assignee_name"] for t in active_tickets))

    # ── KPI calculations (from filtered tickets) ──
    done_count = sum(1 for t in active_tickets if t["status"] in _DONE_STATUSES)
    blocked_count = sum(1 for t in active_tickets if t["status"] == "Blocked")
    new_count = sum(1 for t in active_tickets if t["status"] == "New")
    high_pri = sum(1 for t in active_tickets if t["priority"] in ("Highest", "High") and t["status"] not in _DONE_STATUSES)
    pct_done = round(done_count / total * 100) if total else 0

    if blocked_count >= 3 or high_pri >= 4:
        risk_level = "HIGH"
    elif blocked_count >= 1 or high_pri >= 2 or new_count > total * 0.4:
        risk_level = "MEDIUM"
    else:
        risk_level = "LOW"

    risk_color = {"HIGH": "#dc2626", "MEDIUM": "#d97706", "LOW": "#059669"}[risk_level]
    risk_bg = {"HIGH": "#fee2e2", "MEDIUM": "#fef3c7", "LOW": "#dcfce7"}[risk_level]

    # ── Counts ──
    # Status Breakdown uses ALL tickets (including Closed/Verified)
    status_counts = sorted(Counter(t["status"] for t in all_tickets).items(), key=lambda x: -x[1])
    # Priority and Assignee use filtered tickets
    priority_counts = sorted(Counter(t["priority"] for t in active_tickets).items(), key=lambda x: -x[1])
    assignee_counts = sorted(
        Counter(t["assignee_name"] or "Unassigned" for t in active_tickets).items(),
        key=lambda x: -x[1],
    )
    blocked_keys = ", ".join(t["key"] for t in active_tickets if t["status"] == "Blocked")

    # ── Figure layout ──
    n_status = len(status_counts)
    n_pri = len(priority_counts)
    n_asgn = len(assignee_counts)
    chart_rows = max(n_status, n_pri, n_asgn, 4)

    # Sections: header, KPIs, risk banner, bar charts, footer
    h_hdr, h_kpi, h_risk_banner, h_ft = 0.8, 1.0, 0.6, 0.4
    h_charts = 8.0 - h_hdr - h_kpi - h_risk_banner - h_ft - 0.5

    fig = plt.figure(figsize=(12.8, 8.0), facecolor=_BG, dpi=150)
    gs = GridSpec(5, 1, figure=fig,
                  height_ratios=[h_hdr, h_kpi, h_risk_banner, h_charts, h_ft],
                  hspace=0.03, left=0.03, right=0.97, top=0.98, bottom=0.01)

    # ═══════════════ HEADER ═══════════════
    ax_hdr = fig.add_subplot(gs[0])
    ax_hdr.set_xlim(0, 1); ax_hdr.set_ylim(0, 1); ax_hdr.axis("off")
    _draw_rounded_rect(ax_hdr, 0, 0, 1, 1, _HEADER_BG, radius=0.015)
    ax_hdr.text(0.03, 0.62, "HEMS Sprint Dashboard", fontsize=16, fontweight="bold",
                color="#ffffff", va="center", fontfamily="Arial")
    ax_hdr.text(0.03, 0.28, f"{sprint_name}  \u2022  Ticket Status Report  \u2022  {now_str}",
                fontsize=8, color="#93c5fd", va="center", fontfamily="Arial")

    # ═══════════════ KPI CARDS ═══════════════
    ax_kpi = fig.add_subplot(gs[1])
    ax_kpi.set_xlim(0, 1); ax_kpi.set_ylim(0, 1); ax_kpi.axis("off")

    kpis = [
        (str(total), "TOTAL", _TITLE, "#059669"),
        (str(done_count), "DONE", "#059669", "#059669"),
        (f"{pct_done}%", "COMPLETE", "#2563eb", "#2563eb"),
        (str(blocked_count), "BLOCKED", "#dc2626", "#dc2626"),
        (str(high_pri), "HIGH PRI OPEN", "#ea580c", "#ea580c"),
        (risk_level, "SPRINT RISK", risk_color, risk_color),
    ]
    n_kpi = len(kpis)
    kpi_w = 0.145
    kpi_gap = (1.0 - n_kpi * kpi_w) / (n_kpi + 1)
    for i, (val, label, color, top_color) in enumerate(kpis):
        x = kpi_gap + i * (kpi_w + kpi_gap)
        _draw_rounded_rect(ax_kpi, x, 0.05, kpi_w, 0.9, _WHITE, ec=_BORDER, radius=0.012)
        _draw_rounded_rect(ax_kpi, x, 0.90, kpi_w, 0.05, top_color, radius=0.005)
        ax_kpi.text(x + kpi_w / 2, 0.58, val, fontsize=20, fontweight="bold",
                    color=color, ha="center", va="center", fontfamily="Arial")
        ax_kpi.text(x + kpi_w / 2, 0.22, label, fontsize=6.5, color="#000000",
                    ha="center", va="center", fontfamily="Arial", fontweight="bold")

    # ═══════════════ RISK BANNER ═══════════════
    ax_risk = fig.add_subplot(gs[2])
    ax_risk.set_xlim(0, 1); ax_risk.set_ylim(0, 1); ax_risk.axis("off")
    _draw_rounded_rect(ax_risk, 0.03, 0.1, 0.94, 0.8, risk_bg, ec=risk_bg, radius=0.012)
    _draw_rounded_rect(ax_risk, 0.03, 0.1, 0.008, 0.8, risk_color, ec=risk_color, radius=0.002)
    ax_risk.text(0.06, 0.65, f"\u26A0  Sprint Risk: {risk_level}", fontsize=11, fontweight="bold",
                 color=risk_color, va="center", fontfamily="Arial")
    detail = f"{blocked_count} blocked"
    if blocked_keys:
        detail += f" ({blocked_keys})"
    detail += f"  |  {high_pri} high-priority open  |  {new_count} not started  |  {pct_done}% complete"
    ax_risk.text(0.06, 0.30, detail, fontsize=7.5, color="#000000",
                 va="center", fontfamily="Arial")

    # ═══════════════ 3 BAR CHART PANELS ═══════════════
    gs_charts = gs[3].subgridspec(1, 3, wspace=0.05)

    ax_st = fig.add_subplot(gs_charts[0, 0])
    ax_st.set_xlim(0, 1); ax_st.set_ylim(0, 1); ax_st.axis("off")
    _draw_rounded_rect(ax_st, 0, 0, 1, 1, _WHITE, ec=_BORDER, radius=0.015)
    ax_st.text(0.04, 0.95, "STATUS BREAKDOWN", fontsize=8, fontweight="bold",
               color=_TITLE, va="top", fontfamily="Arial")
    ax_st.plot([0.03, 0.97], [0.90, 0.90], color="#f1f5f9", linewidth=0.8)
    row_h = min(0.065, 0.82 / max(n_status, 1))
    _draw_bar_rows(ax_st, status_counts, _STATUS_COLORS, len(all_tickets), 0.86, row_h)

    ax_pr = fig.add_subplot(gs_charts[0, 1])
    ax_pr.set_xlim(0, 1); ax_pr.set_ylim(0, 1); ax_pr.axis("off")
    _draw_rounded_rect(ax_pr, 0, 0, 1, 1, _WHITE, ec=_BORDER, radius=0.015)
    ax_pr.text(0.04, 0.95, "PRIORITY BREAKDOWN", fontsize=8, fontweight="bold",
               color=_TITLE, va="top", fontfamily="Arial")
    ax_pr.plot([0.03, 0.97], [0.90, 0.90], color="#f1f5f9", linewidth=0.8)
    row_h_p = min(0.065, 0.82 / max(n_pri, 1))
    _draw_bar_rows(ax_pr, priority_counts, _PRI_COLORS, total, 0.86, row_h_p)

    ax_as = fig.add_subplot(gs_charts[0, 2])
    ax_as.set_xlim(0, 1); ax_as.set_ylim(0, 1); ax_as.axis("off")
    _draw_rounded_rect(ax_as, 0, 0, 1, 1, _WHITE, ec=_BORDER, radius=0.015)
    ax_as.text(0.04, 0.95, "ASSIGNEE WORKLOAD", fontsize=8, fontweight="bold",
               color=_TITLE, va="top", fontfamily="Arial")
    ax_as.plot([0.03, 0.97], [0.90, 0.90], color="#f1f5f9", linewidth=0.8)
    row_h_a = min(0.065, 0.82 / max(n_asgn, 1))
    _draw_bar_rows(ax_as, assignee_counts, {}, total, 0.86, row_h_a, use_indicators=True)

    # ═══════════════ FOOTER ═══════════════
    ax_ft = fig.add_subplot(gs[4])
    ax_ft.set_xlim(0, 1); ax_ft.set_ylim(0, 1); ax_ft.axis("off")
    ax_ft.text(0.5, 0.5, f"Generated {now_str}  |  {total} issues  |  {assignee_total} assignees",
               fontsize=8, color="#000000", ha="center", va="center", fontfamily="Arial")

    # ── Save ──
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, facecolor=_BG)
    plt.close(fig)
    buf.seek(0)
    img_bytes = buf.read()
    img_b64 = base64.b64encode(img_bytes).decode("utf-8")
    return img_bytes, img_b64


def generate_digest_image(all_tickets, sprint_name=None):
    """Generate a full digest PNG: dashboard + risk items + summary tables."""
    if not sprint_name:
        from config import Config
        sprint_name = Config.CURRENT_SPRINT
    active = [t for t in all_tickets if t["status"] not in _HIDE_STATUSES]
    total_active = len(active)
    total_all = len(all_tickets)
    now_str = datetime.now().strftime("%d %b %Y, %I:%M %p IST")
    assignee_total = len(set(t["assignee_name"] for t in active))

    done_count = sum(1 for t in active if t["status"] in _DONE_STATUSES)
    blocked_count = sum(1 for t in active if t["status"] == "Blocked")
    new_count = sum(1 for t in active if t["status"] == "New")
    high_pri = sum(1 for t in active if t["priority"] in ("Highest", "High") and t["status"] not in _DONE_STATUSES)
    pct_done = round(done_count / total_active * 100) if total_active else 0

    if blocked_count >= 3 or high_pri >= 4:
        risk_level = "HIGH"
    elif blocked_count >= 1 or high_pri >= 2 or new_count > total_active * 0.4:
        risk_level = "MEDIUM"
    else:
        risk_level = "LOW"
    risk_color = {"HIGH": "#dc2626", "MEDIUM": "#d97706", "LOW": "#059669"}[risk_level]

    # Risk items
    risk_items = []
    for t in active:
        rtype = None
        if t["status"] == "Blocked":
            rtype = "BLOCKED"
        elif t["priority"] in ("Highest", "High") and t["status"] not in _DONE_STATUSES and t["status"] != "Blocked":
            rtype = "HIGH PRI"
        if rtype:
            name = (t["assignee_name"] or "Unassigned").split()[0]
            risk_items.append((rtype, t["key"], t["summary"][:40], t["priority"], name))

    # Counts
    status_counts = sorted(Counter(t["status"] for t in all_tickets).items(), key=lambda x: -x[1])
    pri_counts = sorted(Counter(t["priority"] for t in active).items(), key=lambda x: -x[1])
    asgn_counts = sorted(Counter(t["assignee_name"] or "Unassigned" for t in active).items(), key=lambda x: -x[1])

    blocked_keys = ", ".join(t["key"] for t in active if t["status"] == "Blocked")

    # ── Layout ──
    n_risk = max(len(risk_items), 1)
    n_status = len(status_counts)
    n_pri = len(pri_counts)
    n_asgn = len(asgn_counts)

    # Heights
    h_hdr = 0.7
    h_kpi = 0.9
    h_risk_banner = 0.5
    h_charts = max(n_status, n_pri, n_asgn, 4) * 0.22 + 0.6
    h_risk_tbl = n_risk * 0.18 + 0.5
    h_ft = 0.3
    fig_h = h_hdr + h_kpi + h_risk_banner + h_charts + h_risk_tbl + h_ft + 0.5

    fig = plt.figure(figsize=(12.8, fig_h), facecolor=_BG, dpi=150)
    gs = GridSpec(6, 1, figure=fig,
                  height_ratios=[h_hdr, h_kpi, h_risk_banner, h_charts, h_risk_tbl, h_ft],
                  hspace=0.03, left=0.03, right=0.97, top=0.99, bottom=0.01)

    # ═══ HEADER ═══
    ax = fig.add_subplot(gs[0]); ax.set_xlim(0,1); ax.set_ylim(0,1); ax.axis("off")
    _draw_rounded_rect(ax, 0, 0, 1, 1, _HEADER_BG, radius=0.01)
    ax.text(0.03, 0.62, "HEMS Sprint Dashboard", fontsize=16, fontweight="bold", color="#ffffff", va="center", fontfamily="Arial")
    ax.text(0.03, 0.28, f"{sprint_name}  \u2022  Daily Digest  \u2022  {now_str}", fontsize=8, color="#93c5fd", va="center", fontfamily="Arial")

    # ═══ KPIs ═══
    ax = fig.add_subplot(gs[1]); ax.set_xlim(0,1); ax.set_ylim(0,1); ax.axis("off")
    kpis = [
        (str(total_active), "TOTAL", _TITLE, "#059669"),
        (str(done_count), "DONE", "#059669", "#059669"),
        (f"{pct_done}%", "COMPLETE", "#2563eb", "#2563eb"),
        (str(blocked_count), "BLOCKED", "#dc2626", "#dc2626"),
        (str(high_pri), "HIGH PRI OPEN", "#ea580c", "#ea580c"),
        (risk_level, "SPRINT RISK", risk_color, risk_color),
    ]
    kpi_w = 0.145
    kpi_gap = (1.0 - 6 * kpi_w) / 7
    for i, (val, label, color, top_c) in enumerate(kpis):
        x = kpi_gap + i * (kpi_w + kpi_gap)
        _draw_rounded_rect(ax, x, 0.05, kpi_w, 0.9, _WHITE, ec=_BORDER, radius=0.008)
        _draw_rounded_rect(ax, x, 0.90, kpi_w, 0.05, top_c, radius=0.004)
        ax.text(x + kpi_w/2, 0.55, val, fontsize=18, fontweight="bold", color=color, ha="center", va="center", fontfamily="Arial")
        ax.text(x + kpi_w/2, 0.20, label, fontsize=6, color="#000", ha="center", va="center", fontfamily="Arial", fontweight="bold")

    # ═══ RISK BANNER ═══
    risk_bg = {"HIGH": "#fee2e2", "MEDIUM": "#fef3c7", "LOW": "#dcfce7"}[risk_level]
    ax = fig.add_subplot(gs[2]); ax.set_xlim(0,1); ax.set_ylim(0,1); ax.axis("off")
    _draw_rounded_rect(ax, 0.03, 0.1, 0.94, 0.8, risk_bg, ec=risk_bg, radius=0.008)
    _draw_rounded_rect(ax, 0.03, 0.1, 0.006, 0.8, risk_color, ec=risk_color, radius=0.002)
    ax.text(0.06, 0.60, f"Sprint Risk: {risk_level}", fontsize=10, fontweight="bold", color=risk_color, va="center", fontfamily="Arial")
    detail = f"{blocked_count} blocked"
    if blocked_keys:
        detail += f" ({blocked_keys})"
    detail += f"  |  {high_pri} high-pri open  |  {new_count} not started  |  {pct_done}% complete"
    ax.text(0.06, 0.28, detail, fontsize=7, color="#000", va="center", fontfamily="Arial")

    # ═══ 3 CHART PANELS ═══
    gs_charts = gs[3].subgridspec(1, 3, wspace=0.05)

    ax_st = fig.add_subplot(gs_charts[0,0]); ax_st.set_xlim(0,1); ax_st.set_ylim(0,1); ax_st.axis("off")
    _draw_rounded_rect(ax_st, 0, 0, 1, 1, _WHITE, ec=_BORDER, radius=0.01)
    ax_st.text(0.04, 0.95, "STATUS BREAKDOWN", fontsize=8, fontweight="bold", color=_TITLE, va="top", fontfamily="Arial")
    ax_st.plot([0.03, 0.97], [0.90, 0.90], color="#f1f5f9", linewidth=0.8)
    rh = min(0.065, 0.82 / max(n_status, 1))
    _draw_bar_rows(ax_st, status_counts, _STATUS_COLORS, total_all, 0.86, rh)

    ax_pr = fig.add_subplot(gs_charts[0,1]); ax_pr.set_xlim(0,1); ax_pr.set_ylim(0,1); ax_pr.axis("off")
    _draw_rounded_rect(ax_pr, 0, 0, 1, 1, _WHITE, ec=_BORDER, radius=0.01)
    ax_pr.text(0.04, 0.95, "PRIORITY BREAKDOWN", fontsize=8, fontweight="bold", color=_TITLE, va="top", fontfamily="Arial")
    ax_pr.plot([0.03, 0.97], [0.90, 0.90], color="#f1f5f9", linewidth=0.8)
    rh_p = min(0.065, 0.82 / max(n_pri, 1))
    _draw_bar_rows(ax_pr, pri_counts, _PRI_COLORS, total_active, 0.86, rh_p)

    ax_as = fig.add_subplot(gs_charts[0,2]); ax_as.set_xlim(0,1); ax_as.set_ylim(0,1); ax_as.axis("off")
    _draw_rounded_rect(ax_as, 0, 0, 1, 1, _WHITE, ec=_BORDER, radius=0.01)
    ax_as.text(0.04, 0.95, "ASSIGNEE WORKLOAD", fontsize=8, fontweight="bold", color=_TITLE, va="top", fontfamily="Arial")
    ax_as.plot([0.03, 0.97], [0.90, 0.90], color="#f1f5f9", linewidth=0.8)
    rh_a = min(0.065, 0.82 / max(n_asgn, 1))
    _draw_bar_rows(ax_as, asgn_counts, {}, total_active, 0.86, rh_a, use_indicators=True)

    # ═══ RISK ITEMS TABLE ═══
    ax = fig.add_subplot(gs[4]); ax.set_xlim(0,1); ax.set_ylim(0,1); ax.axis("off")
    _draw_rounded_rect(ax, 0.03, 0, 0.94, 1, _WHITE, ec=_BORDER, radius=0.01)
    ax.text(0.05, 0.95, "SPRINT RISK ITEMS", fontsize=8, fontweight="bold", color=_TITLE, va="top", fontfamily="Arial")
    ax.plot([0.04, 0.96], [0.90, 0.90], color="#f1f5f9", linewidth=0.8)

    # Table header
    cols = [0.05, 0.16, 0.28, 0.72, 0.84]
    hdrs = ["Risk", "Key", "Summary", "Priority", "Owner"]
    for ci, hdr in zip(cols, hdrs):
        ax.text(ci, 0.86, hdr, fontsize=6.5, fontweight="bold", color="#64748b", va="top", fontfamily="Arial")
    ax.plot([0.04, 0.96], [0.83, 0.83], color="#e2e8f0", linewidth=0.5)

    if risk_items:
        row_h_r = min(0.07, 0.78 / n_risk)
        for i, (rtype, key, summary, pri, owner) in enumerate(risk_items):
            y = 0.80 - i * row_h_r
            rc = "#dc2626" if rtype == "BLOCKED" else "#d97706"
            ax.text(cols[0], y, rtype, fontsize=6, fontweight="bold", color=rc, va="top", fontfamily="Arial")
            ax.text(cols[1], y, key, fontsize=6, color="#1d4ed8", va="top", fontfamily="Arial", fontweight="bold")
            ax.text(cols[2], y, summary, fontsize=6, color="#334155", va="top", fontfamily="Arial")
            ax.text(cols[3], y, pri, fontsize=6, color="#334155", va="top", fontfamily="Arial")
            ax.text(cols[4], y, owner, fontsize=6, color="#334155", va="top", fontfamily="Arial")
    else:
        ax.text(0.5, 0.5, "No risk items", fontsize=8, color="#059669", ha="center", va="center", fontfamily="Arial")

    # ═══ FOOTER ═══
    ax = fig.add_subplot(gs[5]); ax.set_xlim(0,1); ax.set_ylim(0,1); ax.axis("off")
    ax.text(0.5, 0.5, f"Generated {now_str}  |  {total_active} active issues  |  {assignee_total} assignees  |  {total_all} total",
            fontsize=7, color="#64748b", ha="center", va="center", fontfamily="Arial")

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, facecolor=_BG)
    plt.close(fig)
    buf.seek(0)
    img_bytes = buf.read()
    return img_bytes, base64.b64encode(img_bytes).decode("utf-8")


def save_dashboard_image(all_tickets, path=None):
    """Generate and save dashboard to a file. Returns the file path."""
    if path is None:
        path = os.path.join(os.path.dirname(__file__), "dashboard.png")
    img_bytes, _ = generate_dashboard_image(all_tickets)
    with open(path, "wb") as f:
        f.write(img_bytes)
    return path
