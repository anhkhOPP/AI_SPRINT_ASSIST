"""
Template tất cả tin nhắn gửi qua Google Chat.
"""
from datetime import datetime, date
from typing import List, Dict, Optional, Any

import pytz

from config import get_config


def _now_vn() -> datetime:
    tz = pytz.timezone(get_config().schedule.timezone)
    return datetime.now(tz)


def _format_on_leave(on_leave: Optional[List[Dict]]) -> str:
    """Format danh sách người nghỉ (capacity = 0)."""
    if not on_leave:
        return ""
    lines = ["", "🌴 *Đang nghỉ:*"]
    for m in on_leave:
        lines.append(f"  • *{m.get('name', '')}*")
    return "\n".join(lines)


def _format_missing_list(members: List[Dict]) -> str:
    """Format danh sách thành viên missing kèm position."""
    lines = []
    for m in members:
        name = m.get("name", "")
        pos = m.get("position", "")
        hours = m.get("hours")
        line = f"  • {name}"
        if pos:
            line += f" _({pos})_"
        if hours is not None:
            req = m.get("required")
            if req is not None:
                line += f" - đã log *{hours}h* / {req}h"
            else:
                line += f" - đã log *{hours}h*"
        lines.append(line)
    return "\n".join(lines)


class MessageTemplates:

    # ================================================================
    # 1. NHẮC HỌP DAILY (09:10)
    # ================================================================

    @staticmethod
    def daily_meeting_reminder() -> str:
        now = _now_vn()
        days_vn = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]
        weekday = days_vn[now.weekday()]
        date_str = now.strftime("%d/%m/%Y")

        return (
            f"🕘 *DAILY STANDUP - {weekday} {date_str}*\n\n"
            "Đến giờ họp daily rồi! Mọi người vào meeting nhé 🚀\n\n"
            "📋 *Nội dung standup:*\n"
            "• Hôm qua tôi đã làm gì?\n"
            "• Hôm nay tôi sẽ làm gì?\n"
            "• Có blockers gì không?\n\n"
            "_Tối đa 15 phút_ ⏱️"
        )

    # ================================================================
    # 2. NHẮC LOG WORK (17:30)
    # ================================================================

    @staticmethod
    def logwork_reminder(min_hours: float = 7.5) -> str:
        now = _now_vn()
        date_str = now.strftime("%d/%m/%Y")

        return (
            f"📝 *NHẮC LOG WORK - {date_str}*\n\n"
            f"Cuối ngày rồi! Đừng quên log work nhé mọi người 💪\n\n"
            f"✅ *Checklist:*\n"
            f"• Log đủ *{min_hours}h* cho hôm nay\n"
            f"• Điền work notes mô tả đã làm gì\n"
            f"• Cập nhật trạng thái task\n"
            f"• Điền daily nếu chưa điền\n\n"
            f"_Hạn chót trước 18:00_ ⏰"
        )

    # ================================================================
    # 3. BÁO AI CHƯA LOG WORK (09:30)
    # ================================================================

    @staticmethod
    def missing_logwork_report(
        missing: List[Dict],
        min_hours: float = 7.5,
        check_date: Optional[date] = None,
        on_leave: Optional[List[Dict]] = None,
    ) -> str:
        if check_date is None:
            check_date = _now_vn().date()
        date_str = check_date.strftime("%d/%m/%Y")

        if not missing:
            msg = (
                f"✅ *LOG WORK - {date_str}*\n\n"
                f"Tất cả thành viên đã log đủ giờ hôm qua! 🎉\n"
                "Cảm ơn mọi người đã nghiêm túc! 👏"
            )
            leave_block = _format_on_leave(on_leave)
            return msg + leave_block if leave_block else msg

        count = len(missing)
        member_list = _format_missing_list(missing)

        return (
            f"⚠️ *LOG WORK CHƯA ĐỦ - {date_str}*\n\n"
            f"*{count} người* chưa log đủ giờ hôm qua:\n\n"
            f"{member_list}\n\n"
            f"Vui lòng bổ sung log work nhé! 🙏"
            f"{_format_on_leave(on_leave)}"
        )

    @staticmethod
    def logwork_fetch_error(
        check_date: date,
        step: str,
        url: str = "",
        status_code: Optional[int] = None,
        detail: str = "",
    ) -> str:
        step_labels = {
            "missing_config": "Thiếu cấu hình",
            "login": "Đăng nhập",
            "warmup": "Mở trang Worklog",
            "post_api": "POST API",
            "parse_json": "Parse JSON",
        }
        date_str = check_date.strftime("%d/%m/%Y")
        step_label = step_labels.get(step, step)
        lines = [
            f"⚠️ *KHÔNG KIỂM TRA ĐƯỢC LOG WORK - {date_str}*",
            "",
            f"Lỗi tại bước: *{step_label}*",
        ]
        if url:
            lines.append(f"URL: {url}")
        if status_code is not None:
            lines.append(f"HTTP: {status_code}")
        if detail:
            lines.append(f"Chi tiết: {detail}")
        lines += [
            "",
            "Vui lòng PM/Lead kiểm tra op_pm hoặc liên hệ admin bot.",
        ]
        return "\n".join(lines)

    @staticmethod
    def weekly_logwork_fetch_error(
        week_start: date,
        week_end: date,
        step: str,
        url: str = "",
        status_code: Optional[int] = None,
        detail: str = "",
    ) -> str:
        step_labels = {
            "missing_config": "Thiếu cấu hình",
            "login": "Đăng nhập",
            "warmup": "Mở trang Worklog",
            "post_api": "POST API",
            "parse_json": "Parse JSON",
        }
        range_str = (
            f"{week_start.strftime('%d/%m/%Y')} – {week_end.strftime('%d/%m/%Y')}"
        )
        step_label = step_labels.get(step, step)
        lines = [
            f"⚠️ *KHÔNG REVIEW ĐƯỢC LOG WORK TUẦN - {range_str}*",
            "",
            f"Lỗi tại bước: *{step_label}*",
        ]
        if url:
            lines.append(f"URL: {url}")
        if status_code is not None:
            lines.append(f"HTTP: {status_code}")
        if detail:
            lines.append(f"Chi tiết: {detail}")
        lines += [
            "",
            "Vui lòng PM/Lead kiểm tra op_pm hoặc liên hệ admin bot.",
        ]
        return "\n".join(lines)

    @staticmethod
    def _format_weekly_leave(weekly_data: Dict[str, Any]) -> str:
        """Block người nghỉ trong tuần (dùng chung cho bản AI và fallback)."""
        members = weekly_data.get("members", [])
        leave_members = [m for m in members if m.get("leave_days")]
        if not leave_members:
            return ""
        lines = ["🌴 *Ngày nghỉ (theo Sprint Planning):*"]
        for m in leave_members:
            days_fmt = ", ".join(
                d[8:10] + "/" + d[5:7] for d in m.get("leave_days", [])
            )
            lines.append(f"  • *{m['name']}*: {days_fmt}")
        return "\n".join(lines)

    @staticmethod
    def weekly_logwork_review(
        weekly_data: Dict[str, Any],
        insight: str,
        sprint_name: str,
    ) -> str:
        week_label = weekly_data.get("week_label", "")
        summary = weekly_data.get("summary", {})
        compliant = summary.get("fully_compliant", 0)
        team_size = summary.get("team_size", 0)

        out = (
            f"📊 *REVIEW LOG WORK TUẦN - {week_label}*\n"
            f"Sprint: *{sprint_name}*\n"
            f"Đủ tuần: *{compliant}/{team_size}* thành viên\n\n"
            f"{insight.strip()}"
        )
        leave_block = MessageTemplates._format_weekly_leave(weekly_data)
        if leave_block:
            out += "\n\n" + leave_block
        return out

    @staticmethod
    def weekly_logwork_review_fallback(
        weekly_data: Dict[str, Any],
        sprint_name: str,
    ) -> str:
        week_label = weekly_data.get("week_label", "")
        summary = weekly_data.get("summary", {})
        members = weekly_data.get("members", [])
        compliant = summary.get("fully_compliant", 0)
        team_size = summary.get("team_size", len(members))
        missing_slots = summary.get("no_log_days", 0)

        lines = [
            f"📊 *REVIEW LOG WORK TUẦN - {week_label}*",
            f"Sprint: *{sprint_name}*",
            "",
            f"Tổng quan: *{compliant}/{team_size}* đủ tuần, "
            f"*{missing_slots}* lượt ngày thiếu/chưa đủ giờ.",
            "",
        ]

        ok_names = [m["name"] for m in members if not m.get("missing_days")]
        if ok_names:
            lines.append("✅ *Đủ tuần:*")
            for name in ok_names:
                lines.append(f"  • {name}")
            lines.append("")

        partial = [m for m in members if m.get("missing_days")]
        leave_block = MessageTemplates._format_weekly_leave(weekly_data)
        if leave_block:
            lines.append(leave_block)
            lines.append("")

        if partial:
            lines.append("⚠️ *Thiếu / chưa đủ:*")
            for m in partial:
                deficits = []
                for d in m.get("days", []):
                    if not d.get("ok"):
                        day_fmt = d["date"][8:10] + "/" + d["date"][5:7]
                        if d.get("hours", 0) <= 0:
                            deficits.append(f"{day_fmt}: chưa log")
                        else:
                            deficits.append(
                                f"{day_fmt}: {d['hours']}h/{d['required']}h "
                                f"(thiếu {d.get('deficit', 0)}h)"
                            )
                lines.append(f"  • *{m['name']}*: {', '.join(deficits)}")
            lines.append("")

        if not partial:
            lines.append("🎉 Cả team đã log work đủ tuần!")

        return "\n".join(lines)

    # ================================================================
    # 4. BÁO AI CHƯA ĐIỀN DAILY (10:00)
    # ================================================================

    @staticmethod
    def daily_fetch_error(
        check_date: date,
        step: str,
        url: str = "",
        detail: str = "",
    ) -> str:
        step_labels = {
            "missing_config": "Thiếu cấu hình",
            "login": "Đăng nhập",
            "print_export": "Print export",
            "parse_table": "Parse bảng daily",
        }
        date_str = check_date.strftime("%d/%m/%Y")
        step_label = step_labels.get(step, step)
        lines = [
            f"⚠️ *KHÔNG KIỂM TRA ĐƯỢC DAILY - {date_str}*",
            "",
            f"Lỗi tại bước: *{step_label}*",
        ]
        if url:
            lines.append(f"URL: {url}")
        if detail:
            lines.append(f"Chi tiết: {detail}")
        lines += [
            "",
            "Vui lòng PM/Lead kiểm tra op_pm hoặc liên hệ admin bot.",
        ]
        return "\n".join(lines)

    @staticmethod
    def missing_daily_report(missing: List[Dict]) -> str:
        now = _now_vn()
        date_str = now.strftime("%d/%m/%Y")

        if not missing:
            return (
                f"✅ *DAILY STANDUP - {date_str}*\n\n"
                "Mọi người đã điền daily đầy đủ! 🎉\n"
                "Sẵn sàng cho buổi họp! 🚀"
            )

        count = len(missing)
        member_list = _format_missing_list(missing)

        return (
            f"⚠️ *CHƯA ĐIỀN DAILY - {date_str}*\n\n"
            f"*{count} người* chưa điền daily hôm nay:\n\n"
            f"{member_list}\n\n"
            "Điền sau khi họp daily nhé! ⏰"
        )

    # ================================================================
    # 5. HỎI PM LỊCH SPRINT REVIEW (Thứ 5 - gửi DM)
    # ================================================================

    @staticmethod
    def ask_pm_sprint_review(sprint_name: str, public_url: str = "") -> str:
        now = _now_vn()
        date_str = now.strftime("%d/%m/%Y")

        url_section = ""
        if public_url:
            url_section = (
                f"\n\n🔗 *Đặt lịch nhanh bằng cách click link sau* (thay thông tin vào):\n"
                f"`{public_url}/set_review?date=DD/MM&time=HH:MM&room=Phòng...&link=https://...`\n\n"
                f"Ví dụ:\n"
                f"{public_url}/set_review?date=26/05&time=14:00&room=Phòng+A3"
            )

        return (
            f"📅 *HỎI LỊCH SPRINT REVIEW - {sprint_name}*\n\n"
            f"Hôm nay {date_str} (Thứ 5) - sắp đến sprint review rồi!\n\n"
            "❓ *Sprint Review lần này họp khi nào?*\n"
            "• Ngày họp?\n"
            "• Mấy giờ?\n"
            "• Phòng họp?\n"
            f"• Link meeting?{url_section}"
        )

    @staticmethod
    def ask_pm_sprint_planning(sprint_name: str) -> str:
        now = _now_vn()
        date_str = now.strftime("%d/%m/%Y")

        return (
            f"📅 *HỎI LỊCH SPRINT PLANNING - {sprint_name}*\n\n"
            f"Hôm nay {date_str} (Thứ 2) - tuần mới bắt đầu!\n\n"
            "❓ *Sprint Planning lần này họp khi nào?*\n"
            "• Ngày họp?\n"
            "• Mấy giờ?\n"
            "• Phòng họp?\n"
            "• Backlog đã sẵn sàng chưa?"
        )

    # ================================================================
    # 7. NHẮC CHUẨN BỊ SPRINT REVIEW (gửi group)
    # ================================================================

    @staticmethod
    def sprint_review_prep(
        sprint_name: str,
        review_date: str,
        days_until: int,
        meeting_link: str = "",
        meeting_room: str = "",
    ) -> str:
        if days_until == 0:
            urgency = "🔴 *HÔM NAY* là ngày Sprint Review!"
        elif days_until == 1:
            urgency = "🟡 *NGÀY MAI* là Sprint Review!"
        elif days_until <= 3:
            urgency = f"🟠 Còn *{days_until} ngày* nữa là Sprint Review!"
        else:
            urgency = f"🟢 Còn *{days_until} ngày* nữa là Sprint Review."

        time_line = f"⏰ Thời gian họp Sprint Review: *{review_date}*"
        room_line = f"\n🏠 Phòng họp: *{meeting_room}*" if meeting_room else ""
        link_line = f"\n🔗 Link meeting: {meeting_link}" if meeting_link else ""

        return (
            f"@all\n\n"
            f"🚀 *CHUẨN BỊ SPRINT REVIEW - {sprint_name}*\n\n"
            f"{urgency}\n\n"
            f"Mọi người review task sprint vừa rồi nhé:\n\n"
            f"1️⃣ Kiểm tra trạng thái US, bổ sung evident\n"
            f"2️⃣ Review lại daily, logwork\n"
            f"3️⃣ Chuẩn bị demo\n\n"
            f"{time_line}{room_line}{link_line}"
        )

    # ================================================================
    # XÁC NHẬN LỊch VỚI PM (gửi DM sau khi PM set lịch)
    # ================================================================

    @staticmethod
    def confirm_sprint_event(
        event_type: str, event_date: str, event_time: str,
        meeting_link: str = "", meeting_room: str = ""
    ) -> str:
        type_label = "Sprint Review" if event_type == "review" else "Sprint Planning"
        room_line = f"\n🏠 Phòng họp: *{meeting_room}*" if meeting_room else ""
        link_line = f"\n🔗 Link: {meeting_link}" if meeting_link else ""

        return (
            f"✅ *Đã lưu lịch {type_label}!*\n\n"
            f"📅 Ngày: *{event_date}*\n"
            f"🕑 Giờ: *{event_time}*{room_line}{link_line}\n\n"
            "Bot sẽ nhắc nhóm chuẩn bị đúng hạn 🔔"
        )

    @staticmethod
    def announce_sprint_event(
        sprint_name: str, event_type: str, event_date: str,
        event_time: str, meeting_link: str = "", meeting_room: str = ""
    ) -> str:
        type_label = "Sprint Review" if event_type == "review" else "Sprint Planning"
        emoji = "🎯" if event_type == "review" else "📋"
        room_line = f"\n🏠 Phòng họp: *{meeting_room}*" if meeting_room else ""
        link_line = f"\n🔗 Link meeting: {meeting_link}" if meeting_link else ""

        return (
            f"{emoji} *LỊCH {type_label.upper()} - {sprint_name}*\n\n"
            f"📅 Ngày: *{event_date}*\n"
            f"🕑 Giờ: *{event_time}*{room_line}{link_line}\n\n"
            "Mọi người note lịch vào calendar nhé! 📆"
        )

    # ================================================================
    # LOG WORK ENFORCEMENT (tag + insight)
    # ================================================================

    @staticmethod
    def logwork_tag_missing(
        missing: List[Dict],
        min_hours: float,
        round_no: int = 1,
        on_leave: Optional[List[Dict]] = None,
    ) -> str:
        now = _now_vn()
        date_str = now.strftime("%d/%m/%Y")
        if round_no == 1:
            tone = "⏰ *NHẮC LOG WORK*"
            urgency = "Còn 15 phút nữa! Vui lòng log work ngay."
        elif round_no == 2:
            tone = "⚠️ *NHẮC LOG WORK (lần 2)*"
            urgency = "Còn 10 phút! Log work ngay trước khi bot review."
        else:
            tone = "🚨 *NHẮC LOG WORK (lần cuối)*"
            urgency = "Sắp hết giờ! Log work NGAY."

        names_line = " ".join(f"*{m.get('name', '')}*" for m in missing)

        lines = [
            f"{tone} - {date_str}",
            "",
            f"{len(missing)} người chưa log đủ giờ hôm nay:",
            names_line,
            "",
            urgency,
        ]
        for m in missing:
            h = m.get("hours", 0)
            req = m.get("required", min_hours)
            lines.append(f"  • {m.get('name', '')}: *{h}h* / {req}h")
        leave_block = _format_on_leave(on_leave)
        if leave_block:
            lines.append(leave_block)
        return "\n".join(lines)

    @staticmethod
    def logwork_all_logged(min_hours: float, on_leave: Optional[List[Dict]] = None) -> str:
        now = _now_vn()
        msg = (
            f"✅ *LOG WORK - {now.strftime('%d/%m/%Y')}*\n\n"
            f"Cả team đã log đủ giờ hôm nay! 🎉"
        )
        leave_block = _format_on_leave(on_leave)
        return msg + leave_block if leave_block else msg

    @staticmethod
    def logwork_insight(
        insight: str,
        sprint_name: str,
        sprint_progress: Optional[Dict[str, Any]] = None,
    ) -> str:
        now = _now_vn()
        out = (
            f"🤖 *AI LOG WORK INSIGHT - {now.strftime('%d/%m/%Y')}*\n"
            f"Sprint: *{sprint_name}*\n\n"
            f"{insight.strip()}"
        )
        bad_block = MessageTemplates._format_bad_tasks((sprint_progress or {}).get("bad_tasks", []))
        if bad_block:
            out += "\n\n" + "\n".join(bad_block)
        return out

    @staticmethod
    def logwork_insight_fallback(
        detail_data: Dict[str, Any],
        sprint_progress: Optional[Dict[str, Any]] = None,
    ) -> str:
        lines = ["📊 *BÁO CÁO LOG WORK (fallback)*", ""]
        sp = sprint_progress or {}

        if sp:
            status_map = {"ahead": "✅ Vượt tiến độ", "on_track": "🟢 Đúng tiến độ", "behind": "🔴 Chậm tiến độ"}
            lines += [
                f"*Sprint:* {sp.get('name', '')}",
                f"Tiến độ: {sp.get('done', 0)}/{sp.get('total_tasks', 0)} task "
                f"({sp.get('percent_done', 0)}%) — {status_map.get(sp.get('status'), '')}",
            ]
            if sp.get("needed_per_day"):
                lines.append(f"Cần ~{sp['needed_per_day']} task/ngày để kịp.")
            if sp.get("review_in_days") is not None and sp["review_in_days"] <= 3:
                remaining = sp.get("total_tasks", 0) - sp.get("done", 0)
                if remaining > 0:
                    lines.append(f"⚠️ Còn {sp['review_in_days']} ngày tới Review, {remaining} task chưa done!")
            lines.append("")

        on_leave = detail_data.get("on_leave", [])
        if on_leave:
            names = ", ".join(m.get("name", "") for m in on_leave)
            lines.append(f"🌴 *Đang nghỉ:* {names}")
            lines.append("")

        bad_block = MessageTemplates._format_bad_tasks(sp.get("bad_tasks", []))
        if bad_block:
            lines.extend(bad_block)
            lines.append("")

        warns = []
        for w in sp.get("wip_overloaded", []):
            warns.append(f"• WIP quá tải: *{w['name']}* ({w['in_progress']} task in-progress)")
        if warns:
            lines.append("*Cảnh báo khác:*")
            lines.extend(warns)

        if not bad_block and not warns:
            lines.append("✅ Không phát hiện task ghi nhận xấu.")

        return "\n".join(lines).rstrip()

    # Nhãn + thứ tự nhóm task xấu
    _BAD_KIND_META = {
        "overdue": ("⏰", "Trễ deadline"),
        "over_estimate": ("⏱️", "Vượt estimate"),
        "no_estimate": ("❓", "Thiếu estimate"),
        "us_no_evidence": ("📋", "US Done thiếu evidence"),
    }

    @staticmethod
    def _format_bad_tasks(bad_tasks: List[Dict[str, Any]]) -> List[str]:
        """Liệt kê task ghi nhận xấu, gom nhóm theo loại, kèm insight."""
        if not bad_tasks:
            return []

        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for bt in bad_tasks:
            grouped.setdefault(bt.get("kind", "other"), []).append(bt)

        lines = [f"🚩 *TASK GHI NHẬN XẤU ({len(bad_tasks)}):*"]
        order = list(MessageTemplates._BAD_KIND_META.keys())
        for kind in order:
            items = grouped.get(kind)
            if not items:
                continue
            icon, label = MessageTemplates._BAD_KIND_META[kind]
            lines.append(f"{icon} *{label}* ({len(items)}):")
            for bt in items[:8]:
                who = bt.get("assignee") or ""
                who_str = f"*{who}* — " if who else ""
                title = (bt.get("title", "") or "")[:50]
                url = bt.get("url") or ""
                title_str = f"<{url}|{title}>" if url else f"`{title}`"
                lines.append(f"  • {who_str}{title_str}")
                lines.append(f"     ↳ {bt.get('reason', '')} → {bt.get('insight', '')}")
        return lines
