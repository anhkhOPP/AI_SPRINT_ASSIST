"""
Unit tests cho SprintManager.
"""
import os
import sys
import json
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GOOGLE_CHAT_WEBHOOK_URL", "https://chat.googleapis.com/v1/spaces/test/messages?key=test")
os.environ.setdefault("CURRENT_SPRINT_NAME", "Sprint Test")
os.environ.setdefault("CURRENT_SPRINT_START", "2024-01-01")
os.environ.setdefault("SPRINT_DURATION_WEEKS", "2")

import pytest
from src.sprint.manager import SprintManager, Sprint, SprintEvent, SprintState


@pytest.fixture
def temp_data_dir(tmp_path, monkeypatch):
    """Dùng thư mục tạm cho data files."""
    monkeypatch.setattr(SprintManager, "DATA_DIR", tmp_path)
    monkeypatch.setattr(SprintManager, "SPRINT_FILE", tmp_path / "sprints.json")
    monkeypatch.setattr(SprintManager, "CURRENT_SPRINT_FILE", tmp_path / "current_sprint.json")

    today = date.today()
    current_sprint = {
        "name": "Sprint Test",
        "start_date": (today - timedelta(days=7)).strftime("%Y-%m-%d"),
        "end_date": (today + timedelta(days=7)).strftime("%Y-%m-%d"),
        "state": SprintState.ACTIVE,
        "goal": "",
        "team_members": [],
        "events": [],
        "metrics": {
            "planned_points": 0,
            "completed_points": 0,
            "planned_tasks": 0,
            "completed_tasks": 0,
        },
    }
    (tmp_path / "current_sprint.json").write_text(
        json.dumps(current_sprint), encoding="utf-8"
    )
    return tmp_path


class TestSprintEvent:

    def test_days_until_future(self):
        future_date = (date.today() + timedelta(days=5)).strftime("%Y-%m-%d")
        event = SprintEvent(
            event_type="review",
            scheduled_date=future_date,
            scheduled_time="14:00",
        )
        assert event.days_until() == 5

    def test_days_until_today(self):
        today = date.today().strftime("%Y-%m-%d")
        event = SprintEvent(
            event_type="review",
            scheduled_date=today,
            scheduled_time="14:00",
        )
        assert event.days_until() == 0

    def test_days_until_past(self):
        past_date = (date.today() - timedelta(days=2)).strftime("%Y-%m-%d")
        event = SprintEvent(
            event_type="review",
            scheduled_date=past_date,
            scheduled_time="14:00",
        )
        assert event.days_until() == -2

    def test_to_dict_and_from_dict(self):
        event = SprintEvent(
            event_type="planning",
            scheduled_date="2024-01-29",
            scheduled_time="09:00",
            meeting_link="https://meet.google.com/test",
        )
        d = event.to_dict()
        restored = SprintEvent.from_dict(d)
        assert restored.event_type == event.event_type
        assert restored.scheduled_date == event.scheduled_date
        assert restored.meeting_link == event.meeting_link


