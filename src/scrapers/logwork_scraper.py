"""
Logwork Scraper - dùng DataTables POST API của op_pm.

API endpoint: POST https://10.36.36.63:8618/op_pm/Worklog
Response JSON: {"data": [{"logByUserId": "uuid", "spentTime": 7.5, ...}]}
"""
import json
import re
from datetime import date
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
        self.api_url = self._build_api_url()
        self.min_hours = self.cfg.logwork_min_hours
        self.team = self.load_team()
        self._worklog_context: Dict[str, str] = {}

    def _build_api_url(self) -> str:
        """Giữ path từ INTERNAL_WORKLOG_URL (VD: /op_pm/Worklog)."""
        if self.cfg.worklog_url:
            parsed = urlparse(self.cfg.worklog_url)
            return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        return self.cfg.base_url.rstrip("/") + "/Worklog"

    def get_missing_users(self, target_date: Optional[date] = None) -> List[Dict]:
        result = self.fetch_logwork_data(target_date)
        return result.get("missing", [])

    def fetch_logwork_data(
        self,
        target_date: Optional[date] = None,
        min_hours: Optional[float] = None,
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
                return self._fetch_logwork_data_once(target_date, threshold)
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

    def _fetch_logwork_data_once(
        self,
        target_date: date,
        threshold: float,
    ) -> Dict[str, Any]:
        """Một lần fetch logwork (warmup + POST + parse)."""
        self._warmup_worklog_session()

        date_range = self._format_date_range(target_date)
        uid_list = [m.get("uid", "") for m in self.team if m.get("uid")]
        post_data = self._build_post_data(date_range, uid_list, self._worklog_context)

        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Referer": self.cfg.worklog_url,
        }

        logger.info(f"[Logwork] POST API: {self.api_url} | date={date_range}")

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
            data = resp.json()
        except json.JSONDecodeError as e:
            raise ScrapingError(
                "Không parse được JSON từ API",
                step="parse_json",
                url=self.api_url,
                status_code=resp.status_code,
                detail=str(e) + " | " + self._response_preview(resp.text),
            ) from e

        return self._parse_api_response(data, target_date, threshold)

    def _warmup_worklog_session(self) -> None:
        """GET trang Worklog để lấy cookie/context trước khi POST."""
        logger.info(f"[Logwork] Warmup: {self.cfg.worklog_url}")
        resp = self.get(self.cfg.worklog_url)
        if resp is None:
            raise ScrapingError(
                "Không mở được trang Worklog",
                step="warmup",
                url=self.cfg.worklog_url,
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
    def _format_date_range(target_date: date) -> str:
        date_str = target_date.strftime("%-d/%b/%Y")
        return f"{date_str} - {date_str}"

    def _build_post_data(
        self,
        date_range: str,
        uid_list: List[str],
        context: Optional[Dict[str, str]] = None,
    ) -> list:
        ctx = context or {}
        params = [
            ("draw", "1"),
            ("start", "0"),
            ("length", "500"),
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

    def _parse_api_response(
        self,
        data: dict,
        target_date: date,
        min_hours: float,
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

        for member in self.team:
            uid = member.get("uid", "")
            name = member["name"]
            position = member.get("position", "")
            hours = uid_hours.get(uid, 0.0) if uid else 0.0
            entry = {"name": name, "position": position, "hours": round(hours, 1)}

            if hours >= min_hours:
                logged.append(entry)
            else:
                missing.append(entry)

        total = sum(uid_hours.values())
        logger.info(
            f"[Logwork] {len(logged)} passed, {len(missing)} missing "
            f"(threshold: {min_hours}h, date: {target_date})"
        )

        return {
            "logged": logged,
            "missing": missing,
            "summary": {
                "date": target_date.strftime("%Y-%m-%d"),
                "total_hours": round(total, 1),
                "logged_count": len(logged),
                "missing_count": len(missing),
                "min_hours": min_hours,
            },
        }
