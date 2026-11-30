"""
Tests cho sprint doc creator + html_document_scraper (mock, không gọi op_pm).
"""
import os
import sys
import json
from datetime import date
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault(
    "GOOGLE_CHAT_WEBHOOK_URL",
    "https://chat.googleapis.com/v1/spaces/test/messages?key=test",
)
os.environ.setdefault("INTERNAL_USERNAME", "testuser")
os.environ.setdefault("INTERNAL_PASSWORD", "testpass")
os.environ.setdefault(
    "INTERNAL_DAILY_PARENT_URL",
    "https://10.0.0.1:8618/op_pm/HtmlDocument/Detail/test-parent",
)

import pytest

from src.scrapers.html_document_scraper import (
    DocNavItem,
    HtmlDocumentScraper,
    classify_child_kind,
)
from src.utils.schedule_utils import get_workdays_in_range


def _nav(id, name, parent=None, section=None, ordinal=0):
    return DocNavItem(
        id=id,
        name=name,
        parent_id=parent,
        html_section_id=section,
        ordinal=ordinal,
        level=1 if parent is None else 2,
        nav_type=1 if parent is None else 2,
    )


FIXTURE_NAVS = [
    _nav("s21", "Sprint 21", ordinal=2),
    _nav("s22", "Sprint 22", ordinal=1),
    _nav("s23", "Sprint 23", ordinal=0),
    _nav("c1", "Sprint Planing 23", parent="s23", section="sec-plan", ordinal=1),
    _nav("c2", "Kế hoạch dự kiến", parent="s23", section="sec-plan-tbl", ordinal=2),
    _nav("c3", "Daily Meeting 1 - 07-Jul-2026", parent="s23", section="sec-d1", ordinal=3),
    _nav("c4", "Daily Meeting 2 - 08-Jul-2026", parent="s23", section="sec-d2", ordinal=4),
    _nav("c5", "Sprint Review", parent="s23", section="sec-rev", ordinal=5),
    _nav("c6", "Retrosepective", parent="s23", section="sec-retro", ordinal=6),
]


class TestFindLatestSprint:

    def test_latest_overall(self):
        latest = HtmlDocumentScraper.find_latest_sprint_section(FIXTURE_NAVS)
        assert latest is not None
        assert latest.name == "Sprint 23"

    def test_before_sprint_24(self):
        latest = HtmlDocumentScraper.find_latest_sprint_section(
            FIXTURE_NAVS, before_name="Sprint 24"
        )
        assert latest.name == "Sprint 23"

    def test_before_sprint_23(self):
        latest = HtmlDocumentScraper.find_latest_sprint_section(
            FIXTURE_NAVS, before_name="Sprint 23"
        )
        assert latest.name == "Sprint 22"

    def test_find_by_name(self):
        s = HtmlDocumentScraper.find_sprint_section(FIXTURE_NAVS, "Sprint 21")
        assert s.id == "s21"

    def test_list_children_order(self):
        s23 = HtmlDocumentScraper.find_sprint_section(FIXTURE_NAVS, "Sprint 23")
        children = HtmlDocumentScraper.list_child_sections(FIXTURE_NAVS, s23)
        assert [c.name for c in children][0] == "Sprint Planing 23"
        assert children[-1].name == "Retrosepective"


