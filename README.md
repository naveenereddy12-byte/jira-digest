# Jira Daily Digest

A Flask web app that **pulls Jira tickets** and **sends daily EOD email summaries** to each team member.

## Features

- **Dashboard** – live ticket stats, status/priority breakdown
- **Ticket Browser** – search with custom JQL, grouped by assignee
- **Email Digest** – beautiful HTML emails sent per-assignee
- **Daily Scheduler** – APScheduler runs at your configured EOD time automatically
- **Manual Trigger** – send digests on-demand from the UI
- **Test Email** – verify SMTP settings before going live
- **Job History** – view past scheduled runs and results

## Setup

### 1. Install dependencies

```bash
cd jira-daily-digest
pip install -r requirements.txt
```

### 2. Configure environment

Copy the example env file and fill in your credentials:

```bash
cp .env.example .env
```

Edit `.env`:

| Variable | Description |
|---|---|
| `JIRA_SERVER` | Your Jira instance URL (e.g. `https://company.atlassian.net`) |
| `JIRA_EMAIL` | Email associated with your Jira account |
| `JIRA_API_TOKEN` | [Jira API token](https://id.atlassian.com/manage-profile/security/api-tokens) |
| `JIRA_PROJECT` | Default project key (e.g. `PROJ`) |
| `JIRA_JQL` | Default JQL filter for tickets |
| `SMTP_SERVER` | SMTP host (default: `smtp.gmail.com`) |
| `SMTP_PORT` | SMTP port (default: `587`) |
| `SMTP_USERNAME` | SMTP login email |
| `SMTP_PASSWORD` | SMTP password / [App Password](https://myaccount.google.com/apppasswords) |
| `EMAIL_FROM` | Sender email address |
| `EOD_TIME` | Daily digest time in 24h format (default: `18:00`) |
| `TIMEZONE` | Timezone (default: `Asia/Kolkata`) |

### 3. Run

```bash
python app.py
```

Open **http://localhost:5002** in your browser.

## Architecture

```
jira-daily-digest/
├── app.py            # Flask server + API routes
├── config.py         # Environment config loader
├── jira_client.py    # Jira REST API integration
├── email_sender.py   # SMTP email builder & sender
├── scheduler.py      # APScheduler daily EOD job
├── templates/
│   └── index.html    # Single-page dashboard UI
├── .env.example      # Sample environment variables
├── requirements.txt  # Python dependencies
└── README.md
```
