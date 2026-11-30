"""Tests cho task review logwork tuần."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GOOGLE_CHAT_WEBHOOK_URL", "https://chat.googleapis.com/v1/spaces/test/messages?key=test")
os.environ.setdefault("INTERNAL_USERNAME", "testuser")
os.environ.setdefault("INTERNAL_PASSWORD", "testpass")
os.environ.setdefault("INTERNAL_WORKLOG_URL", "https://10.0.0.1:8618/op_pm/Worklog?fav=test")
os.environ.setdefault("INTERNAL_WORKLOG_WEEKLY_URL", "https://10.0.0.1:8618/op_pm/Worklog?Fav=weekly")

from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from src.scheduler.tasks import TaskScheduler


@pytest.fixture
def scheduler(monkeypatch):
    monkeypatch.setenv("GOOGLE_CHAT_WEBHOOK_URL", "https://chat.googleapis.com/v1/spaces/test/messages?key=test")
    ts = TaskScheduler()
    ts.bot = MagicMock()
    ts.logwork = MagicMock()
    ts.sprint_manager = MagicMock()
    ts.sprint_manager.get_current_sprint.return_value = MagicMock(name="Sprint 21")
    return ts


class TestWeeklyLogworkTask:
    def test_uses_fallback_when_ai_disabled(self, scheduler):
        weekly_data = {
            "week_label": "09/06 – 15/06/2026",
            "summary": {"fully_compliant": 1, "team_size": 1, "no_log_days": 0},
            "members": [{"name": "A", "missing_days": [], "days": []}],
        }
        scheduler.logwork.fetch_logwork_week.return_value = weekly_data

        mock_ai = MagicMock()
        mock_ai.enabled = False

        with patch("src.ai.get_ai", return_value=mock_ai):
            scheduler.task_weekly_logwork_review()

        scheduler.bot.notify_weekly_logwork_review.assert_called_once()
        msg = scheduler.bot.notify_weekly_logwork_review.call_args[0][0]
        assert "REVIEW LOG WORK TUẦN" in msg
        assert "Sprint 21" in msg
        mock_ai.summarize_weekly_logwork.assert_not_called()

    def test_uses_ai_insight_when_available(self, scheduler):
        weekly_data = {
            "week_label": "09/06 – 15/06/2026",
            "summary": {"fully_compliant": 2, "team_size": 2, "no_log_days": 0},
            "members": [],
        }
        scheduler.logwork.fetch_logwork_week.return_value = weekly_data

        mock_ai = MagicMock()
        mock_ai.enabled = True
        mock_ai.summarize_weekly_logwork.return_value = "Insight tuần từ AI"

        with patch("src.ai.get_ai", return_value=mock_ai):
            scheduler.task_weekly_logwork_review()

        msg = scheduler.bot.notify_weekly_logwork_review.call_args[0][0]
        assert "Insight tuần từ AI" in msg

    def test_scraping_error_sends_error_template(self, scheduler):
        from src.scrapers.base_scraper import ScrapingError

        scheduler.logwork.fetch_logwork_week.side_effect = ScrapingError(
            "fail", step="login", detail="auth"
        )

        with patch("src.ai.get_ai"):
            scheduler.task_weekly_logwork_review()

        msg = scheduler.bot.notify_weekly_logwork_review.call_args[0][0]
        assert "KHÔNG REVIEW ĐƯỢC" in msg
        assert "Đăng nhập" in msg
