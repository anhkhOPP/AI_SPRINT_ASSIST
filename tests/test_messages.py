"""
Tests cho MessageTemplates.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GOOGLE_CHAT_WEBHOOK_URL", "https://chat.googleapis.com/v1/spaces/test/messages?key=test")
os.environ.setdefault("INTERNAL_USERNAME", "testuser")
os.environ.setdefault("INTERNAL_PASSWORD", "testpass")

import pytest
from datetime import date
from src.reminders.messages import MessageTemplates


class TestMessageTemplates:

    def test_daily_meeting_reminder(self):
        msg = MessageTemplates.daily_meeting_reminder()
        assert "DAILY" in msg or "daily" in msg.lower()
        assert "09:10" in msg or "standup" in msg.lower()

    def test_logwork_reminder_contains_hours(self):
        msg = MessageTemplates.logwork_reminder(7.5)
        assert "7.5" in msg
        assert "log" in msg.lower()

    def test_missing_logwork_empty(self):
        msg = MessageTemplates.missing_logwork_report([], 7.5)
        assert "✅" in msg or "đủ" in msg.lower()

    def test_missing_logwork_with_members(self):
        members = [
            {"name": "Nguyen Van A", "position": "Developer", "hours": 3.0},
            {"name": "Tran Thi B", "position": "QA", "hours": 0.0},
        ]
        msg = MessageTemplates.missing_logwork_report(members, 7.5)
        assert "Nguyen Van A" in msg
        assert "Tran Thi B" in msg
        assert "Developer" in msg
        assert "2" in msg

    def test_missing_logwork_shows_hours(self):
        members = [{"name": "A", "position": "Dev", "hours": 3.5}]
        msg = MessageTemplates.missing_logwork_report(members, 7.5)
        assert "3.5" in msg

    def test_logwork_fetch_error_shows_step_and_detail(self):
        msg = MessageTemplates.logwork_fetch_error(
            check_date=date(2026, 6, 9),
            step="parse_json",
            url="https://10.0.0.1:8618/op_pm/Worklog",
            status_code=200,
            detail="Response không phải JSON",
        )
        assert "09/06/2026" in msg
        assert "Parse JSON" in msg
        assert "Worklog" in msg
        assert "HTTP: 200" in msg
        assert "Response không phải JSON" in msg

    def test_daily_fetch_error_shows_step_and_detail(self):
        msg = MessageTemplates.daily_fetch_error(
            check_date=date(2026, 6, 10),
            step="print_export",
            url="https://10.0.0.1:8618/op_pm/HtmlDocument/Print/abc",
            detail="Không tìm thấy '10-Jun-2026' sau 3 lần thử",
        )
        assert "10/06/2026" in msg
        assert "Print export" in msg
        assert "Print/abc" in msg
        assert "10-Jun-2026" in msg

    def test_missing_daily_empty(self):
        msg = MessageTemplates.missing_daily_report([])
        assert "✅" in msg or "đầy đủ" in msg.lower()

    def test_missing_daily_with_members(self):
        members = [
            {"name": "Le Van C", "position": "Tech Lead"},
        ]
        msg = MessageTemplates.missing_daily_report(members)
        assert "Le Van C" in msg
        assert "Tech Lead" in msg

    def test_ask_pm_sprint_review(self):
        msg = MessageTemplates.ask_pm_sprint_review("Sprint 19", "https://bot.example.com")
        assert "Sprint 19" in msg
        assert "set_review" in msg
        assert "Thứ 5" in msg

    def test_ask_pm_sprint_planning(self):
        msg = MessageTemplates.ask_pm_sprint_planning("Sprint 23")
        assert "Sprint 23" in msg
        assert "set_planning" not in msg
        assert "Backlog" in msg

    def test_sprint_review_prep_today(self):
        msg = MessageTemplates.sprint_review_prep("Sprint 19", "26/05/2026 14:00", 0)
        assert "HÔM NAY" in msg
        assert "Sprint 19" in msg

    def test_sprint_review_prep_tomorrow(self):
        msg = MessageTemplates.sprint_review_prep("Sprint 19", "26/05/2026 14:00", 1)
        assert "NGÀY MAI" in msg

    def test_sprint_review_prep_3days(self):
        msg = MessageTemplates.sprint_review_prep("Sprint 19", "28/05/2026 14:00", 3)
        assert "3 ngày" in msg

    def test_sprint_review_prep_with_link(self):
        msg = MessageTemplates.sprint_review_prep(
            "Sprint 19", "26/05/2026 14:00", 1, "https://meet.google.com/xxx"
        )
        assert "https://meet.google.com/xxx" in msg

    def test_confirm_sprint_event_review(self):
        msg = MessageTemplates.confirm_sprint_event("review", "26/05/2026", "14:00")
        assert "Sprint Review" in msg
        assert "26/05/2026" in msg

    def test_confirm_sprint_event_planning(self):
        msg = MessageTemplates.confirm_sprint_event("planning", "27/05/2026", "09:00")
        assert "Sprint Planning" in msg

    def test_announce_sprint_event(self):
        msg = MessageTemplates.announce_sprint_event(
            "Sprint 19", "review", "26/05/2026", "14:00"
        )
        assert "Sprint 19" in msg
        assert "REVIEW" in msg.upper()

    def test_weekly_logwork_review_with_insight(self):
        data = {
            "week_label": "09/06 – 15/06/2026",
            "summary": {"fully_compliant": 2, "team_size": 3},
        }
        msg = MessageTemplates.weekly_logwork_review(
            data, "✅ Team ổn", "Sprint 21"
        )
        assert "09/06" in msg
        assert "Sprint 21" in msg
        assert "Team ổn" in msg
        assert "2/3" in msg

    def test_weekly_logwork_review_insight_shows_leave(self):
        data = {
            "week_label": "22/06 – 28/06/2026",
            "summary": {"fully_compliant": 2, "team_size": 3},
            "members": [
                {"name": "A", "leave_days": []},
                {"name": "Phạm Chí Thành", "leave_days": ["2026-06-27"]},
            ],
        }
        msg = MessageTemplates.weekly_logwork_review(data, "✅ Team ổn", "Sprint 22")
        assert "Ngày nghỉ" in msg
        assert "Phạm Chí Thành" in msg
        assert "27/06" in msg

    def test_weekly_logwork_review_fallback_partial(self):
        data = {
            "week_label": "09/06 – 15/06/2026",
            "summary": {
                "fully_compliant": 1,
                "team_size": 2,
                "no_log_days": 2,
            },
            "members": [
                {
                    "name": "A",
                    "missing_days": [],
                    "days": [{"date": "2026-06-09", "hours": 7.5, "required": 7.5, "ok": True}],
                },
                {
                    "name": "B",
                    "missing_days": ["2026-06-09", "2026-06-10"],
                    "days": [
                        {"date": "2026-06-09", "hours": 0, "required": 7.5, "ok": False, "deficit": 7.5},
                        {"date": "2026-06-10", "hours": 4.0, "required": 7.5, "ok": False, "deficit": 3.5},
                    ],
                },
            ],
        }
        msg = MessageTemplates.weekly_logwork_review_fallback(data, "Sprint 21")
        assert "B" in msg
        assert "chưa log" in msg
        assert "thiếu" in msg
        assert "A" in msg

    def test_weekly_logwork_fetch_error(self):
        msg = MessageTemplates.weekly_logwork_fetch_error(
            week_start=date(2026, 6, 9),
            week_end=date(2026, 6, 15),
            step="post_api",
            url="https://10.0.0.1/op_pm/Worklog",
            detail="timeout",
        )
        assert "09/06/2026" in msg
        assert "15/06/2026" in msg
        assert "POST API" in msg

    def test_logwork_tag_missing_round1(self):
        missing = [{"name": "A", "hours": 3.0}]
        msg = MessageTemplates.logwork_tag_missing(missing, 7.5, round_no=1)
        assert "NHẮC LOG WORK" in msg
        assert "*A*" in msg
        assert "7.5" in msg

    def test_logwork_tag_missing_escalates(self):
        missing = [{"name": "A", "hours": 0.0}]
        msg = MessageTemplates.logwork_tag_missing(missing, 7.5, round_no=3)
        assert "lần cuối" in msg.lower() or "cuối" in msg

    def test_logwork_all_logged(self):
        msg = MessageTemplates.logwork_all_logged(7.5)
        assert "đủ" in msg.lower()

    def test_missing_logwork_shows_on_leave(self):
        msg = MessageTemplates.missing_logwork_report(
            [], 7.5, date(2026, 6, 27),
            on_leave=[{"name": "Phạm Chí Thành"}],
        )
        assert "Đang nghỉ" in msg
        assert "Phạm Chí Thành" in msg

    def test_logwork_tag_missing_shows_on_leave(self):
        msg = MessageTemplates.logwork_tag_missing(
            [{"name": "A", "hours": 2, "required": 7.5}],
            7.5, round_no=1,
            on_leave=[{"name": "B"}],
        )
        assert "Đang nghỉ" in msg
        assert "B" in msg

    def test_logwork_insight_fallback_estimate(self):
        detail = {"members": []}
        sprint = {
            "name": "Sprint 22",
            "done": 10,
            "total_tasks": 20,
            "percent_done": 50,
            "status": "behind",
            "bad_tasks": [
                {
                    "title": "Task X", "assignee": "Dev A", "kind": "no_estimate",
                    "reason": "Chưa có estimate",
                    "insight": "Làm việc với Tech Lead để bổ sung estimate.",
                },
            ],
        }
        msg = MessageTemplates.logwork_insight_fallback(detail, sprint)
        assert "Tech Lead" in msg
        assert "Sprint 22" in msg
        assert "Task X" in msg

    def test_logwork_insight_fallback_no_bad_tasks(self):
        msg = MessageTemplates.logwork_insight_fallback(
            {"members": []},
            {"name": "Sprint 22", "done": 5, "total_tasks": 5, "percent_done": 100, "status": "ahead"},
        )
        assert "Sprint 22" in msg
        assert "xấu" in msg.lower() or "✅" in msg

    def test_us_no_evidence_in_bad_tasks(self):
        bad = [{
            "title": "US Done X", "assignee": "", "kind": "us_no_evidence",
            "url": "https://pm/op_pm/UserStory/QuickView/u1",
            "reason": "US Done nhưng thiếu evidence (additionalInfo trống)",
            "insight": "Bổ sung thông tin nghiệm thu vào US trước khi đóng.",
        }]
        block = MessageTemplates._format_bad_tasks(bad)
        text = "\n".join(block)
        assert "US Done thiếu evidence" in text
        assert "US Done X" in text

    def test_bad_tasks_render_url_link(self):
        bad = [{
            "title": "Task Y", "assignee": "Dev B", "kind": "overdue",
            "url": "https://pm/op_pm/Issue/Detail/abc",
            "reason": "Trễ deadline 2 ngày", "insight": "Đẩy nhanh.",
        }]
        text = "\n".join(MessageTemplates._format_bad_tasks(bad))
        assert "<https://pm/op_pm/Issue/Detail/abc|Task Y>" in text

    def test_bad_tasks_no_url_fallback_code(self):
        bad = [{
            "title": "Task Z", "assignee": "Dev C", "kind": "overdue",
            "reason": "Trễ", "insight": "x",
        }]
        text = "\n".join(MessageTemplates._format_bad_tasks(bad))
        assert "`Task Z`" in text
