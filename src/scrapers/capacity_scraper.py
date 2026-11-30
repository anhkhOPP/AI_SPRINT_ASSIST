"""
Capacity Scraper - đọc bảng capacity (Member x DD/MM) từ Print HTML daily document.

Quy ước: 8 = đủ ngày, 4 = nửa ngày, 0 = nghỉ.
Ngưỡng log: required = capacity / 8 * LOGWORK_MIN_HOURS
"""
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

from config import get_config
from src.utils.schedule_utils import today_vn
from .base_scraper import BaseScraper, ScrapingError

FULL_DAY_UNIT = 8.0
DATE_COL_PATTERN = re.compile(r"^\d{1,2}/\d{1,2}$")
CAPACITY_SNAPSHOT = Path("data/capacity_snapshot.json")


def _normalize_name_key(name: str) -> str:
    import unicodedata
    text = unicodedata.normalize("NFD", name.lower().strip())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def _name_tail(name: str, words: int = 2) -> str:
    parts = name.lower().split()
    if len(parts) >= words:
        return " ".join(parts[-words:])
    return name.lower().strip()


class CapacityMap:
    """Map {tên member: {date: capacity}}."""

    def __init__(
        self,
        data: Dict[str, Dict[str, float]],
        team: List[Dict[str, Any]],
        full_day_hours: float,
    ):
        self._data = data
        self._team = team
        self._full_day_hours = full_day_hours
        self._name_index = {m["name"].lower(): m["name"] for m in team}
        self._norm_index = {_normalize_name_key(m["name"]): m["name"] for m in team}
        self._tail_index = {_name_tail(m["name"]): m["name"] for m in team}
        for m in team:
            dn = (m.get("display_name") or "").strip()
            if dn:
                self._tail_index[_name_tail(dn)] = m["name"]

    @classmethod
    def empty(cls, team: List[Dict[str, Any]], full_day_hours: float = 7.5) -> "CapacityMap":
        return cls({}, team, full_day_hours)

    def _resolve_name(self, name: str) -> str:
        key = name.strip().lower()
        if key in self._name_index:
            return self._name_index[key]

        norm = _normalize_name_key(name)
        if norm in self._norm_index:
            return self._norm_index[norm]

        tail = _name_tail(name)
        if tail in self._tail_index:
            return self._tail_index[tail]

        for m in self._team:
            mn = m["name"].lower()
            if key == mn or key in mn or mn in key:
                return m["name"]
            dn = (m.get("display_name") or "").lower()
            if dn and (key == dn or key in dn or dn in key):
                return m["name"]
        return name.strip()

    def capacity(self, name: str, day: date) -> Optional[float]:
        resolved = self._resolve_name(name)
        day_data = self._data.get(resolved) or self._data.get(name.strip())
        if not day_data:
            return None
        return day_data.get(day.isoformat())

    def is_on_leave(self, name: str, day: date) -> bool:
        cap = self.capacity(name, day)
        return cap is not None and cap == 0

    def required_hours(self, name: str, day: date, fallback: float) -> float:
        cap = self.capacity(name, day)
        if cap is None:
            return fallback
        if cap == 0:
            return 0.0
        return round(cap / FULL_DAY_UNIT * self._full_day_hours, 2)

    def leave_label(self, name: str, day: date) -> str:
        cap = self.capacity(name, day)
        if cap is None:
            return ""
        if cap == 0:
            return "nghỉ"
        if cap < FULL_DAY_UNIT:
            return "nửa ngày"
        return ""

    def on_leave_for_date(self, day: date) -> List[Dict[str, Any]]:
        result = []
        for m in self._team:
            name = m["name"]
            cap = self.capacity(name, day)
            if cap is None:
                continue
            label = self.leave_label(name, day)
            if label:
                result.append({
                    "name": name,
                    "position": m.get("position", ""),
                    "capacity": cap,
                    "label": label,
                })
        return result


