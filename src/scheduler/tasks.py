"""
Scheduler - Tất cả tác vụ định kỳ chạy theo lịch VN.

Lịch:
  09:00 Thứ 2  → Review logwork tuần trước (group)
  09:00 Thứ 2  → Hỏi PM lịch Sprint Planning (DM)
  09:00 Thứ 5  → Hỏi PM lịch Sprint Review (DM)
  09:10 T2-T6  → Nhắc họp Daily (group)
  09:30 T2-T6  → Check log work hôm qua (group)
  10:15 T2-T6  → Check daily standup (group)
  16:00 T2-T6  → Kiểm tra nhắc chuẩn bị Sprint Review (group)
  17:30 T2-T6  → Nhắc log work cuối ngày (group)
"""
import traceback
from datetime import date, timedelta
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED
from loguru import logger

from config import get_config
from src.bot.google_chat import GoogleChatBot
from src.scrapers.logwork_scraper import LogworkScraper
from src.scrapers.daily_scraper import DailyScraper
from src.scrapers.sprint_scraper import SprintScraper
from src.scrapers.capacity_scraper import CapacityScraper, CapacityMap
from src.sprint.manager import SprintManager
from src.reminders.messages import MessageTemplates


class TaskScheduler:

    def __init__(self):
        self.cfg = get_config()
        self.tz = self.cfg.schedule.get_tz()
        self.bot = GoogleChatBot()
        self.logwork = LogworkScraper()
        self.daily = DailyScraper()
        self.sprint_manager = SprintManager()
        self.sprint_scraper = SprintScraper()
        self.capacity = CapacityScraper()
        self.scheduler = BackgroundScheduler(timezone=self.tz)
        self._logwork_tag_confirmed_date = None
        self._capacity_cache_date = None
        self._capacity_cache: Optional[CapacityMap] = None
        self.scheduler.add_listener(self._on_error, EVENT_JOB_ERROR)
        self._register_jobs()

    def start(self):
        self.scheduler.start()
        logger.info("[Scheduler] ✅ Đã khởi động")
        for job in self.scheduler.get_jobs():
            logger.info(f"  • {job.name} → next: {job.next_run_time}")

    def stop(self):
        self.scheduler.shutdown(wait=False)
        logger.info("[Scheduler] Đã dừng")

    # ------------------------------------------------------------------
    # Đăng ký jobs
    # ------------------------------------------------------------------

    def _register_jobs(self):
        s = self.cfg.schedule
        tz = self.tz
        wd = "mon-fri"

        plan_h, plan_m = s.parse_time(s.sprint_planning_ask_time)
        rev_h, rev_m = s.parse_time(s.sprint_review_ask_time)
        daily_h, daily_m = s.parse_time(s.daily_meeting_time)
        check_lw_h, check_lw_m = s.parse_time(s.logwork_check_time)
        check_d_h, check_d_m = s.parse_time(s.daily_check_time)
        lw_h, lw_m = s.parse_time(s.logwork_reminder_time)
        weekly_h, weekly_m = s.parse_time(s.weekly_logwork_review_time)
        tag_h, tag_m = s.parse_time(s.logwork_tag_missing_time)
        ins_h, ins_m = s.parse_time(s.logwork_insight_time)
        sat_tag_h, sat_tag_m = s.parse_time(s.saturday_tag_missing_time)
        sat_ins_h, sat_ins_m = s.parse_time(s.saturday_insight_time)
        tag_interval = s.logwork_tag_interval_min

        jobs = [
            # Thứ 2: review logwork tuần trước
            (self.task_weekly_logwork_review,
             CronTrigger(day_of_week="mon", hour=weekly_h, minute=weekly_m, timezone=tz),
             "Review logwork tuần"),

            # Thứ 2: hỏi PM lịch Sprint Planning
            (self.task_ask_sprint_planning,
             CronTrigger(day_of_week="mon", hour=plan_h, minute=plan_m, timezone=tz),
             "Hỏi PM lịch Sprint Planning"),

            # Thứ 5: hỏi PM lịch Sprint Review
            (self.task_ask_sprint_review,
             CronTrigger(day_of_week="thu", hour=rev_h, minute=rev_m, timezone=tz),
             "Hỏi PM lịch Sprint Review"),

            # 09:10 T2-T6: nhắc họp daily
            (self.task_daily_meeting_reminder,
             CronTrigger(day_of_week=wd, hour=daily_h, minute=daily_m, timezone=tz),
             "Nhắc họp Daily"),

            # 09:30 T2-T6: check log work hôm qua
            (self.task_check_logwork,
             CronTrigger(day_of_week=wd, hour=check_lw_h, minute=check_lw_m, timezone=tz),
             "Check Log Work hôm qua"),

            # 10:15 T2-T6: check daily standup
            (self.task_check_daily,
             CronTrigger(day_of_week=wd, hour=check_d_h, minute=check_d_m, timezone=tz),
             "Check Daily Standup"),

            # 16:00 T2-T6: nhắc chuẩn bị sprint review
            (self.task_sprint_review_prep,
             CronTrigger(day_of_week=wd, hour=16, minute=0, timezone=tz),
             "Sprint Review prep reminder"),

            # 17:30 T2-T6: nhắc log work cuối ngày
            (self.task_logwork_reminder,
             CronTrigger(day_of_week=wd, hour=lw_h, minute=lw_m, timezone=tz),
             "Nhắc Log Work cuối ngày"),

            # 12:00 T7: nhắc log work buổi trưa (chỉ T7 làm việc)
            (self.task_saturday_logwork_reminder,
             CronTrigger(day_of_week="sat", hour=12, minute=0, timezone=tz),
             "Nhắc Log Work T7 (12:00)"),
        ]

        for fn, trigger, name in jobs:
            self.scheduler.add_job(
                fn, trigger,
                id=fn.__name__,
                name=name,
                replace_existing=True,
                misfire_grace_time=120,
            )

        extra_jobs = [
            (self.task_logwork_tag_missing,
             CronTrigger(day_of_week=wd, hour=tag_h, minute=f"{tag_m}-59/{tag_interval}", timezone=tz),
             "Nhắc chưa log work (T2-T6)", "tag_missing_wd"),
            (self.task_logwork_insight,
             CronTrigger(day_of_week=wd, hour=ins_h, minute=ins_m, timezone=tz),
             "AI insight log work (T2-T6)", "insight_wd"),
            (self.task_logwork_tag_missing,
             CronTrigger(day_of_week="sat", hour=sat_tag_h, minute=f"{sat_tag_m}-29/{tag_interval}", timezone=tz),
             "Nhắc chưa log work (T7)", "tag_missing_sat"),
            (self.task_logwork_insight,
             CronTrigger(day_of_week="sat", hour=sat_ins_h, minute=sat_ins_m, timezone=tz),
             "AI insight log work (T7)", "insight_sat"),
        ]

        for fn, trigger, name, job_id in extra_jobs:
            self.scheduler.add_job(
                fn, trigger,
                id=job_id,
                name=name,
                replace_existing=True,
                misfire_grace_time=120,
            )

        logger.info(f"[Scheduler] Registered {len(jobs) + len(extra_jobs)} jobs")

    # ------------------------------------------------------------------
    # Task implementations
    # ------------------------------------------------------------------

    def task_daily_meeting_reminder(self):
        """09:10 T2-T6 - Nhắc họp daily (skip T7, CN)."""
        try:
            from src.utils.schedule_utils import WorkdayCalendar
            if not WorkdayCalendar.should_send_daily_reminder_today():
                logger.info("[Task] Daily reminder skipped (not a weekday)")
                return
            msg = MessageTemplates.daily_meeting_reminder()
            self.bot.notify_daily_meeting(msg)
            logger.info("[Task] ✅ Daily meeting reminder sent")
        except Exception as e:
            logger.error(f"[Task:daily_meeting] {e}")

    def task_logwork_reminder(self):
        """17:30 T2-T7 - Nhắc log work (T7 làm: nhắc 4h)."""
        try:
            from src.utils.schedule_utils import WorkdayCalendar
            if not WorkdayCalendar.should_send_logwork_reminder_today():
                logger.info("[Task] Logwork reminder skipped (day off)")
                return
            from src.utils.schedule_utils import today_vn
            min_hours = WorkdayCalendar.get_min_hours(today_vn())
            msg = MessageTemplates.logwork_reminder(min_hours)
            self.bot.notify_logwork_reminder(msg)
            logger.info(f"[Task] ✅ Logwork reminder sent (threshold: {min_hours}h)")
        except Exception as e:
            logger.error(f"[Task:logwork_reminder] {e}")

    def task_check_logwork(self):
        """09:30 T2-T6 - Check logwork ngày làm việc gần nhất.
        T2: check T7 (nếu T7 làm, threshold 4h) hoặc T6 (nếu T7 nghỉ, threshold 7.5h).
        """
        from src.scrapers.base_scraper import ScrapingError
        from src.utils.schedule_utils import WorkdayCalendar

        check_date = None
        try:
            should_check, check_date, min_hours = WorkdayCalendar.should_check_logwork_today()

            if not should_check:
                logger.info("[Task] Logwork check skipped")
                return

            logger.info(
                f"[Task] Checking logwork for {WorkdayCalendar.describe_day(check_date)} "
                f"({check_date}), threshold: {min_hours}h"
            )
            result = self.logwork.fetch_logwork_data(
                check_date, min_hours=min_hours,
                capacity_map=self._get_capacity_map(check_date),
            )

            missing = result.get("missing", [])
            logged = result.get("logged", [])
            on_leave = result.get("on_leave", [])

            msg = MessageTemplates.missing_logwork_report(
                missing, min_hours, check_date, on_leave=on_leave,
            )
            self.bot.notify_missing_logwork(msg)

            if len(missing) >= self.cfg.alert_threshold:
                self.bot.send_group(
                    f"🚨 Có *{len(missing)} người* chưa log work đủ {min_hours}h!\n"
                    "PM/Lead cần follow up ngay!"
                )
            logger.info(
                f"[Task] ✅ Logwork check ({check_date}): {len(logged)} ok, {len(missing)} missing"
            )
        except ScrapingError as e:
            logger.error(f"[Task:check_logwork] {e.step}: {e}")
            from src.utils.schedule_utils import today_vn
            msg = MessageTemplates.logwork_fetch_error(
                check_date=check_date or today_vn(),
                step=e.step,
                url=e.url,
                status_code=e.status_code,
                detail=e.detail or str(e),
            )
            self.bot.notify_missing_logwork(msg)
        except Exception as e:
            logger.error(f"[Task:check_logwork] {e}\n{traceback.format_exc()}")

    def task_weekly_logwork_review(self, to_pm: bool = False):
        """Thứ 2 09:00 - Review logwork tuần calendar trước."""
        from src.scrapers.base_scraper import ScrapingError
        from src.utils.schedule_utils import WorkdayCalendar
        from src.ai import get_ai

        week_start, week_end, workdays = WorkdayCalendar.get_previous_work_week()
        try:
            logger.info(
                f"[Task] Weekly logwork review: {week_start} – {week_end} "
                f"({len(workdays)} workdays)"
            )
            data = self.logwork.fetch_logwork_week(
                week_start, week_end, workdays,
                capacity_map=self._get_capacity_map(week_end),
            )
            sprint = self.sprint_manager.get_current_sprint()

            insight = None
            ai = get_ai()
            if ai.enabled:
                insight = ai.summarize_weekly_logwork(data, sprint.name)

            if insight:
                msg = MessageTemplates.weekly_logwork_review(data, insight, sprint.name)
            else:
                msg = MessageTemplates.weekly_logwork_review_fallback(data, sprint.name)

            self.bot.notify_weekly_logwork_review(msg, to_pm=to_pm)
            summary = data.get("summary", {})
            logger.info(
                f"[Task] ✅ Weekly logwork: {summary.get('fully_compliant', 0)} compliant, "
                f"{summary.get('partial', 0)} partial"
                + (" (test → PM)" if to_pm else "")
            )
        except ScrapingError as e:
            logger.error(f"[Task:weekly_logwork] {e.step}: {e}")
            msg = MessageTemplates.weekly_logwork_fetch_error(
                week_start=week_start,
                week_end=week_end,
                step=e.step,
                url=e.url,
                status_code=e.status_code,
                detail=e.detail or str(e),
            )
            self.bot.notify_weekly_logwork_review(msg, to_pm=to_pm)
        except Exception as e:
            logger.error(f"[Task:weekly_logwork] {e}\n{traceback.format_exc()}")

    def task_check_daily(self):
        """10:15 T2-T6 - Check daily standup + AI summary (skip T7, CN)."""
        from src.scrapers.base_scraper import ScrapingError
        from src.utils.schedule_utils import WorkdayCalendar, today_vn

        check_date = today_vn()
        try:
            if not WorkdayCalendar.should_check_daily_today():
                logger.info("[Task] Daily check skipped (Saturday/Sunday)")
                return

            logger.info("[Task] Checking daily standup...")
            result = self.daily.fetch_daily_data(check_date)
            missing = result.get("missing", [])
            entries = result.get("entries", [])

            msg = MessageTemplates.missing_daily_report(missing)
            self.bot.notify_missing_daily(msg)

            submitted_entries = [e for e in entries if e.get("submitted")]
            if submitted_entries:
                self._task_ai_daily_summary(submitted_entries)

            logger.info(f"[Task] ✅ Daily check: {len(missing)} missing")
        except ScrapingError as e:
            logger.error(f"[Task:check_daily] {e.step}: {e}")
            msg = MessageTemplates.daily_fetch_error(
                check_date=check_date,
                step=e.step,
                url=e.url,
                detail=e.detail or str(e),
            )
            self.bot.notify_missing_daily(msg)
        except Exception as e:
            logger.error(f"[Task:check_daily] {e}\n{traceback.format_exc()}")

    def task_saturday_logwork_reminder(self):
        """12:00 T7 - Nhắc log work buổi trưa (chỉ T7 làm việc tuần 1,4,5)."""
        try:
            from src.utils.schedule_utils import WorkdayCalendar
            from src.utils.schedule_utils import today_vn
            today = today_vn()
            if not WorkdayCalendar.is_saturday_workday(today):
                logger.info(f"[Task] Saturday logwork reminder skipped (week {WorkdayCalendar.week_of_month(today)} = day off)")
                return
            min_hours = WorkdayCalendar.get_min_hours(today)
            msg = MessageTemplates.logwork_reminder(min_hours)
            self.bot.notify_logwork_reminder(msg)
            logger.info(f"[Task] ✅ Saturday logwork reminder sent (threshold: {min_hours}h)")
        except Exception as e:
            logger.error(f"[Task:saturday_logwork] {e}")

    def _task_ai_daily_summary(self, entries: list):
        """Tóm tắt nội dung daily bằng AI và gửi vào group."""
        try:
            from src.ai import get_ai
            ai = get_ai()

            if not ai.enabled:
                return

            sprint = self.sprint_manager.get_current_sprint()
            summary = ai.summarize_daily(
                entries=entries,
                sprint_name=sprint.name,
                days_remaining=sprint.days_remaining(),
            )

            if summary and summary.strip() != "✅ Daily bình thường, none blockers.":
                msg = f"🤖 *AI DAILY INSIGHT*\n\n{summary}"
                self.bot.send_group(msg)
                logger.info("[Task] ✅ Gửi AI daily summary")

        except Exception as e:
            logger.error(f"[Task:ai_summary] {e}")

    def task_ask_sprint_review(self):
        """Thứ 5 09:00 - Hỏi PM lịch Sprint Review qua DM."""
        try:
            sprint = self.sprint_manager.get_current_sprint()

            if not self.sprint_manager.is_sprint_week_ending():
                logger.info(
                    f"[Task] Sprint not ending soon (remaining {sprint.days_remaining()} ngày), bỏ qua"
                )
                return

            # Nếu đã có lịch (hôm nay hoặc tương lai) thì không hỏi lại
            existing = sprint.get_event("review")
            if existing and existing.days_until() >= 0:
                logger.info(f"[Task] Sprint Review already scheduled: {existing.scheduled_date}, bỏ qua")
                return

            public_url = self.cfg.bot_server.public_url
            msg = MessageTemplates.ask_pm_sprint_review(sprint.name, public_url)
            self.bot.ask_pm_sprint_review(msg)
            logger.info("[Task] ✅ Asked PM for Sprint Review schedule via DM")
        except Exception as e:
            logger.error(f"[Task:ask_review] {e}")

    def task_ask_sprint_planning(self):
        """Thứ 2 09:00 - Hỏi PM lịch Sprint Planning qua DM (Thứ 2 đầu tiên của sprint mới)."""
        try:
            sprint = self.sprint_manager.get_current_sprint()

            if not self.sprint_manager.is_first_monday_of_sprint():
                logger.info(
                    f"[Task] Not first Monday of sprint (start={sprint.start_date}), bỏ qua"
                )
                return

            existing = sprint.get_event("planning")
            if existing and existing.days_until() >= 0:
                logger.info(
                    f"[Task] Sprint Planning already scheduled: {existing.scheduled_date}, bỏ qua"
                )
                return

            msg = MessageTemplates.ask_pm_sprint_planning(sprint.name)
            self.bot.ask_pm_sprint_planning(msg)
            logger.info("[Task] ✅ Asked PM for Sprint Planning schedule via DM (first Monday)")
        except Exception as e:
            logger.error(f"[Task:ask_planning] {e}")

    def task_sprint_review_prep(self):
        """16:00 T2-T6 - Nhắc nhóm chuẩn bị Sprint Review."""
        try:
            sprint = self.sprint_manager.get_current_sprint()
            should_send, days_until = self.sprint_manager.should_send_prep_reminder("review")

            if not should_send:
                return

            event = sprint.get_event("review")
            if not event:
                return

            from datetime import datetime
            review_date = datetime.strptime(event.scheduled_date, "%Y-%m-%d")
            date_display = review_date.strftime("%d/%m/%Y") + f" {event.scheduled_time}"

            meeting_room = getattr(event, "meeting_room", "")
            msg = MessageTemplates.sprint_review_prep(
                sprint.name, date_display, days_until, event.meeting_link, meeting_room
            )
            self.bot.notify_sprint_review_prep(msg)
            logger.info(f"[Task] ✅ Sprint Review prep reminder (remaining {days_until} ngày)")
        except Exception as e:
            logger.error(f"[Task:review_prep] {e}")

    # ------------------------------------------------------------------
    # Log work enforcement (tag + insight)
    # ------------------------------------------------------------------

    def _is_saturday_workday_today(self) -> bool:
        from src.utils.schedule_utils import WorkdayCalendar, today_vn
        return WorkdayCalendar.is_saturday_workday(today_vn())

    def _logwork_insight_cutoff_reached(self, is_saturday_workday: bool) -> bool:
        from datetime import datetime
        s = self.cfg.schedule
        if is_saturday_workday:
            h, m = s.parse_time(s.saturday_insight_time)
        else:
            h, m = s.parse_time(s.logwork_insight_time)
        now = datetime.now(self.tz)
        cutoff = now.replace(hour=h, minute=m, second=0, microsecond=0)
        return now >= cutoff

    def _logwork_tag_round_no(self, is_saturday_workday: bool) -> int:
        from datetime import datetime
        s = self.cfg.schedule
        if is_saturday_workday:
            start_h, start_m = s.parse_time(s.saturday_tag_missing_time)
        else:
            start_h, start_m = s.parse_time(s.logwork_tag_missing_time)
        now = datetime.now(self.tz)
        elapsed = (now.hour * 60 + now.minute) - (start_h * 60 + start_m)
        interval = max(1, s.logwork_tag_interval_min)
        return max(1, elapsed // interval + 1)

    def _get_capacity_map(self, ref_date: date) -> Optional[CapacityMap]:
        """Fetch capacity map, cache theo ngày trong memory."""
        date_key = ref_date.isoformat()
        if self._capacity_cache_date == date_key and self._capacity_cache is not None:
            return self._capacity_cache

        try:
            cmap = self.capacity.fetch_capacity_map(ref_date)
            if cmap and cmap._data:
                self._capacity_cache_date = date_key
                self._capacity_cache = cmap
                return cmap
        except Exception as e:
            logger.warning(f"[Task] Capacity fetch failed: {e}")

        if self._capacity_cache is not None:
            logger.info("[Task] Dùng capacity cache cũ")
            return self._capacity_cache
        return None

    def _fetch_sprint_progress(self):
        from src.scrapers.base_scraper import ScrapingError
        from src.utils.schedule_utils import today_vn

        sprint = self.sprint_manager.get_current_sprint()
        today = today_vn()
        row = None

        try:
            row = self.sprint_scraper.resolve_current_sprint(today)
            if not sprint.sprint_id or sprint.sprint_id == row.get("sprint_id"):
                self.sprint_manager.sync_op_pm_sprint(row)
            elif sprint.sprint_detail_url:
                row = {**row, "sprint_id": sprint.sprint_id, "name": sprint.op_pm_name or row.get("name")}
        except ScrapingError as e:
            if not sprint.sprint_id:
                raise
            logger.warning(f"[Task] Sprint resolve failed, using cached id: {e}")
            row = {
                "sprint_id": sprint.sprint_id,
                "name": sprint.op_pm_name or sprint.name,
                "total_issues": 0,
                "completed_issues": 0,
                "percent_done": 0,
                "total_points": 0,
                "total_estimate_hours": 0,
                "total_spent_time": 0,
            }

        stories = self.sprint_scraper.fetch_user_stories(row["sprint_id"])
        tasks = self.sprint_scraper.fetch_sprint_tasks(row["sprint_id"], stories=stories)
        review_ev = sprint.get_event("review")
        review_in_days = review_ev.days_until() if review_ev else None
        days_total = max(1, self.cfg.sprint.duration_weeks * 7)
        progress = self.sprint_scraper.build_sprint_progress(
            row,
            tasks,
            days_remaining=sprint.days_remaining(),
            days_total=days_total,
            review_in_days=review_in_days,
            stories=stories,
        )
        name = row.get("name") or sprint.name
        return progress, name

    def task_logwork_tag_missing(self, to_pm: bool = False):
        """Nhắc người chưa log đủ — lặp mỗi 5' đến mốc insight."""
        try:
            from src.utils.schedule_utils import WorkdayCalendar, today_vn

            if not WorkdayCalendar.should_send_logwork_reminder_today():
                logger.info("[Task] Tag missing skipped (day off)")
                return

            today = today_vn()
            is_sat = self._is_saturday_workday_today()

            if self._logwork_insight_cutoff_reached(is_sat):
                logger.info("[Task] Tag missing skipped (past insight cutoff)")
                return

            min_hours = WorkdayCalendar.get_min_hours(today)
            cmap = self._get_capacity_map(today)
            result = self.logwork.fetch_logwork_data(
                today, min_hours=min_hours, capacity_map=cmap,
            )
            missing = result.get("missing", [])
            on_leave = result.get("on_leave", [])

            if not missing:
                today_key = today.isoformat()
                if self._logwork_tag_confirmed_date != today_key:
                    msg = MessageTemplates.logwork_all_logged(min_hours, on_leave=on_leave)
                    self.bot.notify_logwork_tag_missing(msg, to_pm=to_pm)
                    self._logwork_tag_confirmed_date = today_key
                    logger.info("[Task] ✅ All logged confirmation sent")
                return

            self._logwork_tag_confirmed_date = None
            round_no = self._logwork_tag_round_no(is_sat)
            msg = MessageTemplates.logwork_tag_missing(
                missing, min_hours, round_no, on_leave=on_leave,
            )
            self.bot.notify_logwork_tag_missing(msg, to_pm=to_pm)
            logger.info(f"[Task] ✅ Tag missing round {round_no}: {len(missing)} người")
        except Exception as e:
            logger.error(f"[Task:tag_missing] {e}\n{traceback.format_exc()}")

    def task_logwork_insight(self, to_pm: bool = False):
        """18:00 / 12:30 — AI insight logwork + tiến độ sprint."""
        from src.scrapers.base_scraper import ScrapingError
        from src.utils.schedule_utils import WorkdayCalendar, today_vn
        from src.ai import get_ai
        from src.utils.insight_checklist import load_insight_checklist

        try:
            if not WorkdayCalendar.should_send_logwork_reminder_today():
                logger.info("[Task] Logwork insight skipped (day off)")
                return

            today = today_vn()
            cmap = self._get_capacity_map(today)
            detail_data = self.logwork.fetch_logwork_detail(today, capacity_map=cmap)

            daily_data: dict = {"entries": [], "missing": []}
            try:
                daily_data = self.daily.fetch_daily_data(today)
            except ScrapingError as e:
                logger.warning(f"[Task] Daily fetch for insight skipped: {e}")
                daily_data["fetch_error"] = str(e)

            sprint_progress = {}
            sprint_name = self.sprint_manager.get_current_sprint().name
            try:
                sprint_progress, sprint_name = self._fetch_sprint_progress()
            except ScrapingError as e:
                logger.warning(f"[Task] Sprint progress unavailable: {e}")
                sprint_progress = {
                    "note": "Không lấy được tiến độ sprint — kiểm tra SPRINT_NAME_PREFIX",
                }

            checklist = load_insight_checklist()
            ai = get_ai()
            insight = None
            if ai.enabled:
                insight = ai.analyze_logwork_insight(
                    detail_data,
                    sprint_progress,
                    daily_data,
                    checklist,
                    sprint_name,
                )

            if insight:
                msg = MessageTemplates.logwork_insight(insight, sprint_name, sprint_progress)
            else:
                msg = MessageTemplates.logwork_insight_fallback(detail_data, sprint_progress)

            self.bot.notify_logwork_insight(msg, to_pm=to_pm)
            logger.info("[Task] ✅ Logwork insight sent" + (" (test → PM)" if to_pm else ""))
        except ScrapingError as e:
            logger.error(f"[Task:logwork_insight] {e.step}: {e}")
            msg = MessageTemplates.logwork_fetch_error(
                check_date=today_vn(),
                step=e.step,
                url=e.url,
                status_code=e.status_code,
                detail=e.detail or str(e),
            )
            self.bot.notify_logwork_insight(msg, to_pm=to_pm)
        except Exception as e:
            logger.error(f"[Task:logwork_insight] {e}\n{traceback.format_exc()}")

    # ------------------------------------------------------------------
    # Manual trigger (test)
    # ------------------------------------------------------------------

    def run_now(self, task_id: str) -> bool:
        """Chạy ngay một task để test."""
        tasks = {
            "daily_meeting": self.task_daily_meeting_reminder,
            "logwork_reminder": self.task_logwork_reminder,
            "check_logwork": self.task_check_logwork,
            "check_daily": self.task_check_daily,
            "ask_review": self.task_ask_sprint_review,
            "ask_planning": self.task_ask_sprint_planning,
            "review_prep": self.task_sprint_review_prep,
            "saturday_logwork": self.task_saturday_logwork_reminder,
            "weekly_logwork": lambda: self.task_weekly_logwork_review(to_pm=True),
            "tag_missing": lambda: self.task_logwork_tag_missing(to_pm=True),
            "logwork_insight": lambda: self.task_logwork_insight(to_pm=True),
            "ai_summary": lambda: self._task_ai_daily_summary(
                self.daily.fetch_daily_data().get("entries", [])
            ),
        }
        fn = tasks.get(task_id)
        if not fn:
            logger.error(f"Task not found: {task_id}. Có: {list(tasks.keys())}")
            return False
        logger.info(f"[Scheduler] Chạy ngay: {task_id}")
        fn()
        return True

    def _on_error(self, event):
        logger.error(f"[Scheduler] ❌ Job '{event.job_id}' lỗi: {event.exception}")
