"""Unit tests cho update Sprint Review HtmlDocument."""
from datetime import date
from unittest.mock import MagicMock, patch

from bs4 import BeautifulSoup

from src.sprint.review_doc_updater import (
    GoalItem,
    SprintInfoMetrics,
    goals_from_high_priority_stories,
    build_goal_list_html_from_goals,
    build_demo_rows,
    build_demo_scenario,
    build_demo_table_html,
    compute_metrics,
    fill_review_html,
    format_ratio_clean,
    manday_from_capacity_html,
    mark_sprint_goal_done_html,
    parse_planning_meta_numbers,
    parse_sprint_goal_items,
    sum_capacity_hours_from_html,
    sum_goal_planning_points,
)


PLANNING_GOAL_HTML = """
<figure class="table"><table>
<tr><td><strong>Tổng số thành viên</strong></td><td>1 Leader - 3 Dev - 5 QA</td></tr>
<tr><td><strong>Tổng số story point planning</strong></td><td>160 Points</td></tr>
<tr><td><strong>Sprint Goal</strong></td><td>
<ul>
<li><a href="https://example/op_pm/Project/Detail/aaaa1111-1111-1111-1111-111111111111">VietQRPay - iPortal</a>
<ul><li>Update to Success | Fail</li></ul></li>
<li><a href="https://example/op_pm/Project/Detail/bbbb2222-2222-2222-2222-222222222222">Visa Installment</a>
<ul><li>Done Canceling</li></ul></li>
<li>MTM usercase</li>
</ul>
</td></tr>
<tr><td><strong>Tổng số story point Sprint Goal planing</strong></td><td>130</td></tr>
<tr><td><strong>Tổng số Manday planing</strong></td><td>77</td></tr>
</table></figure>
<figure class="table"><table>
<tr><th>Member</th><th>07/07</th><th>08/07</th></tr>
<tr><td>A</td><td>8</td><td>8</td></tr>
<tr><td>B</td><td>8</td><td>4</td></tr>
</table></figure>
"""

REVIEW_SKELETON = """
<p><strong>Sprint Infomation</strong></p>
<figure class="table"><table>
<tr><td><strong>Ngày bắt đầu</strong></td><td></td></tr>
<tr><td><strong>Ngày kết thúc</strong></td><td></td></tr>
<tr><td><strong>Tổng số thành viên</strong></td><td></td></tr>
<tr><td><strong>Tổng số story point planning</strong></td><td></td></tr>
<tr><td><strong>Tổng số story point actual (Velocity)</strong></td><td></td></tr>
<tr><td><strong>Tổng số story point Sprint Goal planing</strong></td><td></td></tr>
<tr><td><strong>Tổng số story point Sprint Goal actual</strong></td><td></td></tr>
<tr><td><strong>Tổng số Manday planing</strong></td><td></td></tr>
<tr><td><strong>Tổng số Manday actual</strong></td><td></td></tr>
<tr><td><strong>Tổng số Bugs phát sinh trong Sprint</strong></td><td></td></tr>
<tr><td><strong>Productivity (Velocity/Total MD actual)</strong></td><td></td></tr>
<tr><td><strong>Defect Rate (Number of Bug in Sprint/ Total MD actual)</strong></td><td></td></tr>
</table></figure>
<p><strong>Demo Result</strong></p>
<p>&nbsp;</p>
<p><strong>Remark:</strong> note</p>
<p><strong>Sprint Goal:</strong></p>
<p>&nbsp;</p>
"""


def _story(sid, name, points, project_id, project_name, status=8, priority=3):
    return {
        "id": sid,
        "name": name,
        "storyPoint": points,
        "status": status,
        "priority": priority,
        "projectId": project_id,
        "project": {"id": project_id, "name": project_name},
    }


def test_parse_sprint_goal_items():
    items = parse_sprint_goal_items(PLANNING_GOAL_HTML)
    assert len(items) == 3
    assert items[0].name == "VietQRPay - iPortal"
    assert items[0].project_id == "aaaa1111-1111-1111-1111-111111111111"
    assert items[0].sub_texts == ["Update to Success | Fail"]
    assert items[2].name == "MTM usercase"
    assert items[2].project_id == ""


def test_parse_sprint_goal_issue_pid_query():
    """Goal link dạng /Issue?PId=... cũng phải lấy được project_id."""
    html = """
    <table><tr><td><strong>Sprint Goal</strong></td><td>
    <ul>
    <li><a href="https://10.36.36.63:8618/op_pm/Issue?PId=019dafa8-3bff-76ae-984f-63d37cc8334a">Installment Phase 2</a>
    <ul><li>hoàn thành và lên prod</li></ul></li>
    </ul>
    </td></tr></table>
    """
    items = parse_sprint_goal_items(html)
    assert len(items) == 1
    assert items[0].project_id == "019dafa8-3bff-76ae-984f-63d37cc8334a"
    assert "Installment" in items[0].name


