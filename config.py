import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # Jira
    JIRA_SERVER = os.getenv("JIRA_SERVER", "https://your-company.atlassian.net")
    JIRA_EMAIL = os.getenv("JIRA_EMAIL", "")
    JIRA_API_TOKEN = os.getenv("JIRA_API_TOKEN", "")
    JIRA_PROJECT = os.getenv("JIRA_PROJECT", "")
    # Comma-separated list of projects to track (empty = auto-discover all)
    JIRA_PROJECTS = os.getenv("JIRA_PROJECTS", "")
    JIRA_JQL = os.getenv(
        "JIRA_JQL",
        f"project = {os.getenv('JIRA_PROJECT', 'HEMS')} AND type IN (Task, Bug, Story) AND fixversion = \"{os.getenv('CURRENT_SPRINT', 'HEMS-26.11.1')}\" ORDER BY status ASC, key ASC, created DESC",
    )

    @classmethod
    def get_project_list(cls):
        """Return list of configured projects from JIRA_PROJECTS, falling back to JIRA_PROJECT."""
        raw = cls.JIRA_PROJECTS
        if raw:
            return [p.strip() for p in raw.split(",") if p.strip()]
        if cls.JIRA_PROJECT:
            return [cls.JIRA_PROJECT]
        return []

    # Email / SMTP
    SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    EMAIL_FROM = os.getenv("EMAIL_FROM", "")

    # Microsoft Teams
    TEAMS_WEBHOOK_URL = os.getenv("TEAMS_WEBHOOK_URL", "")
    TEAMS_GROUP_CHAT_URL = os.getenv("TEAMS_GROUP_CHAT_URL", "")  # single (backward compat)
    TEAMS_GROUP_CHAT_URLS = []  # populated below

    @classmethod
    def get_group_chat_urls(cls):
        """Return list of all configured group chat webhook URLs."""
        urls = []
        # Support comma-separated list in TEAMS_GROUP_CHAT_URLS env var
        multi = os.getenv("TEAMS_GROUP_CHAT_URLS", "")
        if multi:
            urls.extend([u.strip() for u in multi.split(",") if u.strip()])
        # Also include the single URL if set and not already in the list
        single = cls.TEAMS_GROUP_CHAT_URL
        if single and single not in urls:
            urls.append(single)
        return urls

    # Sprint
    CURRENT_SPRINT = os.getenv("CURRENT_SPRINT", "HEMS-26.11.1")

    # Scheduler
    EOD_TIME = os.getenv("EOD_TIME", "18:00")
    TIMEZONE = os.getenv("TIMEZONE", "Asia/Kolkata")

    @classmethod
    def is_jira_configured(cls):
        return bool(cls.JIRA_SERVER and cls.JIRA_EMAIL and cls.JIRA_API_TOKEN)

    @classmethod
    def is_email_configured(cls):
        return bool(cls.SMTP_SERVER and cls.SMTP_USERNAME and cls.SMTP_PASSWORD and cls.EMAIL_FROM)

    @classmethod
    def is_teams_configured(cls):
        return bool(cls.TEAMS_WEBHOOK_URL)
