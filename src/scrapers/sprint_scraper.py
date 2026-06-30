"""
Sprint Scraper - auto-detect sprint hiện tại và tiến độ.

POST /op_pm/Sprint (DataTables) → danh sách sprint theo team prefix.
POST /op_pm/UserStory?sId=<sprint> → danh sách User Story của sprint.
POST /op_pm/Issue?uStory=<US id>   → task con của từng User Story.

Lưu ý: /op_pm/Issue KHÔNG lọc theo sIds[]/sprintId (server bỏ qua → quét
toàn bộ DB ~100k issue → treo). Phải lọc qua uStory của từng US.
"""
import math
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from loguru import logger

from config import get_config
from src.utils.schedule_utils import today_vn
from src.utils.sprint_snapshot import find_aging_tasks, save_snapshot
from .base_scraper import BaseScraper, ScrapingError


class SprintScraper(BaseScraper):

    FETCH_LENGTH = 500
    ISSUE_TIMEOUT = 30
    US_TIMEOUT = 30
    ISSUE_PER_STORY = 200

    # Status enum của op_pm (suy ra từ dữ liệu thực tế + check status===1/2/8 trong JS):
    #   1 = New/Open (chưa làm), 2 = In Progress, 8 = Done/Closed, 16 = Cancel/Reject.
    # Team thường chỉ để percentDone 0% hoặc 100% nên phải dựa vào status để bắt "đang làm".
    STATUS_DONE = {8}
    STATUS_IN_PROGRESS = {2}
    STATUS_CANCELLED = {16}

    def __init__(self):
        super().__init__()
        cfg = get_config()
        self.sprint_prefix = cfg.internal.sprint_name_prefix
        self.sprint_list_url = cfg.internal.sprint_list_url
        self.wip_limit = cfg.internal.wip_limit_per_person
        self.wip_aging_days = cfg.internal.wip_aging_days
        self.team = self.load_team()
        self._uid_to_name = {m.get("uid", ""): m["name"] for m in self.team if m.get("uid")}

    def get_missing_users(self, target_date: Optional[date] = None) -> List[Dict]:
        """SprintScraper không dùng interface missing users."""
        return []

    def resolve_current_sprint(self, reference: Optional[date] = None) -> Dict[str, Any]:
        """Tự bắt sprint hiện tại theo SPRINT_NAME_PREFIX + startDate mới nhất <= hôm nay."""
        if reference is None:
            reference = today_vn()

        if not self.sprint_prefix:
            raise ScrapingError(
                "SPRINT_NAME_PREFIX chưa cấu hình",
                step="missing_config",
                detail="Thiếu biến SPRINT_NAME_PREFIX trong .env",
            )

        if not self.ensure_logged_in():
            raise ScrapingError("Đăng nhập op_pm thất bại", step="login")

        list_url = self.sprint_list_url or f"{self.cfg.base_url.rstrip('/')}/Sprint?isNewSprint=true"
        api_url = f"{self.cfg.base_url.rstrip('/')}/Sprint"

        logger.info(f"[Sprint] Warmup: {list_url}")
        self.get(list_url)

        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json",
            "Referer": list_url,
        }
        post_data = [
            ("draw", "1"), ("start", "0"), ("length", "500"),
            ("search[value]", ""), ("search[regex]", "false"),
        ]
        resp = self.post(api_url, data=post_data, headers=headers)
        if resp is None or resp.status_code != 200:
            raise ScrapingError(
                "Không lấy được danh sách sprint",
                step="post_api",
                url=api_url,
                status_code=getattr(resp, "status_code", None),
            )

        try:
            data = resp.json()
        except Exception as e:
            raise ScrapingError("Parse JSON sprint thất bại", step="parse_json", detail=str(e)) from e

        candidates = []
        prefix = self.sprint_prefix.strip()
        for row in data.get("data", []):
            name = row.get("name") or ""
            if not name.startswith(prefix):
                continue
            start = self._parse_dt(row.get("startDate"))
            if start and start <= reference:
                candidates.append((start, row))

        if not candidates:
            raise ScrapingError(
                f"Không tìm thấy sprint prefix '{prefix}'",
                step="parse_json",
                detail=f"reference={reference}",
            )

        candidates.sort(key=lambda x: x[0], reverse=True)
        row = candidates[0][1]

        return {
            "sprint_id": row.get("id", ""),
            "name": row.get("name", ""),
            "start_date": self._parse_dt(row.get("startDate")),
            "due_date": self._parse_dt(row.get("dueDate")),
            "total_issues": int(row.get("totalIssues") or 0),
            "completed_issues": int(row.get("completedIssues") or 0),
            "total_points": float(row.get("totalPoints") or 0),
            "total_estimate_hours": float(row.get("totalEstimateHours") or 0),
            "total_spent_time": float(row.get("totalSpentTime") or 0),
            "percent_done": float(row.get("percentDone") or 0),
            "user_stories": int(row.get("userStories") or 0),
        }

    def _sprint_headers(self, sprint_id: str) -> Dict[str, str]:
        detail_url = f"{self.cfg.base_url.rstrip('/')}/Sprint/Detail?SId={sprint_id}"
        return {
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Referer": detail_url,
        }

    def fetch_user_stories(self, sprint_id: str) -> List[Dict[str, Any]]:
        """Lấy danh sách User Story của sprint qua POST /op_pm/UserStory?sId=.

        Đây là endpoint mà bảng Sprint Detail dùng — lọc đúng sprint, trả nhanh.
        """
        if not sprint_id:
            return []

        api_url = f"{self.cfg.base_url.rstrip('/')}/UserStory"
        post_data = [
            ("draw", "1"), ("start", "0"), ("length", str(self.FETCH_LENGTH)),
            ("search[value]", ""), ("search[regex]", "false"),
            ("sId", sprint_id),
        ]
        try:
            resp = self.session.post(
                api_url, data=post_data, headers=self._sprint_headers(sprint_id),
                timeout=self.US_TIMEOUT, verify=False,
            )
            if resp.status_code != 200 or "json" not in resp.headers.get("Content-Type", "").lower():
                logger.warning(f"[Sprint] UserStory API failed: {resp.status_code}")
                return []
            return resp.json().get("data", []) or []
        except Exception as e:
            logger.warning(f"[Sprint] UserStory fetch error: {e}")
            return []

    def _fetch_issues_by_story(self, story_id: str, headers: Dict[str, str]) -> List[Dict[str, Any]]:
        """Lấy issue (task) thuộc 1 User Story qua POST /op_pm/Issue?uStory=.

        Param `uStory` là cách bảng SubIssue lọc — nhanh & đúng, khác hẳn
        `sIds[]`/`sprintId` (bị bỏ qua → server quét toàn bộ DB → treo).
        """
        if not story_id:
            return []
        api_url = f"{self.cfg.base_url.rstrip('/')}/Issue"
        post_data = [
            ("draw", "1"), ("start", "0"), ("length", str(self.ISSUE_PER_STORY)),
            ("search[value]", ""), ("search[regex]", "false"),
            ("uStory", story_id),
        ]
        try:
            resp = self.session.post(
                api_url, data=post_data, headers=headers,
                timeout=self.ISSUE_TIMEOUT, verify=False,
            )
            if resp.status_code != 200 or "json" not in resp.headers.get("Content-Type", "").lower():
                logger.warning(f"[Sprint] Issue(uStory) failed: {resp.status_code} us={story_id[:8]}")
                return []
            return resp.json().get("data", []) or []
        except Exception as e:
            logger.warning(f"[Sprint] Issue(uStory) error us={story_id[:8]}: {e}")
            return []

    def _map_issue(self, rec: Dict[str, Any], story: Dict[str, Any], sprint_id: str) -> Dict[str, Any]:
        assign_uid = rec.get("assignToUserId") or ""
        return {
            "id": rec.get("id", ""),
            "title": rec.get("title", ""),
            "estimate": float(rec.get("estimateHours") or 0),
            "total_spent": float(rec.get("totalSpentTime") or 0),
            "percent_done": float(rec.get("percentDone") or 0),
            "status": rec.get("status"),
            "due_date": rec.get("dueDate"),
            "complete_date": rec.get("completeDate"),
            "assign_to_uid": assign_uid,
            "assignee_name": self._uid_to_name.get(assign_uid, ""),
            "notes": rec.get("notes") or rec.get("detail") or "",
            "user_story_id": story.get("id", ""),
            "user_story": story.get("name", ""),
            "project": (story.get("project") or {}).get("name", "") if isinstance(story.get("project"), dict) else "",
            "sprint_id": sprint_id,
        }

    def fetch_sprint_tasks(
        self,
        sprint_id: str,
        stories: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Lấy toàn bộ task của sprint = duyệt từng User Story rồi gộp issue con.

        Best-effort: bỏ qua US lỗi, không raise. Nhanh (~vài giây/sprint).
        Có thể truyền sẵn `stories` (đã fetch) để tránh gọi UserStory 2 lần.
        """
        if not sprint_id:
            return []

        if stories is None:
            stories = self.fetch_user_stories(sprint_id)
        if not stories:
            logger.warning(f"[Sprint] No user stories for sprint {sprint_id[:8]}")
            return []

        headers = self._sprint_headers(sprint_id)
        tasks: List[Dict[str, Any]] = []
        for story in stories:
            story_id = story.get("id")
            if not story_id:
                continue
            for rec in self._fetch_issues_by_story(story_id, headers):
                tasks.append(self._map_issue(rec, story, sprint_id))

        logger.info(
            f"[Sprint] Fetched {len(tasks)} tasks / {len(stories)} US "
            f"for sprint {sprint_id[:8]}..."
        )
        return tasks

    @classmethod
    def _is_done(cls, task: Dict[str, Any]) -> bool:
        st = task.get("status")
        if st in cls.STATUS_DONE:
            return True
        if st in cls.STATUS_IN_PROGRESS or st in cls.STATUS_CANCELLED:
            return False
        return float(task.get("percent_done") or 0) >= 100

    @classmethod
    def _is_in_progress(cls, task: Dict[str, Any]) -> bool:
        st = task.get("status")
        if st in cls.STATUS_CANCELLED or cls._is_done(task):
            return False
        if st in cls.STATUS_IN_PROGRESS:
            return True
        pct = float(task.get("percent_done") or 0)
        return 0 < pct < 100

    @classmethod
    def _is_us_done(cls, story: Dict[str, Any]) -> bool:
        """US coi là Done khi status = Done/Closed (status=8)."""
        return story.get("status") in cls.STATUS_DONE

    @staticmethod
    def _is_blank_html(value: Any) -> bool:
        """True nếu nội dung HTML rỗng (chỉ tag/khoảng trắng/&nbsp;)."""
        if value is None:
            return True
        text = re.sub(r"<[^>]+>", "", str(value))
        text = text.replace("\xa0", "").replace("&nbsp;", "").strip()
        return not text

    def _issue_url(self, issue_id: str) -> str:
        """URL mở chi tiết 1 task/issue trên op_pm."""
        if not issue_id:
            return ""
        return f"{self.cfg.base_url.rstrip('/')}/Issue/Detail/{issue_id}"

    def _us_url(self, story_id: str) -> str:
        """URL mở nhanh 1 User Story trên op_pm."""
        if not story_id:
            return ""
        return f"{self.cfg.base_url.rstrip('/')}/UserStory/QuickView/{story_id}"

    def build_sprint_progress(
        self,
        sprint_row: Dict[str, Any],
        tasks: Optional[List[Dict[str, Any]]] = None,
        days_remaining: int = 0,
        days_total: int = 14,
        review_in_days: Optional[int] = None,
        stories: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Tổng hợp tiến độ sprint + burndown + WIP flags."""
        if tasks is None:
            tasks = []
        if stories is None:
            stories = []

        total = sprint_row.get("total_issues") or len(tasks) or 0
        done = sprint_row.get("completed_issues") or sum(
            1 for t in tasks if self._is_done(t)
        )
        today = today_vn()

        if days_total <= 0:
            days_total = 14
        elapsed = max(0, days_total - days_remaining)
        ideal_done_pct = (elapsed / days_total * 100) if days_total else 0
        actual_pct = (done / total * 100) if total else float(sprint_row.get("percent_done") or 0)

        if actual_pct >= ideal_done_pct + 5:
            burn_status = "ahead"
        elif actual_pct >= ideal_done_pct - 5:
            burn_status = "on_track"
        else:
            burn_status = "behind"

        needed_per_day = 0
        if days_remaining > 0 and total > done:
            needed_per_day = math.ceil((total - done) / days_remaining)

        overdue = []
        no_estimate = []
        bad_tasks: List[Dict[str, Any]] = []
        in_progress_by_member: Dict[str, int] = {}

        for t in tasks:
            est = float(t.get("estimate") or 0)
            spent = float(t.get("total_spent") or 0)
            due = self._parse_dt(t.get("due_date"))
            complete = t.get("complete_date")
            name = t.get("assignee_name") or "Unknown"
            title = t.get("title", "")
            url = self._issue_url(t.get("id", ""))
            done_t = self._is_done(t)
            cancelled = t.get("status") in self.STATUS_CANCELLED

            if not cancelled and est <= 0 and not done_t:
                no_estimate.append({"title": title, "assignee": name})
                bad_tasks.append({
                    "title": title, "assignee": name, "kind": "no_estimate", "url": url,
                    "reason": "Chưa có estimate",
                    "insight": "Làm việc với Tech Lead để bổ sung estimate.",
                })
            elif est > 0 and spent > est:
                over = round(spent - est, 1)
                no_estimate.append({
                    "title": title, "assignee": name, "over_estimate": over,
                })
                bad_tasks.append({
                    "title": title, "assignee": name, "kind": "over_estimate", "url": url,
                    "reason": f"Vượt estimate {spent}h/{est}h (+{over}h)",
                    "insight": "Làm việc với Tech Lead để estimate lại.",
                })

            if due and due < today and not done_t and not complete and not cancelled:
                days_late = (today - due).days
                overdue.append({"title": title, "assignee": name, "due_date": due.isoformat()})
                bad_tasks.append({
                    "title": title, "assignee": name, "kind": "overdue", "url": url,
                    "reason": f"Trễ deadline {days_late} ngày (hạn {due.strftime('%d/%m')})",
                    "insight": "Cập nhật tiến độ / đẩy nhanh hoặc dời hạn với PM.",
                })

            if self._is_in_progress(t):
                in_progress_by_member[name] = in_progress_by_member.get(name, 0) + 1

        # Evidence/DoD: CHỈ check ở cấp User Story và CHỈ khi US đã Done (status=8).
        us_no_evidence: List[Dict[str, Any]] = []
        for us in stories:
            if not self._is_us_done(us):
                continue
            if self._is_blank_html(us.get("additionalInfo")):
                us_name = us.get("name", "")
                us_no_evidence.append({"title": us_name})
                bad_tasks.append({
                    "title": us_name, "assignee": "", "kind": "us_no_evidence",
                    "url": self._us_url(us.get("id", "")),
                    "reason": "US Done nhưng thiếu evidence (additionalInfo trống)",
                    "insight": "Bổ sung thông tin nghiệm thu vào US trước khi đóng.",
                })

        wip_overloaded = [
            {"name": n, "in_progress": c}
            for n, c in in_progress_by_member.items()
            if c > self.wip_limit
        ]

        aging = find_aging_tasks(tasks, self.wip_aging_days)
        if tasks:
            save_snapshot(tasks, today)

        by_member: Dict[str, Dict[str, int]] = {}
        for t in tasks:
            n = t.get("assignee_name") or "Unknown"
            by_member.setdefault(n, {"tasks": 0, "done": 0, "in_progress": 0, "overdue": 0})
            by_member[n]["tasks"] += 1
            done_t = self._is_done(t)
            if done_t:
                by_member[n]["done"] += 1
            elif self._is_in_progress(t):
                by_member[n]["in_progress"] += 1
            due = self._parse_dt(t.get("due_date"))
            if due and due < today and not done_t:
                by_member[n]["overdue"] += 1

        return {
            "name": sprint_row.get("name", ""),
            "sprint_id": sprint_row.get("sprint_id", ""),
            "days_remaining": days_remaining,
            "days_total": days_total,
            "total_tasks": total,
            "done": done,
            "percent_done": round(actual_pct, 1),
            "total_points": sprint_row.get("total_points", 0),
            "total_estimate": sprint_row.get("total_estimate_hours", 0),
            "total_spent": sprint_row.get("total_spent_time", 0),
            "ideal_done_pct": round(ideal_done_pct, 1),
            "status": burn_status,
            "needed_per_day": needed_per_day,
            "overdue": overdue[:10],
            "no_estimate": no_estimate[:10],
            "wip_overloaded": wip_overloaded,
            "aging": aging[:10],
            "us_no_evidence": us_no_evidence[:10],
            "bad_tasks": bad_tasks[:100],
            "by_member": [{"name": k, **v} for k, v in by_member.items()],
            "review_in_days": review_in_days,
        }

    @staticmethod
    def _parse_dt(value: Any) -> Optional[date]:
        if not value:
            return None
        text = str(value).strip()
        if "T" in text:
            text = text.split("T")[0]
        for fmt in ("%Y-%m-%d", "%d/%b/%Y"):
            try:
                return datetime.strptime(text[:10], fmt).date()
            except ValueError:
                continue
        return None

    @staticmethod
    def parse_sprint_id_from_url(url: str) -> str:
        import re
        m = re.search(r"[?&]SId=([a-f0-9-]+)", url, re.I)
        return m.group(1) if m else ""
