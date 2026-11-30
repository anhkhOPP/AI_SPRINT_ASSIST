"""
Gemini AI Module - Tích hợp Google Gemini API.

Hai tính năng chính:
1. parse_schedule_from_text() - Hiểu lệnh tự nhiên của PM để đặt lịch
2. summarize_daily() - Tóm tắt và phân tích nội dung daily standup
"""
import json
import re
from typing import Optional, Dict, Any, List

import requests
from loguru import logger

from config import get_config


class GeminiAI:

    API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def __init__(self):
        cfg = get_config()
        self.api_key = cfg.gemini.api_key
        # Bỏ prefix "models/" nếu user điền đầy đủ
        self.model = cfg.gemini.model.replace("models/", "").strip() or "gemini-2.0-flash"
        self.enabled = cfg.gemini.is_enabled()

        if not self.enabled:
            logger.warning("[Gemini] API key not configured (GEMINI_API_KEY). AI features bị tắt.")

    # ------------------------------------------------------------------
    # Tính năng 1: Parse lịch họp từ ngôn ngữ tự nhiên
    # ------------------------------------------------------------------

    def parse_schedule_from_text(self, text: str) -> Optional[Dict[str, str]]:
        """
        Trích xuất thông tin lịch họp từ text tự nhiên của PM.

        Input: "họp review cuối sprint ngày 30 tháng 5, 2 giờ chiều, phòng A3"
        Output: {"date": "30/05", "time": "14:00", "room": "Phòng A3", "link": ""}

        Returns None nếu không parse được hoặc AI không khả dụng.
        """
        if not self.enabled:
            return None

        prompt = f"""Bạn là trợ lý trích xuất thông tin lịch họp từ văn bản tiếng Việt.

Từ đoạn văn sau, hãy trích xuất thông tin và trả về JSON:
"{text}"

Trả về JSON với các trường:
- date: ngày họp dạng DD/MM (ví dụ: "26/05"), để trống nếu none
- time: giờ họp dạng HH:MM 24h (ví dụ: "14:00"), để trống nếu none  
- room: tên phòng họp (ví dụ: "Phòng A3"), để trống nếu none
- link: link meeting nếu có, để trống nếu none
- event_type: "review" nếu là sprint review, "planning" nếu là sprint planning

Chỉ trả về JSON thuần túy, none text thêm."""

        response = self._call_api(prompt)
        if not response:
            return None

        return self._parse_json_response(response)

    # ------------------------------------------------------------------
    # Tính năng 2: Tóm tắt Daily Standup
    # ------------------------------------------------------------------

    def summarize_daily(
        self,
        entries: List[Dict],
        sprint_name: str,
        days_remaining: int,
    ) -> Optional[str]:
        """
        Tóm tắt nội dung daily standup và phát hiện vấn đề.

        Input: danh sách entries từ daily scraper
        Output: chuỗi text tóm tắt thông minh
        """
        if not self.enabled:
            return None

        if not entries:
            return None

        # Chuẩn bị nội dung daily để gửi cho AI
        daily_content = self._format_entries_for_ai(entries)

        prompt = f"""Bạn là Scrum Master AI, hãy tóm tắt daily standup của nhóm phát triển phần mềm.

Sprint: {sprint_name} (remaining {days_remaining} ngày)

Nội dung daily hôm nay:
{daily_content}

Hãy phân tích và trả về tóm tắt ngắn gọn bằng tiếng Việt, bao gồm:
1. Các blockers/vấn đề cần giải quyết ngay (nếu có)
2. Những điểm cần chú ý hoặc tiềm ẩn rủi ro (nếu có)
3. Received xét ngắn về tiến độ sprint (nếu cần)

Yêu cầu:
- Ngắn gọn, súc tích (tối đa 5-6 dòng)
- Chỉ nêu những điểm quan trọng, bỏ qua nếu mọi thứ bình thường
- Dùng emoji phù hợp
- Nếu none gì đặc biệt, chỉ cần trả về: "✅ Daily bình thường, none blockers."
- KHÔNG liệt kê lại toàn bộ công việc của từng người"""

        response = self._call_api(prompt)
        if not response:
            return None

        return response.strip()

    # ------------------------------------------------------------------
    # Tính năng 3: Review logwork tuần
    # ------------------------------------------------------------------

    def summarize_weekly_logwork(
        self,
        weekly_data: Dict[str, Any],
        sprint_name: str,
    ) -> Optional[str]:
        """Phân tích logwork tuần và trả insight tiếng Việt."""
        if not self.enabled:
            return None

        content = self._format_weekly_data_for_ai(weekly_data)
        prompt = f"""Bạn là Scrum Master AI. Phân tích log work tuần vừa qua của team phát triển phần mềm.

Sprint: {sprint_name}
Tuần: {weekly_data.get('week_label', '')}

Dữ liệu log work (JSON tóm tắt):
{content}

Yêu cầu báo cáo ngắn gọn bằng tiếng Việt:
1. Tổng quan: ai log đủ cả tuần, ai thiếu
2. Chi tiết người thiếu: thiếu ngày nào, thiếu bao nhiêu giờ mỗi ngày
3. Ghi chú bất thường (T7 làm 4h, tuần log quá ít, v.v.)

LƯU Ý: các ngày trong `leave_days` là ngày NGHỈ PHÉP (capacity=0) — KHÔNG tính là
thiếu giờ, KHÔNG nhắc nhở. Danh sách người nghỉ sẽ được hệ thống tự liệt kê bên dưới.

Format: markdown, tối đa 15 dòng, dùng emoji phù hợp.
KHÔNG bịa dữ liệu ngoài JSON đã cho."""

        response = self._call_api(prompt, max_tokens=800)
        return response.strip() if response else None

    # ------------------------------------------------------------------
    # Tính năng 4: Insight logwork cuối ngày
    # ------------------------------------------------------------------

    def analyze_logwork_insight(
        self,
        detail_data: Dict[str, Any],
        sprint_progress: Dict[str, Any],
        daily_data: Dict[str, Any],
        checklist_text: str,
        sprint_name: str,
    ) -> Optional[str]:
        if not self.enabled:
            return None

        import json as _json
        prompt = f"""Bạn là Scrum Master AI. Phân tích log work cuối ngày và tiến độ sprint.

Sprint: {sprint_name}

CHECKLIST phân tích:
{checklist_text}

Log work hôm nay:
{_json.dumps(detail_data, ensure_ascii=False, indent=2)[:6000]}

Tiến độ sprint:
{_json.dumps(sprint_progress, ensure_ascii=False, indent=2)[:3000]}

Daily standup hôm nay:
{_json.dumps(daily_data, ensure_ascii=False, indent=2)[:2000]}

Báo cáo tiếng Việt, ngắn gọn theo bố cục:
1. Burndown/tiến độ sprint (Ahead/On-track/Behind)
2. Nhận định 2-3 rủi ro nổi bật nhất kèm gợi ý xử lý

LƯU Ý: danh sách chi tiết task xấu (trễ deadline / vượt-thiếu estimate / US Done thiếu
evidence) sẽ được hệ thống TỰ ĐỘNG liệt kê bên dưới báo cáo của bạn. ĐỪNG liệt kê lại
từng task — chỉ nhận định tổng quan, tránh trùng lặp.

Tối đa 12 dòng, markdown, emoji phù hợp. KHÔNG bịa dữ liệu."""

        response = self._call_api(prompt, max_tokens=1000)
        return response.strip() if response else None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _call_api(self, prompt: str, retry: int = 3, max_tokens: int = 500) -> Optional[str]:
        """Gọi Gemini API với retry khi bị rate limit."""
        import time
        url = self.API_URL.format(model=self.model)

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.3,
                "maxOutputTokens": max_tokens,
            },
        }

        for attempt in range(retry):
            try:
                resp = requests.post(
                    url,
                    json=payload,
                    params={"key": self.api_key},
                    timeout=20,
                )

                if resp.status_code == 200:
                    data = resp.json()
                    text = (
                        data.get("candidates", [{}])[0]
                        .get("content", {})
                        .get("parts", [{}])[0]
                        .get("text", "")
                    )
                    logger.debug(f"[Gemini] OK: {text[:80]}...")
                    return text

                if resp.status_code == 429:
                    wait = 10 * (attempt + 1)  # 10s, 20s, 30s
                    logger.warning(f"[Gemini] Rate limit, waiting {wait}s (lần {attempt+1}/{retry})")
                    time.sleep(wait)
                    continue

                logger.error(f"[Gemini] API error {resp.status_code}: {resp.text[:200]}")
                return None

            except requests.RequestException as e:
                if attempt < retry - 1:
                    time.sleep(5)
                else:
                    logger.error(f"[Gemini] Connection error: {e}")
                    return None

        logger.error("[Gemini] Max retries exceeded")
        return None

    def _parse_json_response(self, text: str) -> Optional[Dict[str, str]]:
        """Parse JSON từ response của Gemini."""
        # Tìm JSON trong response (có thể có markdown code block)
        json_match = re.search(r"\{[^{}]+\}", text, re.DOTALL)
        if not json_match:
            logger.warning(f"[Gemini] JSON not found in response: {text[:100]}")
            return None

        try:
            data = json.loads(json_match.group(0))
            # Đảm bảo có đủ các trường cần thiết
            return {
                "date": data.get("date", "").strip(),
                "time": data.get("time", "").strip(),
                "room": data.get("room", "").strip(),
                "link": data.get("link", "").strip(),
                "event_type": data.get("event_type", "review").strip(),
            }
        except json.JSONDecodeError as e:
            logger.error(f"[Gemini] JSON parse error: {e}")
            return None

    @staticmethod
    def _format_entries_for_ai(entries: List[Dict]) -> str:
        """Format danh sách daily entries thành text để gửi cho AI."""
        lines = []
        for entry in entries:
            name = entry.get("name", "")
            yesterday = entry.get("yesterday", "").strip()
            today = entry.get("today", "").strip()
            blockers = entry.get("blockers", "").strip()

            if not (yesterday or today):
                lines.append(f"- {name}: (chưa điền daily)")
                continue

            line = f"- {name}:"
            if yesterday:
                line += f"\n  Hôm qua: {yesterday[:200]}"
            if today:
                line += f"\n  Hôm nay: {today[:200]}"
            if blockers and blockers not in ("", "\xa0", "&nbsp;"):
                line += f"\n  ⚠️ Blockers: {blockers[:200]}"
            lines.append(line)

        return "\n".join(lines)

    @staticmethod
    def _format_weekly_data_for_ai(weekly_data: Dict[str, Any]) -> str:
        """Rút gọn weekly data cho prompt AI."""
        import json as _json
        compact = {
            "week_label": weekly_data.get("week_label"),
            "workdays": weekly_data.get("workdays"),
            "summary": weekly_data.get("summary"),
            "members": [],
        }
        for m in weekly_data.get("members", []):
            compact["members"].append({
                "name": m.get("name"),
                "total_hours": m.get("total_hours"),
                "missing_days": m.get("missing_days"),
                "leave_days": m.get("leave_days", []),
                "days": [
                    {
                        "date": d.get("date"),
                        "hours": d.get("hours"),
                        "required": d.get("required"),
                        "ok": d.get("ok"),
                    }
                    for d in m.get("days", [])
                    if not d.get("ok")
                ],
            })
        return _json.dumps(compact, ensure_ascii=False, indent=2)