class TestClassifyAndBuildHtml:

    def test_classify(self):
        assert classify_child_kind(_nav("a", "Daily Meeting 1 - 01-Jan-2026")) == "daily"
        assert classify_child_kind(_nav("a", "Sprint Planing 23")) == "planning"
        assert classify_child_kind(_nav("a", "Sprint Review")) == "review"
        assert classify_child_kind(_nav("a", "Retrosepective")) == "retro"
        assert classify_child_kind(_nav("a", "Kế hoạch dự kiến")) == "plan_table"

    def test_extract_members_from_daily_html(self):
        html = """
        <figure class="table"><table>
          <tr><th>Member</th><th>Hôm qua</th><th>Hôm nay</th></tr>
          <tr><td>Nguyen Van A</td><td>x</td><td>y</td></tr>
          <tr><td>Tran Thi B</td><td></td><td></td></tr>
        </table></figure>
        """
        members = HtmlDocumentScraper.extract_members_from_html(html)
        assert members == ["Nguyen Van A", "Tran Thi B"]

    def test_build_daily_empty_content(self):
        html = HtmlDocumentScraper.build_daily_table_html(["A", "B"])
        assert "Member" in html
        assert "Có điều gì đang cản trở tôi không?" in html
        assert "Có việc adhoc nào cần phải làm không?" in html
        assert "Hôm qua tôi làm gì?" not in html
        assert "Hôm nay tôi sẽ làm gì?" not in html
        assert "A" in html and "B" in html
        # default blockers/adhoc = không
        assert html.count(">không<") == 4

    def test_build_capacity(self):
        days = [date(2026, 7, 20), date(2026, 7, 21), date(2026, 7, 25)]  # Mon, Tue, Sat
        html = HtmlDocumentScraper.build_capacity_table_html(["A"], days)
        assert "20/07" in html and "21/07" in html and "25/07" in html
        # Mon/Tue = 8, Sat = 4
        assert html.count(">8<") >= 2
        assert ">4<" in html

    def test_build_retro_skeleton(self):
        html = HtmlDocumentScraper.build_retro_skeleton_html()
        assert "Câu hỏi 1" in html
        assert "Câu hỏi 2" in html
        assert "Câu hỏi 3" in html
        assert "Hành động" in html
        assert "Đúng deadline" not in html

    def test_transform_review(self):
        sample = """
        <figure class="table"><table>
          <tr><td><strong>Ngày bắt đầu</strong></td><td>06-Jul-26</td></tr>
          <tr><td><strong>Ngày kết thúc</strong></td><td>17-Jul-26</td></tr>
          <tr><td><strong>Thành viên</strong></td><td>old</td></tr>
          <tr><td><strong>Tổng số story point planning</strong></td><td>150</td></tr>
          <tr><td><strong>Tổng số story point thực tế đạt được (Velocity)</strong></td><td>175</td></tr>
        </table></figure>
        <p><strong>Sprint Goal:</strong></p>
        <ul><li>Old goal</li></ul>
        """
        html = HtmlDocumentScraper.transform_review_html(
            sample,
            start=date(2026, 7, 19),
            end=date(2026, 8, 1),
            team_summary="6 Dev - 3 QA",
        )
        assert "19-Jul-26" in html
        assert "01-Aug-26" in html
        assert "150" not in html
        assert "175" not in html
        assert "Old goal" not in html
        assert "6 Dev - 3 QA" in html


class TestWorkdaysInRange:

    def test_two_weeks_with_saturday_rules(self, monkeypatch):
        monkeypatch.setenv("SATURDAY_OFF_WEEKS", "2,3")
        # Jul 20 (Mon) – Jul 26 (Sun) 2026; Sat Jul 25 is week 4 → workday
        days = get_workdays_in_range(date(2026, 7, 20), date(2026, 7, 26))
        assert date(2026, 7, 20) in days
        assert date(2026, 7, 25) in days  # Sat week 4
        assert date(2026, 7, 26) not in days  # Sun

    def test_empty_when_inverted(self):
        assert get_workdays_in_range(date(2026, 7, 25), date(2026, 7, 20)) == []