class CapacityScraper(BaseScraper):

    def __init__(self):
        super().__init__()
        self.parent_url = self.cfg.daily_parent_url
        self.team = self.load_team()
        self.full_day_hours = self.cfg.logwork_min_hours

    def get_missing_users(self, target_date: Optional[date] = None) -> List[Dict]:
        return []

    def fetch_capacity_map(
        self,
        reference_date: Optional[date] = None,
    ) -> Optional[CapacityMap]:
        """Fetch và parse bảng capacity. Trả None nếu không parse được."""
        if reference_date is None:
            reference_date = today_vn()

        if not self.parent_url:
            logger.warning("[Capacity] INTERNAL_DAILY_PARENT_URL chưa cấu hình")
            return self._load_snapshot()

        if not self.ensure_logged_in():
            logger.warning("[Capacity] Đăng nhập thất bại")
            return self._load_snapshot()

        parent_id = self.parent_url.split("/")[-1].split("?")[0]
        base = self.cfg.base_url.rstrip("/")
        print_url = f"{base}/HtmlDocument/Print/{parent_id}"

        resp = self.get(print_url)
        if not resp or self._is_session_expired(resp):
            if self._relogin():
                resp = self.get(print_url)
            if not resp or self._is_session_expired(resp):
                logger.warning("[Capacity] Không lấy được Print HTML")
                return self._load_snapshot()

        cmap = self._parse_capacity_from_html(resp.text, reference_date)
        if cmap and cmap._data:
            self._save_snapshot(cmap._data)
            logger.info(f"[Capacity] Parsed {len(cmap._data)} members")
            return cmap

        logger.warning("[Capacity] Không tìm thấy bảng capacity trong Print HTML")
        return self._load_snapshot()

    @staticmethod
    def _unescape_html_fragment(fragment: str) -> str:
        return (
            fragment.replace('\\"', '"')
            .replace("\\/", "/")
            .replace("\\n", "\n")
        )

    def _parse_capacity_from_html(
        self,
        html: str,
        reference_date: date,
    ) -> Optional[CapacityMap]:
        from bs4 import BeautifulSoup

        ref_col = f"{reference_date.day:02d}/{reference_date.month:02d}"
        if reference_date.day < 10:
            ref_col_alt = f"{reference_date.day}/{reference_date.month:02d}"
        else:
            ref_col_alt = ref_col

        best_data: Optional[Dict[str, Dict[str, float]]] = None
        best_score = -1

        for match in re.finditer(r"<table[\s\S]*?</table>", html, re.I):
            frag = self._unescape_html_fragment(match.group())
            parsed = self._parse_capacity_table_fragment(frag, reference_date)
            if not parsed:
                continue

            header_cols = parsed.get("_header_cols", [])
            score = len(header_cols)
            # Ưu tiên cao nhất: bảng có khoảng ngày CHỨA reference_date
            # (bền với cuối tuần/ngày không phải cột, tránh chọn nhầm bảng sprint cũ).
            min_d, max_d = parsed.get("_min_date"), parsed.get("_max_date")
            if min_d and max_d and min_d <= reference_date <= max_d:
                score += 1000
            if ref_col in header_cols or ref_col_alt in header_cols:
                score += 100
            if best_score < score:
                best_score = score
                best_data = parsed["data"]

        if best_data:
            return CapacityMap(best_data, self.team, self.full_day_hours)
        return None

    def _parse_capacity_table_fragment(
        self,
        table_html: str,
        reference_date: date,
    ) -> Optional[Dict[str, Any]]:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(table_html, "html.parser")
        table = soup.find("table")
        if not table:
            return None

        header_row = table.find("tr")
        if not header_row:
            return None

        cols = header_row.find_all(["th", "td"])
        header_texts = [c.get_text(strip=True) for c in cols]
        if not header_texts or not re.search(r"member", header_texts[0], re.I):
            return None

        header_joined = " ".join(header_texts).lower()
        if re.search(r"hôm qua|hôm nay|blocker|adhoc", header_joined):
            return None

        date_cols: Dict[int, date] = {}
        header_col_labels: List[str] = []
        for i, text in enumerate(header_texts[1:], start=1):
            if DATE_COL_PATTERN.match(text):
                d = self._parse_dd_mm(text, reference_date.year)
                if d:
                    date_cols[i] = d
                    header_col_labels.append(text)

        if len(date_cols) < 2:
            return None

        data: Dict[str, Dict[str, float]] = {}
        for row in table.find_all("tr")[1:]:
            cells = row.find_all(["td", "th"])
            if not cells:
                continue
            name = cells[0].get_text(strip=True)
            if not name:
                continue
            resolved = self._resolve_team_name(name)
            day_map: Dict[str, float] = {}
            for col_idx, d in date_cols.items():
                if col_idx >= len(cells):
                    continue
                raw = cells[col_idx].get_text(strip=True)
                try:
                    val = float(raw) if raw else 0.0
                except ValueError:
                    continue
                day_map[d.isoformat()] = val
            if day_map:
                data[resolved] = day_map

        if not data:
            return None

        all_dates = list(date_cols.values())
        return {
            "data": data,
            "_header_cols": header_col_labels,
            "_min_date": min(all_dates),
            "_max_date": max(all_dates),
        }

    def _resolve_team_name(self, name: str) -> str:
        cmap = CapacityMap({}, self.team, self.full_day_hours)
        return cmap._resolve_name(name)

    @staticmethod
    def _parse_dd_mm(text: str, year: int) -> Optional[date]:
        try:
            day_s, month_s = text.split("/")
            return date(year, int(month_s), int(day_s))
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _save_snapshot(data: Dict[str, Dict[str, float]]) -> None:
        CAPACITY_SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "saved_at": datetime.now().isoformat(),
            "members": data,
        }
        with open(CAPACITY_SNAPSHOT, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    def _load_snapshot(self) -> Optional[CapacityMap]:
        if not CAPACITY_SNAPSHOT.exists():
            return None
        try:
            with open(CAPACITY_SNAPSHOT, encoding="utf-8") as f:
                payload = json.load(f)
            data = payload.get("members", {})
            if data:
                logger.info("[Capacity] Dùng snapshot cache")
                return CapacityMap(data, self.team, self.full_day_hours)
        except Exception as e:
            logger.warning(f"[Capacity] Load snapshot error: {e}")
        return None
