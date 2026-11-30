"""
Tests cho Scrapers - dùng mock data, không cần trang web thực.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GOOGLE_CHAT_WEBHOOK_URL", "https://chat.googleapis.com/v1/spaces/test/messages?key=test")
os.environ.setdefault("INTERNAL_USERNAME", "testuser")
os.environ.setdefault("INTERNAL_PASSWORD", "testpass")
os.environ.setdefault("INTERNAL_WORKLOG_URL", "https://10.0.0.1:8618/op_pm/Worklog?fav=test")
os.environ.setdefault("INTERNAL_DAILY_PARENT_URL", "https://10.0.0.1:8618/op_pm/HtmlDocument/Detail/test-parent")

import pytest
from datetime import date
from unittest.mock import MagicMock

from src.scrapers.base_scraper import BaseScraper, ScrapingError
from src.scrapers.logwork_scraper import LogworkScraper
from src.scrapers.daily_scraper import DailyScraper


@pytest.fixture
def team_data():
    return [
        {"name": "Nguyen Van A", "position": "Developer", "uid": "uid-111"},
        {"name": "Tran Thi B",   "position": "QA",        "uid": "uid-222"},
        {"name": "Le Van C",     "position": "Tech Lead",  "uid": "uid-333"},
    ]


@pytest.fixture
def logwork(tmp_path, monkeypatch, team_data):
    team_file = tmp_path / "team.json"
    team_file.write_text(json.dumps(team_data, ensure_ascii=False))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("INTERNAL_WORKLOG_URL", "https://10.0.0.1:8618/op_pm/Worklog?fav=test")
    monkeypatch.setenv("INTERNAL_WORKLOG_WEEKLY_URL", "https://10.0.0.1:8618/op_pm/Worklog?Fav=weekly")
    from config import reload_config
    reload_config()
    return LogworkScraper()


@pytest.fixture
def daily(tmp_path, monkeypatch, team_data):
    team_file = tmp_path / "team.json"
    team_file.write_text(json.dumps(team_data, ensure_ascii=False))
    monkeypatch.chdir(tmp_path)
    return DailyScraper()


class TestBaseScraper:

    @pytest.fixture
    def scraper(self, logwork):
        return logwork

    def test_is_session_expired_login_url(self, scraper):
        resp = MagicMock()
        resp.url = "https://10.0.0.1:8611/account/login"
        resp.text = "<html></html>"
        assert scraper._is_session_expired(resp) is True

    def test_is_session_expired_signin_oidc_body(self, scraper):
        resp = MagicMock()
        resp.url = "https://10.0.0.1:8618/op_pm/Worklog"
        resp.text = (
            "<html><body><form method='post' "
            "action='https://10.0.0.1:8618/signin-oidc'>"
            "<input type='hidden' name='code' value='abc'/></form></body></html>"
        )
        assert scraper._is_session_expired(resp) is True

    def test_is_session_expired_valid_json(self, scraper):
        resp = MagicMock()
        resp.url = "https://10.0.0.1:8618/op_pm/Worklog"
        resp.text = '{"data": []}'
        assert scraper._is_session_expired(resp) is False


class TestLogworkScraper:

    def test_build_api_url_preserves_path(self, logwork):
        url = logwork._build_api_url("https://10.0.0.1:8618/op_pm/Worklog?fav=test")
        assert url == "https://10.0.0.1:8618/op_pm/Worklog"

    def test_parse_api_response_logged(self, logwork):
        api_data = {
            "data": [
                {"logByUserId": "uid-111", "spentTime": 8.0, "logByUser": {"item1": "User A"}},
                {"logByUserId": "uid-222", "spentTime": 7.5, "logByUser": {"item1": "User B"}},
                {"logByUserId": "uid-111", "spentTime": 1.0, "logByUser": {"item1": "User A"}},
            ]
        }
        result = logwork._parse_api_response(api_data, date.today(), 7.5)
        logged_names = [m["name"] for m in result["logged"]]
        missing_names = [m["name"] for m in result["missing"]]

        assert "Nguyen Van A" in logged_names
        assert "Tran Thi B" in logged_names
        assert "Le Van C" in missing_names

    def test_parse_api_response_hours_accumulated(self, logwork):
        api_data = {
            "data": [
                {"logByUserId": "uid-111", "spentTime": 4.0, "logByUser": {"item1": "User A"}},
                {"logByUserId": "uid-111", "spentTime": 4.0, "logByUser": {"item1": "User A"}},
            ]
        }
        result = logwork._parse_api_response(api_data, date.today(), 7.5)
        logged = {m["name"]: m["hours"] for m in result["logged"]}
        assert logged.get("Nguyen Van A") == 8.0

    def test_parse_api_response_missing_when_no_log(self, logwork):
        api_data = {"data": []}
        result = logwork._parse_api_response(api_data, date.today(), 7.5)
        assert len(result["missing"]) == len(logwork.team)
        assert len(result["logged"]) == 0

    def test_fetch_raises_on_html_response(self, logwork, monkeypatch):
        monkeypatch.setattr(logwork, "ensure_logged_in", lambda: True)
        monkeypatch.setattr(logwork, "_relogin", lambda: False)

        html_resp = MagicMock()
        html_resp.status_code = 200
        html_resp.headers = {"Content-Type": "text/html"}
        html_resp.text = (
            "<html><body><form action='signin-oidc'> failed"
        )
        monkeypatch.setattr(logwork, "_warmup_worklog_session", lambda *a, **k: None)
        monkeypatch.setattr(logwork, "post", lambda *a, **k: html_resp)

        with pytest.raises(ScrapingError) as exc:
            logwork.fetch_logwork_data(date(2026, 6, 9))

        assert exc.value.step == "parse_json"
        assert "JSON" in str(exc.value)

    def test_fetch_retries_after_oidc_html(self, logwork, monkeypatch):
        monkeypatch.setattr(logwork, "ensure_logged_in", lambda: True)

        oidc_resp = MagicMock()
        oidc_resp.status_code = 200
        oidc_resp.headers = {"Content-Type": "text/html"}
        oidc_resp.text = "<form action='signin-oidc'><input name='code'/></form>"

        json_resp = MagicMock()
        json_resp.status_code = 200
        json_resp.headers = {"Content-Type": "application/json"}
        json_resp.json = lambda: {
            "data": [{"logByUserId": "uid-111", "spentTime": 8.0}]
        }

        calls = {"post": 0, "relogin": 0}

        def fake_post(*args, **kwargs):
            calls["post"] += 1
            return oidc_resp if calls["post"] == 1 else json_resp

        def fake_relogin():
            calls["relogin"] += 1
            return True

        monkeypatch.setattr(logwork, "_warmup_worklog_session", lambda *a, **k: None)
        monkeypatch.setattr(logwork, "post", fake_post)
        monkeypatch.setattr(logwork, "_relogin", fake_relogin)

        result = logwork.fetch_logwork_data(date(2026, 6, 16))
        assert calls["relogin"] == 1
        assert calls["post"] == 2
        assert len(result["logged"]) >= 1

    def test_fetch_raises_when_worklog_url_missing(self, logwork, monkeypatch):
        logwork.cfg.worklog_url = ""
        with pytest.raises(ScrapingError) as exc:
            logwork.fetch_logwork_data(date(2026, 6, 9))
        assert exc.value.step == "missing_config"

    def test_build_post_data_contains_uids(self, logwork):
        params = logwork._build_post_data("21/May/2026 - 21/May/2026", ["uid-1", "uid-2"])
        param_names = [p[0] for p in params]
        param_values = [p[1] for p in params if p[0] == "uIds[]"]
        assert "uIds[]" in param_names
        assert "uid-1" in param_values
        assert "uid-2" in param_values

    def test_build_post_data_contains_date_range(self, logwork):
        date_range = "21/May/2026 - 21/May/2026"
        params = logwork._build_post_data(date_range, [])
        date_values = [p[1] for p in params if p[0] == "dateRange"]
        assert date_range in date_values

    def test_build_post_data_uses_context(self, logwork):
        ctx = {"ws": "ws-1", "pId": "pid-1", "cId": "cid-1"}
        params = dict(logwork._build_post_data("1/Jun/2026 - 1/Jun/2026", [], ctx))
        assert params["ws"] == "ws-1"
        assert params["pId"] == "pid-1"
        assert params["cId"] == "cid-1"

    def test_parse_weekly_response_groups_by_log_time(self, logwork):
        week_start = date(2026, 6, 9)
        week_end = date(2026, 6, 13)
        workdays = [date(2026, 6, d) for d in range(9, 14)]

        api_data = {
            "data": [
                {
                    "logByUserId": "uid-111",
                    "spentTime": 7.5,
                    "logTime": "2026-06-09T08:00:00",
                },
                {
                    "logByUserId": "uid-111",
                    "spentTime": 7.5,
                    "logTime": "2026-06-10T08:00:00",
                },
                {
                    "logByUserId": "uid-111",
                    "spentTime": 7.5,
                    "logTime": "2026-06-11T08:00:00",
                },
                {
                    "logByUserId": "uid-111",
                    "spentTime": 7.5,
                    "logTime": "2026-06-12T08:00:00",
                },
                {
                    "logByUserId": "uid-111",
                    "spentTime": 7.5,
                    "logTime": "2026-06-13T08:00:00",
                },
                {
                    "logByUserId": "uid-222",
                    "spentTime": 3.0,
                    "logTime": "2026-06-09",
                },
            ]
        }
        result = logwork._parse_weekly_response(
            api_data, week_start, week_end, workdays
        )

        assert result["week_label"].startswith("09/06")
        by_name = {m["name"]: m for m in result["members"]}
        assert by_name["Nguyen Van A"]["missing_days"] == []
        assert by_name["Tran Thi B"]["missing_days"] != []
        assert result["summary"]["fully_compliant"] == 1
        assert result["summary"]["partial"] == 2

    def test_parse_weekly_response_missing_all_days(self, logwork):
        week_start = date(2026, 6, 9)
        week_end = date(2026, 6, 13)
        workdays = [date(2026, 6, d) for d in range(9, 14)]
        result = logwork._parse_weekly_response(
            {"data": []}, week_start, week_end, workdays
        )
        assert result["summary"]["fully_compliant"] == 0
        assert result["summary"]["no_log_days"] == len(workdays) * len(logwork.team)

    def test_format_date_range_week(self, logwork):
        start = date(2026, 6, 9)
        end = date(2026, 6, 15)
        assert "Jun/2026" in logwork._format_date_range(start, end)
        assert " - " in logwork._format_date_range(start, end)

    def test_parse_detail_response_estimate_and_overdue(self, logwork):
        api_data = {
            "data": [{
                "logByUserId": "uid-111",
                "spentTime": 4.0,
                "projectName": "Proj",
                "notes": "done work",
                "activityTypeEnum": {"name": "Development"},
                "issue": {
                    "title": "Task Alpha",
                    "totalSpentTime": 12.0,
                    "estimateHours": 8.0,
                    "percentDone": 50,
                    "status": 4,
                    "dueDate": "2026-06-01",
                    "sprintId": "sprint-1",
                },
            }],
        }
        target = date(2026, 6, 27)
        result = logwork._parse_detail_response(api_data, target)
        assert result["members"][0]["total_today"] == 4.0
        task = result["members"][0]["tasks"][0]
        assert task["title"] == "Task Alpha"
        assert task["estimate"] == 8.0
        assert task["due_date"] == "2026-06-01"


class TestSprintScraper:
    def test_resolve_current_sprint_picks_latest_by_prefix(self, tmp_path, monkeypatch, team_data):
        import json
        from src.scrapers.sprint_scraper import SprintScraper

        team_file = tmp_path / "team.json"
        team_file.write_text(json.dumps(team_data, ensure_ascii=False))
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("SPRINT_NAME_PREFIX", "iPortal - MA Sprint")
        from config import reload_config
        reload_config()

        scraper = SprintScraper()
        scraper.sprint_prefix = "iPortal - MA Sprint"
        monkeypatch.setattr(scraper, "ensure_logged_in", lambda: True)
        monkeypatch.setattr(scraper, "get", lambda url: MagicMock(status_code=200))

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "data": [
                {"id": "old", "name": "iPortal - MA Sprint 20", "startDate": "2026-06-01"},
                {"id": "cur", "name": "iPortal - MA Sprint 22", "startDate": "2026-06-22"},
                {"id": "other", "name": "Other Team Sprint 5", "startDate": "2026-06-20"},
            ],
        }
        monkeypatch.setattr(scraper, "post", lambda *a, **k: mock_resp)

        row = scraper.resolve_current_sprint(date(2026, 6, 27))
        assert row["sprint_id"] == "cur"
        assert "22" in row["name"]

    def test_build_sprint_progress_burndown_behind(self, tmp_path, monkeypatch, team_data):
        import json
        from src.scrapers.sprint_scraper import SprintScraper

        team_file = tmp_path / "team.json"
        team_file.write_text(json.dumps(team_data, ensure_ascii=False))
        monkeypatch.chdir(tmp_path)
        scraper = SprintScraper()

        sprint_row = {
            "sprint_id": "s1",
            "name": "Sprint 22",
            "total_issues": 10,
            "completed_issues": 2,
            "percent_done": 20,
            "total_points": 50,
            "total_estimate_hours": 80,
            "total_spent_time": 30,
        }
        tasks = [
            {"title": "T1", "percent_done": 50, "assignee_name": "A", "due_date": "2026-06-01"},
            {"title": "T2", "percent_done": 0, "estimate": 0, "assignee_name": "B"},
        ]
        progress = scraper.build_sprint_progress(
            sprint_row, tasks, days_remaining=5, days_total=10, review_in_days=2,
        )
        assert progress["status"] in ("behind", "on_track", "ahead")
        assert progress["needed_per_day"] >= 1
        assert len(progress["overdue"]) >= 1
        assert len(progress["no_estimate"]) >= 1

    def test_us_evidence_only_when_done(self, tmp_path, monkeypatch, team_data):
        import json
        from src.scrapers.sprint_scraper import SprintScraper

        team_file = tmp_path / "team.json"
        team_file.write_text(json.dumps(team_data, ensure_ascii=False))
        monkeypatch.chdir(tmp_path)
        scraper = SprintScraper()

        sprint_row = {"sprint_id": "s1", "name": "Sprint 22", "total_issues": 3}
        stories = [
            # US Done, additionalInfo trống -> cảnh báo thiếu evidence
            {"id": "u1", "name": "US Done Trống", "status": 8, "additionalInfo": "<p>&nbsp;</p>"},
            # US Done, có additionalInfo -> KHÔNG cảnh báo
            {"id": "u2", "name": "US Done Đủ", "status": 8, "additionalInfo": "<p>Đã nghiệm thu</p>"},
            # US chưa Done, trống -> KHÔNG cảnh báo
            {"id": "u3", "name": "US Chưa Done", "status": 2, "additionalInfo": ""},
        ]
        progress = scraper.build_sprint_progress(
            sprint_row, tasks=[], days_remaining=5, days_total=10, stories=stories,
        )
        titles = [x["title"] for x in progress["us_no_evidence"]]
        assert titles == ["US Done Trống"]
        kinds = [b["kind"] for b in progress["bad_tasks"]]
        assert kinds.count("us_no_evidence") == 1

    def test_status_aware_done_in_progress(self, tmp_path, monkeypatch, team_data):
        import json
        from src.scrapers.sprint_scraper import SprintScraper

        team_file = tmp_path / "team.json"
        team_file.write_text(json.dumps(team_data, ensure_ascii=False))
        monkeypatch.chdir(tmp_path)
        scraper = SprintScraper()

        # Team để percent_done 0/100, phân biệt qua status
        tasks = [
            {"title": "Done task", "status": 8, "percent_done": 0, "assignee_name": "A"},
            {"title": "Doing task", "status": 2, "percent_done": 0, "assignee_name": "A"},
            {"title": "Cancelled", "status": 16, "percent_done": 0, "assignee_name": "A"},
        ]
        progress = scraper.build_sprint_progress(
            {"sprint_id": "s", "name": "S"}, tasks, days_remaining=5, days_total=10,
        )
        member_a = next(m for m in progress["by_member"] if m["name"] == "A")
        assert member_a["done"] == 1
        assert member_a["in_progress"] == 1


class TestCapacityScraper:
    CAPACITY_HTML = """
    <table>
      <tr><th>Member</th><th>23/06</th><th>24/06</th><th>27/06</th></tr>
      <tr><td>Kiều Hoàng Anh</td><td>8</td><td>8</td><td>4</td></tr>
      <tr><td>Phạm Chí Thành</td><td>8</td><td>8</td><td>0</td></tr>
    </table>
    """

    @pytest.fixture
    def cap_scraper(self, tmp_path, monkeypatch, team_data):
        import json
        team_file = tmp_path / "team.json"
        team_file.write_text(json.dumps([
            {"name": "Kiều Hoàng Anh", "uid": "u1"},
            {"name": "Phạm Chí Thành", "uid": "u2"},
        ], ensure_ascii=False))
        monkeypatch.chdir(tmp_path)
        from src.scrapers.capacity_scraper import CapacityScraper
        return CapacityScraper()

    def test_parse_capacity_table(self, cap_scraper):
        from src.scrapers.capacity_scraper import CapacityMap
        ref = date(2026, 6, 27)
        cmap = cap_scraper._parse_capacity_from_html(self.CAPACITY_HTML, ref)
        assert cmap is not None
        assert cmap.capacity("Kiều Hoàng Anh", date(2026, 6, 27)) == 4
        assert cmap.capacity("Phạm Chí Thành", date(2026, 6, 27)) == 0
        assert cmap.is_on_leave("Phạm Chí Thành", date(2026, 6, 27))
        assert cmap.required_hours("Kiều Hoàng Anh", date(2026, 6, 27), 7.5) == 3.75
        assert cmap.required_hours("Kiều Hoàng Anh", date(2026, 6, 23), 7.5) == 7.5

    def test_logwork_with_capacity_on_leave(self, logwork):
        from src.scrapers.capacity_scraper import CapacityMap
        team = [
            {"name": "Nguyen Van A", "uid": "uid-111"},
            {"name": "Tran Thi B", "uid": "uid-222"},
        ]
        data = {
            "Nguyen Van A": {"2026-06-27": 0},
            "Tran Thi B": {"2026-06-27": 4},
        }
        cmap = CapacityMap(data, team, 7.5)
        api_data = {
            "data": [
                {"logByUserId": "uid-111", "spentTime": 0},
                {"logByUserId": "uid-222", "spentTime": 4.0},
            ]
        }
        result = logwork._parse_api_response(
            api_data, date(2026, 6, 27), 7.5, cmap,
        )
        assert len(result["on_leave"]) == 1
        assert result["on_leave"][0]["name"] == "Nguyen Van A"
        assert len(result["logged"]) == 1
        assert result["logged"][0]["name"] == "Tran Thi B"

    def test_logwork_capacity_half_day_fail(self, logwork):
        from src.scrapers.capacity_scraper import CapacityMap
        team = [{"name": "Nguyen Van A", "uid": "uid-111"}]
        cmap = CapacityMap({"Nguyen Van A": {"2026-06-27": 4}}, team, 7.5)
        api_data = {"data": [{"logByUserId": "uid-111", "spentTime": 3.0}]}
        result = logwork._parse_api_response(
            api_data, date(2026, 6, 27), 7.5, cmap,
        )
        missing_a = [m for m in result["missing"] if m["name"] == "Nguyen Van A"]
        assert len(missing_a) == 1
        assert missing_a[0]["required"] == 3.75


class TestDailyScraper:

    def test_find_last_date_index(self, daily):
        html = "09-Jun-2026 sidebar 10-Jun-2026 content 10-Jun-2026 table"
        idx = daily._find_last_date_index(html, "10-Jun-2026")
        assert idx == html.rfind("10-Jun-2026")

    def test_try_parse_print_html_with_sample_table(self, daily):
        target = date(2026, 6, 10)
        html = """
        <div>Daily Meeting 2 - 10-Jun-2026</div>
        <table>
          <tr><th>Member</th><th>Hôm qua</th><th>Hôm nay</th></tr>
          <tr><td>Nguyen Van A</td><td>Done A</td><td>Plan A</td></tr>
          <tr><td>Tran Thi B</td><td></td><td></td></tr>
        </table>
        """
        result = daily._try_parse_print_html(html, target, "http://test/print")
        assert result is not None
        assert len(result["submitted"]) == 1
        assert len(result["missing"]) == 1
        assert result["submitted"][0]["name"] == "Nguyen Van A"

    def test_try_parse_print_html_returns_none_without_date(self, daily):
        result = daily._try_parse_print_html("<html></html>", date(2026, 6, 10), "http://test")
        assert result is None

    def test_fetch_raises_when_no_date_in_print(self, daily, monkeypatch):
        daily.PRINT_RETRY_COUNT = 1
        daily.PRINT_RETRY_DELAY_SEC = 0
        monkeypatch.setattr(daily, "ensure_logged_in", lambda: True)
        monkeypatch.setattr(daily, "_find_today_document", lambda d: None)

        mock_resp = type("R", (), {"url": "http://test/print", "text": "<html>no daily here</html>"})()
        monkeypatch.setattr(daily, "get", lambda url: mock_resp)

        with pytest.raises(ScrapingError) as exc:
            daily.fetch_daily_data(date(2026, 6, 10))
        assert exc.value.step == "print_export"

    def test_fetch_retries_then_succeeds(self, daily, monkeypatch):
        daily.PRINT_RETRY_COUNT = 2
        daily.PRINT_RETRY_DELAY_SEC = 0
        monkeypatch.setattr(daily, "ensure_logged_in", lambda: True)

        calls = {"n": 0}
        target = date(2026, 6, 10)
        good_html = f"""
        <div>10-Jun-2026</div>
        <table>
          <tr><th>Member</th><th>Hôm qua</th><th>Hôm nay</th></tr>
          <tr><td>Nguyen Van A</td><td>x</td><td>y</td></tr>
        </table>
        """

        def fake_get(url):
            calls["n"] += 1
            text = "" if calls["n"] == 1 else good_html
            return type("R", (), {"url": url, "text": text})()

        monkeypatch.setattr(daily, "get", fake_get)

        result = daily.fetch_daily_data(target)
        assert calls["n"] == 2
        assert len(result["submitted"]) == 1

    def test_fetch_raises_missing_config(self, daily, monkeypatch):
        daily.parent_url = ""
        with pytest.raises(ScrapingError) as exc:
            daily.fetch_daily_data(date(2026, 6, 10))
        assert exc.value.step == "missing_config"

    def test_get_member_info_exact_match(self, daily):
        info = daily._get_member_info("Nguyen Van A")
        assert info["name"] == "Nguyen Van A"
        assert info["position"] == "Developer"

    def test_get_member_info_not_found(self, daily):
        info = daily._get_member_info("Nguyen Unknown")
        assert info["name"] == "Nguyen Unknown"
        assert info["position"] == ""

    def test_date_format_pattern(self, daily):
        today = date(2026, 5, 22)
        target_str = today.strftime(daily.DATE_FORMAT)
        assert target_str == "22-May-2026"

        title = "Daily Meeting 7 - 21-May-2026"
        match = daily.DAILY_TITLE_PATTERN.search(title)
        assert match is not None
        assert match.group(1) == "21-May-2026"