class TestDailyWorkdaysFromTuesday:

    def test_skips_first_workday(self):
        from src.sprint.doc_creator import _daily_workdays

        workdays = [
            date(2026, 7, 20),  # Mon T2 — skip
            date(2026, 7, 21),  # Tue T3
            date(2026, 7, 22),
        ]
        daily = _daily_workdays(workdays)
        assert daily[0] == date(2026, 7, 21)
        assert date(2026, 7, 20) not in daily

    def test_sprint24_range(self, monkeypatch):
        from src.sprint.doc_creator import _daily_workdays

        monkeypatch.setenv("SATURDAY_OFF_WEEKS", "2,3")
        workdays = get_workdays_in_range(date(2026, 7, 19), date(2026, 8, 1))
        daily = _daily_workdays(workdays, sprint_end=date(2026, 8, 1))
        assert daily[0] == date(2026, 7, 21)  # T3
        assert date(2026, 7, 20) not in daily
        # T7 cuối sprint (01-Aug) không daily / không capacity
        assert date(2026, 8, 1) not in daily
        # T7 giữa sprint vẫn giữ
        assert date(2026, 7, 25) in daily

    def test_keeps_mid_sprint_saturday(self, monkeypatch):
        from src.sprint.doc_creator import _daily_workdays

        monkeypatch.setenv("SATURDAY_OFF_WEEKS", "2,3")
        # End on Friday — mid Sat stays
        workdays = get_workdays_in_range(date(2026, 7, 20), date(2026, 7, 31))
        daily = _daily_workdays(workdays, sprint_end=date(2026, 7, 31))
        assert date(2026, 7, 25) in daily


class TestTransformPlanningHtml:

    SAMPLE = """
    <figure class="table"><table>
      <tr><td><strong>Start Date</strong></td><td>07-Jul-26</td></tr>
      <tr><td><strong>End Date</strong></td><td>17-Jul-26</td></tr>
      <tr><td><strong>Team member</strong></td><td>1 Leader - 3 Dev - 5 QA</td></tr>
      <tr><td><strong>Commited Point</strong></td><td>150 Points</td></tr>
    </table></figure>
    <p><strong>List selected User Story</strong></p>
    <figure class="table"><table>
      <tr><th>Member</th><th>07/07</th><th>08/07</th></tr>
      <tr><td>Old Person</td><td>8</td><td>8</td></tr>
    </table></figure>
    <p><strong>Selected User Story</strong></p>
    <figure class="image"><img src="https://example/x.png"></figure>
    <p><strong>Sprint Goal:</strong></p>
    <ul><li>Old goal item</li></ul>
    """

    def test_updates_dates_members_clears_goal_and_images(self):
        html = HtmlDocumentScraper.transform_planning_html(
            self.SAMPLE,
            start=date(2026, 7, 19),
            end=date(2026, 8, 1),
            members=["A", "B"],
            capacity_days=[date(2026, 7, 21), date(2026, 7, 22)],
            team_summary="6 Dev - 3 QA",
        )
        assert "19-Jul-26" in html
        assert "01-Aug-26" in html
        assert "07-Jul-26" not in html
        assert "6 Dev - 3 QA" in html
        assert "21/07" in html and "22/07" in html
        assert "A" in html and "B" in html
        assert "Old Person" not in html
        assert "<img" not in html.lower()
        assert "Old goal item" not in html
        assert "Sprint Goal" in html
        # 2 người × 2 ngày đầy đủ × 1.5 = 6 → round = 6
        assert "6 Points" in html
        assert "150 Points" not in html

    def test_vietnamese_labels_keep_goal_and_images(self):
        sample = """
        <figure class="table"><table>
          <tr><td><strong>Ngày bắt đầu</strong></td><td>04-Aug-26</td></tr>
          <tr><td><strong>Ngày kết thúc</strong></td><td>14-Aug-26</td></tr>
          <tr><td><strong>Tổng số thành viên</strong></td><td>1 Leader - 3 Dev - 3 QA</td></tr>
          <tr><td><strong>Tổng số story point planning</strong></td><td>143 Points</td></tr>
          <tr><td><strong>Tổng số story point Sprint Goal planing</strong></td><td>90 Points</td></tr>
          <tr><td><strong>Tổng số Manday planing</strong></td><td>63.5</td></tr>
        </table></figure>
        <p><strong>Sprint Goal:</strong></p>
        <ul><li>Keep this goal</li></ul>
        <figure class="image"><img src="https://example/keep.png"></figure>
        <figure class="table"><table>
          <tr><th>Member</th><th>04/08</th><th>05/08</th></tr>
          <tr><td>Old Person</td><td>8</td><td>8</td></tr>
        </table></figure>
        """
        html = HtmlDocumentScraper.transform_planning_html(
            sample,
            start=date(2026, 8, 16),
            end=date(2026, 8, 29),
            members=["A", "B"],
            capacity_days=[date(2026, 8, 18), date(2026, 8, 22)],
            team_summary="1 Leader - 4 Dev - 4 QA",
            keep_goal=True,
            keep_images=True,
            sp_goal_planning=12,
        )
        assert "16-Aug-26" in html
        assert "29-Aug-26" in html
        assert "04-Aug-26" not in html
        assert "14-Aug-26" not in html
        assert "1 Leader - 4 Dev - 4 QA" in html
        assert "90 Points" not in html
        assert ">12<" in html
        assert "143 Points" not in html
        assert "Keep this goal" in html
        assert "keep.png" in html
        assert "18/08" in html and "22/08" in html
        assert "Old Person" not in html
        assert "A" in html and "B" in html


    def test_clears_goal_list_keeps_selected_us_images(self):
        html = HtmlDocumentScraper.transform_planning_html(
            self.SAMPLE,
            start=date(2026, 7, 19),
            end=date(2026, 8, 1),
            members=["A"],
            capacity_days=[date(2026, 7, 21)],
            team_summary="6 Dev",
            keep_goal=False,
            keep_images=True,
            sp_goal_planning=8,
        )
        assert "Old goal item" not in html
        assert "example/x.png" in html
        assert ">8<" in html

    def test_committed_points_half_day(self):
        # 2 người × (1.5 + 1.5 + 0.8) = 2 × 3.8 = 7.6 → round 8
        pts = HtmlDocumentScraper.compute_committed_points(
            ["A", "B"],
            [date(2026, 7, 23), date(2026, 7, 24), date(2026, 7, 25)],
        )
        assert pts == 8
        assert HtmlDocumentScraper.points_for_day(date(2026, 7, 25)) == 0.8
        assert HtmlDocumentScraper.points_for_day(date(2026, 7, 24)) == 1.5


