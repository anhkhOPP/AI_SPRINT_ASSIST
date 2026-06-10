"""
Template tất cả tin nhắn gửi qua Google Chat.
"""
from datetime import datetime, date
from typing import List, Dict, Optional

import pytz

from config import get_config


def _now_vn() -> datetime:
    tz = pytz.timezone(get_config().schedule.timezone)
    return datetime.now(tz)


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
    ) -> str:
        if check_date is None:
            check_date = _now_vn().date()
        date_str = check_date.strftime("%d/%m/%Y")

        if not missing:
            return (
                f"✅ *LOG WORK - {date_str}*\n\n"
                f"Tất cả thành viên đã log đủ *{min_hours}h* hôm qua! 🎉\n"
                "Cảm ơn mọi người đã nghiêm túc! 👏"
            )

        count = len(missing)
        member_list = _format_missing_list(missing)

        return (
            f"⚠️ *LOG WORK CHƯA ĐỦ - {date_str}*\n\n"
            f"*{count} người* chưa log đủ *{min_hours}h* hôm qua:\n\n"
            f"{member_list}\n\n"
            f"Vui lòng bổ sung log work nhé! 🙏"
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
    def ask_pm_sprint_planning(sprint_name: str, next_sprint_name: str, public_url: str = "") -> str:
        now = _now_vn()
        date_str = now.strftime("%d/%m/%Y")

        url_section = ""
        if public_url:
            url_section = (
                f"\n\n🔗 *Đặt lịch nhanh bằng cách click link sau*:\n"
                f"`{public_url}/set_planning?date=DD/MM&time=HH:MM&room=Phòng...`\n\n"
                f"Ví dụ:\n"
                f"{public_url}/set_planning?date=27/05&time=09:00&room=Phòng+A3"
            )

        return (
            f"📅 *HỎI LỊCH SPRINT PLANNING - {next_sprint_name}*\n\n"
            f"Hôm nay {date_str} (Thứ 2) - tuần mới bắt đầu!\n\n"
            "❓ *Sprint Planning lần này họp khi nào?*\n"
            "• Ngày họp?\n"
            "• Mấy giờ?\n"
            "• Phòng họp?\n"
            f"• Backlog đã sẵn sàng chưa?{url_section}"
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
