"""
Logwork Scraper - dùng DataTables POST API của op_pm.

API endpoint: POST https://10.36.36.63:8618/op_pm/Worklog
Response JSON: {"data": [{"logByUserId": "uuid", "spentTime": 7.5, ...}]}
"""
import json
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Any
from urllib.parse import urlparse

from loguru import logger

from src.utils.schedule_utils import WorkdayCalendar
from .base_scraper import BaseScraper, ScrapingError


class LogworkScraper(BaseScraper):

    COLUMNS = [
        {"data": "issue.title",             "orderable": "false"},
        {"data": "logByUser.item1",          "orderable": "false"},
        {"data": "logTime",                  "orderable": "true"},
        {"data": "activityTypeEnum.name",   "orderable": "false"},
        {"data": "spentTime",               "orderable": "false"},
        {"data": "notes",                   "orderable": "false"},
        {"data": "issue.issueTypeEnum.name","orderable": "true"},
        {"data": "id",                      "orderable": "false"},
    ]

    WEEKLY_FETCH_LENGTH = 2000

    STEP_LABELS = {
        "missing_config": "Thiếu cấu hình",
        "login": "Đăng nhập",
        "warmup": "Mở trang Worklog",
        "post_api": "POST API",
        "parse_json": "Parse JSON",
    }

    def __init__(self):
        super().__init__()
        self.worklog_url = self.cfg.worklog_url
        self.weekly_worklog_url = self.cfg.worklog_weekly_url or self.cfg.worklog_url
        self.api_url = self._build_api_url()
        self.min_hours = self.cfg.logwork_min_hours
        self.team = self.load_team()
        self._worklog_context: Dict[str, str] = {}

    def _build_api_url(self, worklog_url: Optional[str] = None) -> str:
        """Giữ path từ INTERNAL_WORKLOG_URL (VD: /op_pm/Worklog)."""
        url = worklog_url or self.cfg.worklog_url
        if url:
            parsed = urlparse(url)
            return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        return self.cfg.base_url.rstrip("/") + "/Worklog"

    def get_missing_users(self, target_date: Optional[date] = None) -> List[Dict]:
        result = self.fetch_logwork_data(target_date)
        return result.get("missing", [])

    def fetch_logwork_data(
        self,
        target_date: Optional[date] = None,
        min_hours: Optional[float] = None,
        capacity_map: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Lấy dữ liệu log work qua DataTables POST API."""
        if target_date is None:
            target_date = WorkdayCalendar.get_last_workday()

        threshold = min_hours if min_hours is not None else self.min_hours

        if not self.cfg.worklog_url:
            raise ScrapingError(
                "INTERNAL_WORKLOG_URL chưa được cấu hình",
                step="missing_config",
                detail="Thiếu biến môi trường INTERNAL_WORKLOG_URL trong .env",
            )

        if not self.ensure_logged_in():
            raise ScrapingError(
                "Đăng nhập op_pm thất bại",
                step="login",
                url=self.cfg.base_url,
                detail="Không thể xác thực với Identity Server",
            )

        last_error: Optional[ScrapingError] = None
        for auth_attempt in range(2):
            try:
                return self._fetch_logwork_data_once(target_date, threshold, capacity_map)
            except ScrapingError as e:
                last_error = e
                detail = (e.detail or "").lower()
                if auth_attempt == 0 and (
                    "signin-oidc" in detail
                    or (e.step == "parse_json" and "json" in str(e).lower())
                ):
                    logger.info("[Logwork] Response không hợp lệ, thử đăng nhập lại...")
                    if self._relogin():
                        continue
                raise

        if last_error:
            raise last_error
        raise ScrapingError("Không lấy được dữ liệu logwork", step="post_api")

    def fetch_logwork_week(
        self,
        week_start: date,
        week_end: date,
        workdays: Optional[List[date]] = None,
        capacity_map: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Lấy và phân tích log work cả tuần (review hàng tuần)."""
        if not self.weekly_worklog_url:
            raise ScrapingError(
                "INTERNAL_WORKLOG_WEEKLY_URL chưa được cấu hình",
                step="missing_config",
                detail="Thiếu biến môi trường INTERNAL_WORKLOG_WEEKLY_URL trong .env",
            )

        if workdays is None:
            workdays = [
                week_start + timedelta(n)
                for n in range((week_end - week_start).days + 1)
                if WorkdayCalendar.is_workday(week_start + timedelta(n))
            ]

        if not self.ensure_logged_in():
            raise ScrapingError(
                "Đăng nhập op_pm thất bại",
                step="login",
                url=self.cfg.base_url,
                detail="Không thể xác thực với Identity Server",
            )

        last_error: Optional[ScrapingError] = None
        for auth_attempt in range(2):
            try:
                return self._fetch_logwork_week_once(
                    week_start, week_end, workdays, capacity_map,
                )
            except ScrapingError as e:
                last_error = e
                detail = (e.detail or "").lower()
                if auth_attempt == 0 and (
                    "signin-oidc" in detail
                    or (e.step == "parse_json" and "json" in str(e).lower())
                ):
                    logger.info("[Logwork] Weekly fetch lỗi auth, thử đăng nhập lại...")
                    if self._relogin():
                        continue
                raise

        if last_error:
            raise last_error
        raise ScrapingError("Không lấy được dữ liệu logwork tuần", step="post_api")

    def _fetch_logwork_week_once(
        self,
        week_start: date,
        week_end: date,
        workdays: List[date],
        capacity_map: Optional[Any] = None,
    ) -> Dict[str, Any]:
        self._warmup_worklog_session(self.weekly_worklog_url)

        date_range = self._format_date_range(week_start, week_end)
        uid_list = [m.get("uid", "") for m in self.team if m.get("uid")]
        post_data = self._build_post_data(
            date_range,
            uid_list,
            self._worklog_context,
            length=self.WEEKLY_FETCH_LENGTH,
        )

        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Referer": self.weekly_worklog_url,
        }

        logger.info(f"[Logwork] POST weekly API: {self.api_url} | date={date_range}")

        data = self._post_logwork_json(post_data, headers)
        return self._parse_weekly_response(
            data, week_start, week_end, workdays, capacity_map,
        )

    def fetch_logwork_detail(
        self,
        target_date: Optional[date] = None,
        capacity_map: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Lấy chi tiết logwork theo task (cho insight cuối ngày)."""
        from src.utils.schedule_utils import today_vn

        if target_date is None:
            target_date = today_vn()

        if not self.cfg.worklog_url:
            raise ScrapingError(
                "INTERNAL_WORKLOG_URL chưa được cấu hình",
                step="missing_config",
            )

        if not self.ensure_logged_in():
            raise ScrapingError("Đăng nhập op_pm thất bại", step="login")

        self._warmup_worklog_session(self.cfg.worklog_url)
        date_range = self._format_date_range(target_date)
        uid_list = [m.get("uid", "") for m in self.team if m.get("uid")]
        post_data = self._build_post_data(
            date_range, uid_list, self._worklog_context, length=2000,
        )
        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json",
            "Referer": self.cfg.worklog_url,
        }
        data = self._post_logwork_json(post_data, headers)
        return self._parse_detail_response(data, target_date, capacity_map)

    def _parse_detail_response(
        self,
        data: dict,
        target_date: date,
        capacity_map: Optional[Any] = None,
    ) -> Dict[str, Any]:
        records = data.get("data", [])
        uid_tasks: Dict[str, List[Dict]] = {}
        uid_hours: Dict[str, float] = {}

        for record in records:
            uid = record.get("logByUserId", "")
            if not uid:
                continue
            hours = float(record.get("spentTime", 0) or 0)
            uid_hours[uid] = uid_hours.get(uid, 0.0) + hours

            issue = record.get("issue") or {}
            activity = record.get("activityTypeEnum") or {}
            activity_name = activity.get("name", "") if isinstance(activity, dict) else str(activity)

            task = {
                "title": issue.get("title") or record.get("projectName", ""),
                "project": record.get("projectName", ""),
                "spent_today": hours,
                "total_spent": float(issue.get("totalSpentTime") or 0),
                "estimate": float(issue.get("estimateHours") or 0),
                "percent_done": float(issue.get("percentDone") or 0),
                "status": issue.get("status"),
                "due_date": issue.get("dueDate"),
                "complete_date": issue.get("completeDate"),
                "start_date": issue.get("startDate"),
                "is_urgent": bool(issue.get("isUgent")),
                "activity": activity_name,
                "notes": record.get("notes") or "",
                "sprint_id": issue.get("sprintId") or "",
            }
            uid_tasks.setdefault(uid, []).append(task)

        members = []
        on_leave = []
        for member in self.team:
            uid = member.get("uid", "")
            name = member["name"]
            fallback = WorkdayCalendar.get_min_hours(target_date)
            required = fallback
            leave = False
            if capacity_map:
                if capacity_map.is_on_leave(name, target_date):
                    leave = True
                    on_leave.append({
                        "name": name,
                        "position": member.get("position", ""),
                        "label": "nghỉ",
                        "capacity": 0,
                    })
                else:
                    required = capacity_map.required_hours(name, target_date, fallback)

            members.append({
                "name": name,
                "uid": uid,
                "total_today": round(uid_hours.get(uid, 0.0), 1),
                "tasks": uid_tasks.get(uid, []),
                "required_hours": required,
                "on_leave": leave,
            })

        return {
            "date": target_date.strftime("%Y-%m-%d"),
            "members": members,
            "on_leave": on_leave,
        }

    def _fetch_logwork_data_once(
        self,
        target_date: date,
        threshold: float,
        capacity_map: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Một lần fetch logwork (warmup + POST + parse)."""
        self._warmup_worklog_session(self.cfg.worklog_url)

        date_range = self._format_date_range(target_date)
        uid_list = [m.get("uid", "") for m in self.team if m.get("uid")]
        post_data = self._build_post_data(date_range, uid_list, self._worklog_context)

        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Referer": self.cfg.worklog_url,
        }

        logger.info(f"[Logwork] POST API: {self.api_url} | date={date_range}")

        data = self._post_logwork_json(post_data, headers)
        return self._parse_api_response(data, target_date, threshold, capacity_map)

    def _post_logwork_json(self, post_data: list, headers: Dict[str, str]) -> dict:
        resp = self.post(self.api_url, data=post_data, headers=headers)
        if resp is None:
            raise ScrapingError(
                "POST API logwork thất bại (không nhận được response)",
                step="post_api",
                url=self.api_url,
                detail="Kết nối lỗi hoặc session hết hạn sau khi retry",
            )

        if resp.status_code != 200:
            raise ScrapingError(
                f"API trả HTTP {resp.status_code}",
                step="post_api",
                url=self.api_url,
                status_code=resp.status_code,
                detail=self._response_preview(resp.text),
            )

        content_type = resp.headers.get("Content-Type", "")
        if "json" not in content_type.lower():
            raise ScrapingError(
                "Response không phải JSON",
                step="parse_json",
                url=self.api_url,
                status_code=resp.status_code,
                detail=self._response_preview(resp.text),
            )

        try:
            return resp.json()
        except json.JSONDecodeError as e:
            raise ScrapingError(
                "Không parse được JSON từ API",
                step="parse_json",
                url=self.api_url,
                status_code=resp.status_code,
                detail=str(e) + " | " + self._response_preview(resp.text),
            ) from e

    def _warmup_worklog_session(self, worklog_url: Optional[str] = None) -> None:
        """GET trang Worklog để lấy cookie/context trước khi POST."""
        url = worklog_url or self.cfg.worklog_url
        logger.info(f"[Logwork] Warmup: {url}")
        resp = self.get(url)
        if resp is None:
            raise ScrapingError(
                "Không mở được trang Worklog",
                step="warmup",
                url=url,
                detail="GET thất bại hoặc bị redirect về login",
            )

        self._worklog_context = self._extract_worklog_context(resp.text)

    def _extract_worklog_context(self, html: str) -> Dict[str, str]:
        """Parse ws, pId, cId từ HTML trang Worklog."""
        context = {"ws": "", "pId": "", "cId": ""}
        soup = self.parse_html(html)

        for field in context:
            inp = soup.find("input", {"name": field})
            if inp and inp.get("value"):
                context[field] = inp.get("value", "")

        for field in context:
            if context[field]:
                continue
            match = re.search(rf'["\']?{field}["\']?\s*[:=]\s*["\']([^"\']+)["\']', html)
            if match:
                context[field] = match.group(1)

        if any(context.values()):
            logger.debug(f"[Logwork] Context từ trang: {context}")
        return context

    @staticmethod
    def _format_date_range(start: date, end: Optional[date] = None) -> str:
        if end is None:
            end = start
        start_str = start.strftime("%-d/%b/%Y")
        end_str = end.strftime("%-d/%b/%Y")
        return f"{start_str} - {end_str}"

    @staticmethod
    def _parse_log_time(value: Any) -> Optional[date]:
        if value is None or value == "":
            return None

        text = str(value).strip()
        if "T" in text:
            try:
                return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
            except ValueError:
                text = text.split("T")[0]

        for fmt in ("%Y-%m-%d", "%d/%b/%Y", "%d-%b-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(text[:10], fmt).date()
            except ValueError:
                continue
        return None

    def _build_post_data(
        self,
        date_range: str,
        uid_list: List[str],
        context: Optional[Dict[str, str]] = None,
        length: int = 500,
    ) -> list:
        ctx = context or {}
        params = [
            ("draw", "1"),
            ("start", "0"),
            ("length", str(length)),
            ("search[value]", ""),
            ("search[regex]", "false"),
            ("order[0][column]", "2"),
            ("order[0][dir]", "desc"),
            ("ws", ctx.get("ws", "")),
            ("pId", ctx.get("pId", "")),
            ("cId", ctx.get("cId", "")),
            ("issueId", ""),
            ("activityTypeExcluded", "false"),
            ("pTypeExcluded", "false"),
            ("custExcluded", "false"),
            ("partnerExcluded", "false"),
            ("drt", "0"),
            ("dateRange", date_range),
            ("groupBy", ""),
            ("includeRef", "true"),
        ]

        for i, col in enumerate(self.COLUMNS):
            params += [
                (f"columns[{i}][data]", col["data"]),
                (f"columns[{i}][name]", ""),
                (f"columns[{i}][searchable]", "true"),
                (f"columns[{i}][orderable]", col["orderable"]),
                (f"columns[{i}][search][value]", ""),
                (f"columns[{i}][search][regex]", "false"),
            ]

        for uid in uid_list:
            if uid:
                params.append(("uIds[]", uid))

        return params

    def _parse_weekly_response(
        self,
        data: dict,
        week_start: date,
        week_end: date,
        workdays: List[date],
        capacity_map: Optional[Any] = None,
    ) -> Dict[str, Any]:
        records = data.get("data", [])
        logger.info(f"[Logwork] Weekly: received {len(records)} records")

        uid_day_hours: Dict[str, Dict[str, float]] = {}
        workday_set = set(workdays)

        for record in records:
            uid = record.get("logByUserId", "")
            if not uid:
                continue
            log_date = self._parse_log_time(record.get("logTime"))
            if log_date is None or log_date not in workday_set:
                continue
            day_key = log_date.strftime("%Y-%m-%d")
            hours = float(record.get("spentTime", 0) or 0)
            uid_day_hours.setdefault(uid, {})
            uid_day_hours[uid][day_key] = uid_day_hours[uid].get(day_key, 0.0) + hours

        members = []
        fully_compliant = 0
        partial = 0
        total_missing_day_slots = 0

        for member in self.team:
            uid = member.get("uid", "")
            name = member["name"]
            position = member.get("position", "")
            day_entries = []
            missing_days = []
            total_hours = 0.0

            leave_days = []
            for wd in workdays:
                day_key = wd.strftime("%Y-%m-%d")
                fallback = WorkdayCalendar.get_min_hours(wd)
                required = fallback
                on_leave_day = False

                if capacity_map:
                    if capacity_map.is_on_leave(name, wd):
                        on_leave_day = True
                        required = 0.0
                    else:
                        required = capacity_map.required_hours(name, wd, fallback)

                hours = round(uid_day_hours.get(uid, {}).get(day_key, 0.0), 1)
                if on_leave_day:
                    ok = True
                    leave_days.append(day_key)
                else:
                    ok = hours >= required
                    total_hours += hours

                entry = {
                    "date": day_key,
                    "hours": hours,
                    "required": required,
                    "deficit": round(max(0.0, required - hours), 1) if not on_leave_day else 0,
                    "ok": ok,
                    "on_leave": on_leave_day,
                }
                day_entries.append(entry)
                if not ok and not on_leave_day:
                    missing_days.append(day_key)
                    total_missing_day_slots += 1

            if not missing_days:
                fully_compliant += 1
            elif missing_days:
                partial += 1

            members.append({
                "name": name,
                "position": position,
                "uid": uid,
                "days": day_entries,
                "missing_days": missing_days,
                "leave_days": leave_days,
                "total_hours": round(total_hours, 1),
            })

        week_label = (
            f"{week_start.strftime('%d/%m')} – {week_end.strftime('%d/%m/%Y')}"
        )

        return {
            "week_start": week_start.strftime("%Y-%m-%d"),
            "week_end": week_end.strftime("%Y-%m-%d"),
            "week_label": week_label,
            "workdays": [d.strftime("%Y-%m-%d") for d in workdays],
            "members": members,
            "summary": {
                "fully_compliant": fully_compliant,
                "partial": partial,
                "no_log_days": total_missing_day_slots,
                "team_size": len(self.team),
            },
        }

    def _parse_api_response(
        self,
        data: dict,
        target_date: date,
        min_hours: float,
        capacity_map: Optional[Any] = None,
    ) -> Dict[str, Any]:
        records = data.get("data", [])
        logger.info(f"[Logwork] Received {len(records)} records from API")

        uid_hours: Dict[str, float] = {}

        for record in records:
            uid = record.get("logByUserId", "")
            hours = float(record.get("spentTime", 0) or 0)
            if uid:
                uid_hours[uid] = uid_hours.get(uid, 0.0) + hours

        logger.debug(f"[Logwork] Hours by UID: {uid_hours}")

        logged = []
        missing = []
        on_leave = []

        for member in self.team:
            uid = member.get("uid", "")
            name = member["name"]
            position = member.get("position", "")
            hours = uid_hours.get(uid, 0.0) if uid else 0.0

            if capacity_map and capacity_map.is_on_leave(name, target_date):
                on_leave.append({
                    "name": name,
                    "position": position,
                    "label": "nghỉ",
                    "capacity": 0,
                })
                continue

            required = min_hours
            if capacity_map:
                required = capacity_map.required_hours(name, target_date, min_hours)

            entry = {
                "name": name,
                "position": position,
                "hours": round(hours, 1),
                "required": required,
            }

            if hours >= required:
                logged.append(entry)
            else:
                missing.append(entry)

        total = sum(uid_hours.values())
        logger.info(
            f"[Logwork] {len(logged)} passed, {len(missing)} missing, "
            f"{len(on_leave)} on leave "
            f"(date: {target_date})"
        )

        return {
            "logged": logged,
            "missing": missing,
            "on_leave": on_leave,
            "summary": {
                "date": target_date.strftime("%Y-%m-%d"),
                "total_hours": round(total, 1),
                "logged_count": len(logged),
                "missing_count": len(missing),
                "on_leave_count": len(on_leave),
                "min_hours": min_hours,
            },
        }