class TestDocCreatorIdempotent:

    def test_skip_when_already_created(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "data").mkdir()
        # Dates must bracket today_vn() or SprintManager advances sprint and idempotent check misses.
        sprint_data = {
            "name": "Sprint 33",
            "start_date": "2026-11-22",
            "end_date": "2026-12-05",
            "state": "active",
            "team_members": [],
            "events": [],
            "metrics": {},
            "sprint_doc_created_for": "Sprint 33",
            "sprint_doc_editor_url": "https://example/editor",
            "sprint_doc_template_used": "Sprint 32",
        }
        (tmp_path / "data" / "current_sprint.json").write_text(
            json.dumps(sprint_data), encoding="utf-8"
        )
        monkeypatch.setenv(
            "INTERNAL_DAILY_PARENT_URL",
            "https://10.0.0.1:8618/op_pm/HtmlDocument/Detail/test-parent",
        )
        from config import reload_config
        reload_config()

        from src.sprint.doc_creator import run_create_sprint_doc

        result = run_create_sprint_doc(reply_to="none")
        assert result.ok is True
        assert result.skipped is True
        assert result.editor_url == "https://example/editor"


class TestWebhookCreateSprintDoc:

    def test_help_mentions_command(self):
        from src.bot.webhook_server import _help_text
        assert "/create_sprint_doc" in _help_text()

    @patch("src.sprint.doc_creator.run_create_sprint_doc")
    def test_command_handler(self, mock_run):
        from src.sprint.doc_creator import SprintDocResult
        from src.bot.webhook_server import handle_pm_message

        mock_run.return_value = SprintDocResult(
            ok=True,
            sprint_name="Sprint 24",
            template_sprint="Sprint 23",
            editor_url="https://example/ed",
            sections_created=["Daily Meeting 1 - 20-Jul-2026"],
        )
        reply = handle_pm_message("/create_sprint_doc", "PM")
        assert "Sprint 24" in reply
        mock_run.assert_called_once()
        kwargs = mock_run.call_args.kwargs
        assert kwargs.get("template_sprint") == ""
        assert kwargs.get("force") is False

    @patch("src.sprint.doc_creator.run_create_sprint_doc")
    def test_natural_language(self, mock_run):
        from src.sprint.doc_creator import SprintDocResult
        from src.bot.webhook_server import handle_pm_message

        mock_run.return_value = SprintDocResult(
            ok=True,
            sprint_name="Sprint 24",
            template_sprint="Sprint 23",
            editor_url="https://x",
            skipped=True,
        )
        reply = handle_pm_message("tạo tài liệu sprint", "PM")
        assert "Sprint" in reply or "tài liệu" in reply.lower() or "sẵn" in reply
        mock_run.assert_called_once()

    def test_api_endpoint(self):
        from src.bot.webhook_server import app
        from src.sprint.doc_creator import SprintDocResult

        client = app.test_client()
        with patch("src.sprint.doc_creator.run_create_sprint_doc") as mock_run:
            mock_run.return_value = SprintDocResult(
                ok=True,
                sprint_name="Sprint 24",
                template_sprint="Sprint 23",
                editor_url="https://ed",
                sections_created=["a", "b"],
                nav_id="nav-1",
            )
            resp = client.post(
                "/api/create_sprint_doc",
                json={"template_sprint": "", "force": False, "reply_to": "none"},
            )
            assert resp.status_code == 200
            data = resp.get_json()
            assert data["ok"] is True
            assert data["sprint_name"] == "Sprint 24"
            assert data["template_sprint"] == "Sprint 23"