class TestSprint:

    def test_days_remaining_future(self):
        future_end = (date.today() + timedelta(days=10)).strftime("%Y-%m-%d")
        sprint = Sprint(name="Sprint 1", start_date="2024-01-01", end_date=future_end)
        assert sprint.days_remaining() == 10

    def test_is_active_true(self):
        yesterday = (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
        tomorrow = (date.today() + timedelta(days=1)).strftime("%Y-%m-%d")
        sprint = Sprint(name="Sprint 1", start_date=yesterday, end_date=tomorrow)
        assert sprint.is_active() is True

    def test_is_active_future(self):
        future_start = (date.today() + timedelta(days=5)).strftime("%Y-%m-%d")
        future_end = (date.today() + timedelta(days=19)).strftime("%Y-%m-%d")
        sprint = Sprint(name="Sprint 1", start_date=future_start, end_date=future_end)
        assert sprint.is_active() is False

    def test_get_event_found(self):
        sprint = Sprint(name="Sprint 1", start_date="2024-01-01", end_date="2024-01-14")
        event = SprintEvent(event_type="review", scheduled_date="2024-01-12", scheduled_time="14:00")
        sprint.events.append(event.to_dict())

        found = sprint.get_event("review")
        assert found is not None
        assert found.event_type == "review"

    def test_get_event_not_found(self):
        sprint = Sprint(name="Sprint 1", start_date="2024-01-01", end_date="2024-01-14")
        assert sprint.get_event("review") is None


class TestSprintManager:

    def test_init_creates_sprint(self, temp_data_dir):
        manager = SprintManager()
        sprint = manager.get_current_sprint()
        assert sprint is not None
        assert sprint.name  # Sprint có tên hợp lệ

    def test_update_sprint_event(self, temp_data_dir):
        manager = SprintManager()
        future_date = (date.today() + timedelta(days=5)).strftime("%Y-%m-%d")

        event = manager.update_sprint_event(
            event_type="review",
            scheduled_date=future_date,
            scheduled_time="14:00",
            created_by="PM",
        )

        assert event.event_type == "review"
        assert event.scheduled_date == future_date

        # Kiểm tra được lưu
        sprint = manager.get_current_sprint()
        saved_event = sprint.get_event("review")
        assert saved_event is not None
        assert saved_event.scheduled_date == future_date

    def test_get_upcoming_events(self, temp_data_dir):
        manager = SprintManager()
        future_date = (date.today() + timedelta(days=3)).strftime("%Y-%m-%d")
        manager.update_sprint_event("review", future_date, "14:00")

        events = manager.get_upcoming_events(days_ahead=7)
        assert len(events) >= 1

    def test_should_send_prep_reminder(self, temp_data_dir):
        manager = SprintManager()
        # Ngày mai
        tomorrow = (date.today() + timedelta(days=1)).strftime("%Y-%m-%d")
        manager.update_sprint_event("review", tomorrow, "14:00")

        should_send, days = manager.should_send_prep_reminder("review")
        assert should_send is True
        assert days == 1

    def test_get_sprint_stats(self, temp_data_dir):
        manager = SprintManager()
        manager.update_metrics(planned_points=50, completed_points=40)
        stats = manager.get_sprint_stats()

        assert "sprint_name" in stats
        assert "days_remaining" in stats
        assert stats["velocity_percent"] == 80.0

    def test_persist_sprint_to_file(self, temp_data_dir):
        manager1 = SprintManager()
        future_date = (date.today() + timedelta(days=7)).strftime("%Y-%m-%d")
        manager1.update_sprint_event("review", future_date, "14:00")

        # Load lại từ file
        manager2 = SprintManager()
        sprint = manager2.get_current_sprint()
        event = sprint.get_event("review")
        assert event is not None
        assert event.scheduled_date == future_date

    def test_auto_advance_when_end_date_passed(self, temp_data_dir):
        yesterday = (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
        two_weeks_ago = (date.today() - timedelta(days=14)).strftime("%Y-%m-%d")
        stale_sprint = {
            "name": "Sprint 20",
            "start_date": two_weeks_ago,
            "end_date": yesterday,
            "state": SprintState.ACTIVE,
            "goal": "",
            "team_members": [],
            "events": [
                {
                    "event_type": "review",
                    "scheduled_date": yesterday,
                    "scheduled_time": "14:00",
                    "meeting_link": "",
                    "notes": "",
                    "notified_1day": False,
                    "notified_3days": False,
                    "created_by": "PM",
                    "created_at": "",
                }
            ],
            "metrics": {
                "planned_points": 0,
                "completed_points": 0,
                "planned_tasks": 0,
                "completed_tasks": 0,
            },
        }
        (temp_data_dir / "current_sprint.json").write_text(
            json.dumps(stale_sprint), encoding="utf-8"
        )

        manager = SprintManager()
        sprint = manager.get_current_sprint()

        assert sprint.name == "Sprint 21"
        assert sprint.get_event("review") is None
        assert (temp_data_dir / "sprints.json").exists()

    def test_auto_advance_multiple_sprints(self, temp_data_dir, monkeypatch):
        monkeypatch.setenv("SPRINT_DURATION_WEEKS", "2")
        four_weeks_ago = (date.today() - timedelta(days=28)).strftime("%Y-%m-%d")
        five_weeks_ago = (date.today() - timedelta(days=35)).strftime("%Y-%m-%d")
        stale_sprint = {
            "name": "Sprint 18",
            "start_date": five_weeks_ago,
            "end_date": four_weeks_ago,
            "state": SprintState.ACTIVE,
            "goal": "",
            "team_members": [],
            "events": [],
            "metrics": {
                "planned_points": 0,
                "completed_points": 0,
                "planned_tasks": 0,
                "completed_tasks": 0,
            },
        }
        (temp_data_dir / "current_sprint.json").write_text(
            json.dumps(stale_sprint), encoding="utf-8"
        )

        manager = SprintManager()
        sprint = manager.get_current_sprint()

        assert sprint.name == "Sprint 20"
        end = datetime.strptime(sprint.end_date, "%Y-%m-%d").date()
        assert end >= date.today()

    def test_reload_from_disk_picks_up_external_change(self, temp_data_dir):
        manager = SprintManager()
        assert manager.get_current_sprint().name == "Sprint Test"

        today = date.today()
        updated = {
            "name": "Sprint 21",
            "start_date": (today - timedelta(days=7)).strftime("%Y-%m-%d"),
            "end_date": (today + timedelta(days=7)).strftime("%Y-%m-%d"),
            "state": SprintState.ACTIVE,
            "goal": "",
            "team_members": [],
            "events": [],
            "metrics": {
                "planned_points": 0,
                "completed_points": 0,
                "planned_tasks": 0,
                "completed_tasks": 0,
            },
        }
        (temp_data_dir / "current_sprint.json").write_text(
            json.dumps(updated), encoding="utf-8"
        )

        manager.reload_from_disk()
        assert manager.get_current_sprint().name == "Sprint 21"

    def _write_sprint_start(self, temp_data_dir, start_date: str):
        today = date.today()
        data = {
            "name": "Sprint Test",
            "start_date": start_date,
            "end_date": (today + timedelta(days=14)).strftime("%Y-%m-%d"),
            "state": SprintState.ACTIVE,
            "goal": "",
            "team_members": [],
            "events": [],
            "metrics": {
                "planned_points": 0,
                "completed_points": 0,
                "planned_tasks": 0,
                "completed_tasks": 0,
            },
        }
        (temp_data_dir / "current_sprint.json").write_text(
            json.dumps(data), encoding="utf-8"
        )

    def test_is_first_monday_of_sprint_true(self, temp_data_dir):
        """Thứ 2 trong tuần đầu sprint → True."""
        monday = date(2026, 6, 29)  # Monday
        self._write_sprint_start(temp_data_dir, monday.strftime("%Y-%m-%d"))
        manager = SprintManager()
        with patch("src.sprint.manager.today_vn", return_value=monday):
            assert manager.is_first_monday_of_sprint() is True

    def test_is_first_monday_of_sprint_second_week_false(self, temp_data_dir):
        """Thứ 2 tuần thứ 2 của sprint → False."""
        start = date(2026, 6, 22)  # Monday week 1
        second_monday = date(2026, 6, 29)  # Monday week 2 (7 days later)
        self._write_sprint_start(temp_data_dir, start.strftime("%Y-%m-%d"))
        manager = SprintManager()
        with patch("src.sprint.manager.today_vn", return_value=second_monday):
            assert manager.is_first_monday_of_sprint() is False

    def test_is_first_monday_of_sprint_not_monday_false(self, temp_data_dir):
        """Không phải Thứ 2 → False dù trong tuần đầu sprint."""
        start = date(2026, 6, 29)
        tuesday = date(2026, 6, 30)
        self._write_sprint_start(temp_data_dir, start.strftime("%Y-%m-%d"))
        manager = SprintManager()
        with patch("src.sprint.manager.today_vn", return_value=tuesday):
            assert manager.is_first_monday_of_sprint() is False