def test_parse_planning_meta_numbers():
    meta = parse_planning_meta_numbers(PLANNING_GOAL_HTML)
    assert meta.sp_planning == 160
    assert meta.sp_goal_planning == 130
    assert meta.manday_planning == 77
    assert "Leader" in meta.team_summary


def test_parse_planning_nested_span_and_dates():
    html = """
    <table>
    <tr><td><strong>Ngày bắt đầu</strong></td><td>04-Aug-26</td></tr>
    <tr><td><strong>Ngày kết thúc</strong></td><td>14-Aug-26</td></tr>
    <tr><td><strong>Tổng số story point planning</strong></td><td>143 Points</td></tr>
    <tr><td><span><strong>Tổng số story point Sprint Goal planing</strong></span></td>
        <td><span>90</span></td></tr>
    </table>
    """
    meta = parse_planning_meta_numbers(html)
    assert meta.start_date == "04-Aug-26"
    assert meta.end_date == "14-Aug-26"
    assert meta.sp_planning == 143
    assert meta.sp_goal_planning == 90


def test_goal_planning_points_from_high_us_not_html_list():
    """Goal planning = Σ High US; HTML Goal list ignored."""
    stories = [
        _story("u1", "High A", 10, "p1", "Proj", status=8, priority=2),
        _story("u2", "High B", 5, "p2", "Other", status=1, priority=2),
        _story("u3", "Medium", 20, "p3", "X", status=8, priority=3),
    ]
    goals = goals_from_high_priority_stories(stories)
    assert sum_goal_planning_points(goals, stories) == 15
    html_goals = parse_sprint_goal_items(PLANNING_GOAL_HTML)
    assert sum_goal_planning_points(html_goals, stories) != 15
    assert {g.user_story_id for g in goals} == {"u1", "u2"}


def test_sum_goal_planning_points_includes_open_us():
    goals = [
        GoalItem(name="VietQRPay - iPortal", project_id="aaaa1111-1111-1111-1111-111111111111"),
    ]
    stories = [
        _story("u1", "done", 10, "aaaa1111-1111-1111-1111-111111111111", "VietQRPay - iPortal", 8),
        _story("u2", "open", 5, "aaaa1111-1111-1111-1111-111111111111", "VietQRPay - iPortal", 1),
        _story("u3", "other", 20, "bbbb2222-2222-2222-2222-222222222222", "Khác", 8),
    ]
    assert sum_goal_planning_points(goals, stories) == 15


def test_compute_metrics_no_us_fallback_for_planning():
    stories = [
        _story("u1", "US1", 10, "aaaa1111-1111-1111-1111-111111111111", "VietQRPay - iPortal", 8),
        _story("u2", "US2", 5, "bbbb2222-2222-2222-2222-222222222222", "Visa Installment", 8),
    ]
    m = compute_metrics(
        start=date(2026, 8, 2),
        end=date(2026, 8, 15),
        team_summary="x",
        stories=stories,
        tasks=[],
        goals=[],
        manday_planning=63.5,
        manday_actual=62.5,
        sp_planning=None,
        sp_goal_planning=None,
        planning_start="04-Aug-26",
        planning_end="14-Aug-26",
    )
    assert m.sp_planning == 0  # không Σ US (15)
    assert m.sp_goal_planning == 0
    assert m.start_date == "04-Aug-26"
    assert m.end_date == "14-Aug-26"


def test_sum_capacity_hours():
    hours = sum_capacity_hours_from_html(PLANNING_GOAL_HTML)
    assert hours == 28.0  # 8+8+8+4


def test_manday_from_capacity_days_not_logwork():
    """Manday = Σ capacity giờ / 8 → đơn vị ngày công."""
    assert manday_from_capacity_html(PLANNING_GOAL_HTML) == 3.5  # 28/8
    assert manday_from_capacity_html("") == 0.0


def test_manday_caps_saturday_at_4h():
    """Ô T7 ghi 8 bị cap về 4; nghỉ 0 vẫn giữ."""
    # 22/08/2026 = Saturday
    html = """
    <figure class="table"><table>
      <tr><th>Member</th><th>21/08</th><th>22/08</th><th>24/08</th></tr>
      <tr><td>A</td><td>8</td><td>8</td><td>8</td></tr>
      <tr><td>B</td><td>8</td><td>4</td><td>0</td></tr>
    </table></figure>
    """
    # A: 8+4+8=20; B: 8+4+0=12 → 32h / 8 = 4
    assert manday_from_capacity_html(html, year=2026) == 4.0