def test_goal_planning_points_uses_high_priority_us():
    from src.sprint.doc_creator import _goal_planning_points

    stories = [
        {
            "id": "u1",
            "name": "A",
            "storyPoint": 8,
            "status": 8,
            "priority": 2,
            "projectId": "p1",
            "project": {"id": "p1", "name": "P"},
        },
        {
            "id": "u2",
            "name": "B",
            "storyPoint": 4,
            "status": 1,
            "priority": 3,
            "projectId": "p1",
            "project": {"id": "p1", "name": "P"},
        },
    ]
    total = _goal_planning_points("", "Sprint 32", stories=stories)
    assert total == 8


def test_patch_team_summary_and_ensure_member():
    planning = """
    <table>
    <tr><td>Tổng số thành viên</td><td>1 Leader - 3 Dev - 3 QA</td></tr>
    </table>
    <table>
    <tr><th>Member</th><th>17/08</th><th>18/08</th></tr>
    <tr><td>Kiều Hoàng Anh</td><td>8</td><td>8</td></tr>
    </table>
    """
    html = HtmlDocumentScraper.patch_team_summary_html(
        planning, "1 Leader - 4 Dev - 3 QA"
    )
    html = HtmlDocumentScraper.ensure_member_in_tables(
        html, "Đỗ Xuân Anh", year=2026
    )
    assert "1 Leader - 4 Dev - 3 QA" in html
    assert "Đỗ Xuân Anh" in html
    # Không nhân đôi nếu gọi lại
    again = HtmlDocumentScraper.ensure_member_in_tables(
        html, "Đỗ Xuân Anh", year=2026
    )
    assert again.count("Đỗ Xuân Anh") == 1


def test_ensure_member_daily_row():
    daily = """
    <table>
    <tr><th>Member</th><th>Hôm qua tôi làm gì?</th><th>Hôm nay tôi sẽ làm gì?</th></tr>
    <tr><td>Kiều Hoàng Anh</td><td>a</td><td>b</td></tr>
    </table>
    """
    html = HtmlDocumentScraper.ensure_member_in_tables(
        daily, "Đỗ Xuân Anh", year=2026
    )
    assert "Đỗ Xuân Anh" in html
    assert "Kiều Hoàng Anh" in html
