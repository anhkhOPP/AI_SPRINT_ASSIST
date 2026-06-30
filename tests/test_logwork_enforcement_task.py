"""Tests cho logwork tag + insight tasks."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GOOGLE_CHAT_WEBHOOK_URL", "https://chat.googleapis.com/v1/spaces/test/messages?key=test")
os.environ.setdefault("INTERNAL_USERNAME", "testuser")
os.environ.setdefault("INTERNAL_PASSWORD", "testpass")
os.environ.setdefault("INTERNAL_WORKLOG_URL", "https://10.0.0.1:8618/op_pm/Worklog?fav=test")

from unittest.mock import MagicMock, patch

import pytest

from src.scheduler.tasks import TaskScheduler


@pytest.fixture
def scheduler(monkeypatch):
    ts = TaskScheduler.__new__(TaskScheduler)
    ts.cfg = MagicMock()
    ts.cfg.schedule.parse_time = lambda t: tuple(int(x) for x in t.split(":"))
    ts.cfg.schedule.logwork_tag_missing_time = "17:45"
    ts.cfg.schedule.saturday_tag_missing_time = "12:15"
    ts.cfg.schedule.logwork_insight_time = "18:00"
    ts.cfg.schedule.saturday_insight_time = "12:30"
    ts.cfg.schedule.logwork_tag_interval_min = 5
    ts.cfg.sprint.duration_weeks = 2
    ts.tz = __import__("pytz").timezone("Asia/Ho_Chi_Minh")
    ts.bot = MagicMock()
    ts.logwork = MagicMock()
    ts.daily = MagicMock()
    ts.sprint_manager = MagicMock()
    ts.sprint_scraper = MagicMock()
    ts._logwork_tag_confirmed_date = None
    return ts


class TestLogworkEnforcementTasks:
    def test_tag_missing_excludes_on_leave(self, scheduler):
        scheduler.logwork.fetch_logwork_data.return_value = {
            "missing": [{"name": "A", "hours": 2.0, "required": 7.5}],
            "on_leave": [{"name": "B", "label": "nghỉ"}],
        }
        scheduler._get_capacity_map = MagicMock(return_value=MagicMock())

        with patch("src.utils.schedule_utils.WorkdayCalendar") as wc:
            wc.should_send_logwork_reminder_today.return_value = True
            wc.get_min_hours.return_value = 7.5
            wc.is_saturday_workday.return_value = False
            with patch("src.utils.schedule_utils.today_vn", return_value=__import__("datetime").date(2026, 6, 27)):
                with patch.object(scheduler, "_logwork_insight_cutoff_reached", return_value=False):
                    with patch.object(scheduler, "_logwork_tag_round_no", return_value=1):
                        scheduler.task_logwork_tag_missing()

        msg = scheduler.bot.notify_logwork_tag_missing.call_args[0][0]
        assert "Đang nghỉ" in msg
        assert "B" in msg
        assert "A" in msg

    def test_insight_uses_fallback_when_ai_off(self, scheduler):
        detail = {"date": "2026-06-27", "members": []}
        scheduler.logwork.fetch_logwork_detail.return_value = detail
        scheduler.daily.fetch_daily_data.return_value = {"entries": []}
        scheduler.sprint_manager.get_current_sprint.return_value = MagicMock(name="Sprint 22")
        scheduler._fetch_sprint_progress = MagicMock(return_value=({"name": "Sprint 22"}, "Sprint 22"))
        scheduler._get_capacity_map = MagicMock(return_value=None)

        mock_ai = MagicMock()
        mock_ai.enabled = False

        with patch("src.utils.schedule_utils.WorkdayCalendar") as wc:
            wc.should_send_logwork_reminder_today.return_value = True
            with patch("src.ai.get_ai", return_value=mock_ai):
                with patch("src.utils.insight_checklist.load_insight_checklist", return_value="checklist"):
                    scheduler.task_logwork_insight()

        scheduler.bot.notify_logwork_insight.assert_called_once()
        msg = scheduler.bot.notify_logwork_insight.call_args[0][0]
        assert "fallback" in msg.lower() or "BÁO CÁO" in msg

    def test_insight_uses_ai_when_available(self, scheduler):
        scheduler.logwork.fetch_logwork_detail.return_value = {"members": []}
        scheduler.daily.fetch_daily_data.return_value = {}
        scheduler._fetch_sprint_progress = MagicMock(
            return_value=({"status": "on_track"}, "Sprint 22"),
        )
        scheduler._get_capacity_map = MagicMock(return_value=None)

        mock_ai = MagicMock()
        mock_ai.enabled = True
        mock_ai.analyze_logwork_insight.return_value = "Insight từ AI"

        with patch("src.utils.schedule_utils.WorkdayCalendar") as wc:
            wc.should_send_logwork_reminder_today.return_value = True
            with patch("src.ai.get_ai", return_value=mock_ai):
                with patch("src.utils.insight_checklist.load_insight_checklist", return_value="x"):
                    scheduler.task_logwork_insight()

        msg = scheduler.bot.notify_logwork_insight.call_args[0][0]
        assert "Insight từ AI" in msg