def test_mark_goal_done():
    html = mark_sprint_goal_done_html(PLANNING_GOAL_HTML)
    soup = BeautifulSoup(html, "html.parser")
    tops = soup.find_all("li", recursive=False) if soup.name == "ul" else soup.find("ul").find_all("li", recursive=False)
    texts = [li.get_text(" ", strip=True) for li in tops]
    assert all("=> done" in t for t in texts)
    assert "VietQRPay" in texts[0]


def test_build_demo_scenario():
    assert "xem báo cáo" in build_demo_scenario("User cần xem báo cáo để theo dõi").lower() or \
        build_demo_scenario("User cần xem báo cáo để theo dõi") == "xem báo cáo"
    assert "refund search" in build_demo_scenario("Update Refund Search thêm status").lower()


def test_compute_metrics_and_bugs():
    stories = [
        _story("u1", "US1", 10, "aaaa1111-1111-1111-1111-111111111111", "VietQRPay - iPortal", 8),
        _story("u2", "US2", 5, "bbbb2222-2222-2222-2222-222222222222", "Visa Installment", 1),
        _story("u3", "US3", 20, "cccc3333-3333-3333-3333-333333333333", "Other", 8),
    ]
    tasks = [
        {"issue_type": "Bug", "title": "x"},
        {"issue_type": "Task", "title": "y"},
        {"issue_type": "", "title": "BUG login failed"},
    ]
    goals = parse_sprint_goal_items(PLANNING_GOAL_HTML)
    meta = parse_planning_meta_numbers(PLANNING_GOAL_HTML)
    m = compute_metrics(
        start=date(2026, 7, 6),
        end=date(2026, 7, 17),
        team_summary="1 Leader - 3 Dev - 5 QA",
        stories=stories,
        tasks=tasks,
        goals=goals,
        manday_planning=meta.manday_planning or 0,
        manday_actual=3.5,
        sp_planning=meta.sp_planning,
        sp_goal_planning=meta.sp_goal_planning,
    )
    assert m.sp_planning == 160  # từ Planning, không Σ US (35)
    assert m.sp_actual == 30  # u1+u3 done
    assert m.sp_goal_planning == 130  # từ Planning
    assert m.sp_goal_actual == 10  # u1
    assert m.manday_planning == 77
    assert m.bugs == 2
    assert m.productivity == format_ratio_clean(30, 3.5)
    assert "2.00( 2/3.5)" == m.defect_rate or m.defect_rate.startswith("0.57")


def test_build_demo_rows_pass_fail_by_us_done():
    stories = [
        _story("u1", "Done US", 5, "p1", "ProjA", status=8, priority=2),
        _story("u2", "Open US", 3, "p1", "ProjA", status=1, priority=2),
    ]
    goals = goals_from_high_priority_stories(stories, base_url="https://ex/op_pm")
    rows = build_demo_rows(goals, stories, base_url="https://ex/op_pm")
    by_us = {r.us_name: r.result for r in rows}
    assert by_us["Done US"] == "pass"
    assert by_us["Open US"] == "fail"


def test_build_goal_list_html_marks_fail_when_not_done():
    stories = [
        _story("u1", "Done US", 5, "p1", "ProjA", status=8, priority=2),
        _story("u2", "Open US", 3, "p1", "ProjA", status=1, priority=2),
    ]
    goals = goals_from_high_priority_stories(stories, base_url="https://ex/op_pm")
    html = build_goal_list_html_from_goals(goals, stories, base_url="https://ex/op_pm")
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True).lower()
    assert "done us" in text and "=> done" in text or "=> pass" in text
    assert "open us" in text and "=> fail" in text


def test_build_demo_rows_pick_us():
    stories = [
        _story("u1", "Update Refund Search", 5, "aaaa1111-1111-1111-1111-111111111111", "VietQRPay - iPortal", 8),
        _story("u2", "Cancel ITA", 3, "bbbb2222-2222-2222-2222-222222222222", "Visa Installment", 1),
    ]
    goals = parse_sprint_goal_items(PLANNING_GOAL_HTML)
    rows = build_demo_rows(goals, stories, base_url="https://example/op_pm")
    assert len(rows) == 3
    assert rows[0].us_name == "Update Refund Search"
    assert rows[0].result == "pass"
    assert "Project/Detail/aaaa1111" in rows[0].project_url
    assert "UStory=u1" in rows[0].us_url
    assert rows[1].us_name == "Cancel ITA"
    assert rows[1].result == "fail"
    assert rows[2].result == "fail"  # MTM không có US
    html = build_demo_table_html(rows)
    assert '<a href="https://example/op_pm/Project/Detail/aaaa1111-1111-1111-1111-111111111111">' in html
    assert "UStory=u1" in html


def test_fill_review_html_patches_sections():
    metrics = SprintInfoMetrics(
        start_date="06-Jul-26",
        end_date="17-Jul-26",
        team_summary="1 Leader - 3 Dev",
        sp_planning=150,
        sp_actual=145,
        sp_goal_planning=100,
        sp_goal_actual=90,
        manday_planning=74.5,
        manday_actual=74,
        bugs=18,
        productivity="1.96( 145/74)",
        defect_rate="0.24( 18/74)",
    )
    rows = build_demo_rows(parse_sprint_goal_items(PLANNING_GOAL_HTML), [])
    goal_html = mark_sprint_goal_done_html(PLANNING_GOAL_HTML)
    out = fill_review_html(REVIEW_SKELETON, metrics, rows, goal_html)
    soup = BeautifulSoup(out, "html.parser")
    text = soup.get_text(" ", strip=True)
    assert "06-Jul-26" in text
    assert "145" in text
    assert "fail" in text.lower()
    assert "=> done" in text
    assert "Demo Result" in text
    assert "Sprint Goal" in text


def test_update_section_action_mode_edit():
    from src.scrapers.html_document_scraper import HtmlDocumentScraper, EMPTY_GUID

    scraper = HtmlDocumentScraper.__new__(HtmlDocumentScraper)
    scraper.base = "https://example/op_pm"
    scraper.ensure_logged_in = MagicMock(return_value=True)

    edit_html = f"""
    <form>
      <input name="__RequestVerificationToken" value="tok"/>
      <input name="HtmlSection.Id" value="sec-real-id"/>
      <input name="HtmlSection.Title" value="Sprint Review"/>
      <textarea name="HtmlSection.Brief"></textarea>
      <textarea name="HtmlSection.Reasons">Bot update</textarea>
      <input name="Ordinal" value="3"/>
      <input name="ActionMode" value="Edit"/>
    </form>
    """
    get_resp = MagicMock()
    get_resp.text = edit_html
    post_resp = MagicMock()
    post_resp.json.return_value = [{"status": 0, "data": "sec-real-id", "message": "ok"}]

    scraper.get = MagicMock(return_value=get_resp)
    scraper.post = MagicMock(return_value=post_resp)

    result = HtmlDocumentScraper.update_section(
        scraper,
        "sec-real-id",
        "nav-id",
        "<p>new</p>",
    )
    assert result.ok
    assert scraper.post.called
    kwargs = scraper.post.call_args.kwargs
    payload = kwargs.get("data")
    assert payload["ActionMode"] == "Edit"
    assert payload["HtmlSection.Id"] == "sec-real-id"
    assert payload["HtmlSection.Id"] != EMPTY_GUID
    assert payload["HtmlSection.Detail"] == "<p>new</p>"
    assert payload["HtmlSection.Reasons"]


def test_resolve_sprint_meta_skips_stale_op_pm_id():
    from src.sprint.manager import Sprint
    from src.sprint.review_doc_updater import _resolve_sprint_meta

    current = Sprint.from_dict({
        "name": "Sprint 26",
        "start_date": "2026-08-16",
        "end_date": "2026-08-29",
        "sprint_id": "sid-25",
        "op_pm_name": "iPortal - MA Sprint 25",
        "sprint_detail_url": "https://example/Sprint/Detail?SId=sid-25",
    })
    hist = Sprint.from_dict({
        "name": "Sprint 26",
        "start_date": "2026-08-16",
        "end_date": "2026-08-29",
        "sprint_id": "sid-26",
        "op_pm_name": "iPortal - MA Sprint 26",
    })
    mgr = MagicMock()
    mgr.get_sprint_history.return_value = [hist]
    meta = _resolve_sprint_meta(mgr, current, "Sprint 26")
    assert meta["sprint_id"] == "sid-26"


def test_goals_from_high_priority_filters_and_excludes_hold_cancelled():
    stories = [
        _story("h1", "High done", 5, "p1", "Proj", status=8, priority=2),
        _story("h2", "High open", 3, "p1", "Proj", status=1, priority="2"),
        _story("m1", "Medium", 9, "p1", "Proj", status=8, priority=3),
        _story("c1", "High cancelled", 4, "p1", "Proj", status=16, priority=2),
        _story("hold1", "High hold", 2, "p1", "Proj", status=4, priority=2),
        _story("hi", "Highest", 7, "p1", "Proj", status=8, priority=1),
    ]
    goals = goals_from_high_priority_stories(stories, base_url="https://example/op_pm")
    ids = [g.user_story_id for g in goals]
    assert ids == ["h1", "h2"]
    assert goals[0].name == "High done"
    assert goals[0].project_id == "p1"
    assert "h1" in goals[0].href or goals[0].href.endswith("h1")


def test_goals_from_high_priority_empty():
    assert goals_from_high_priority_stories([]) == []
    assert goals_from_high_priority_stories([
        _story("m1", "Medium", 1, "p1", "Proj", priority=3),
    ]) == []
