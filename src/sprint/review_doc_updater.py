"""
Cập nhật section Sprint Review trên HtmlDocument.

Điền: Sprint Infomation + Demo Result + Sprint Goal (template Sprint 23).
Chạy thủ công qua --test / Chat / API.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from html import escape
from typing import Any, Dict, List, Optional, Sequence, Tuple

from bs4 import BeautifulSoup, NavigableString, Tag
from loguru import logger

from src.scrapers.html_document_scraper import (
    HtmlDocumentScraper,
    classify_child_kind,
)
from src.scrapers.sprint_scraper import SprintScraper
from src.sprint.manager import SprintManager, should_sync_op_pm_sprint, sprint_ordinal
from src.sprint.reviewer import _is_bug_task, resolve_sprint_ref
from src.utils.schedule_utils import get_workdays_in_range, today_vn

FULL_DAY_HOURS = 8.0
PROJECT_DETAIL_RE = re.compile(r"/Project/Detail/([0-9a-fA-F-]{36})", re.I)
# Goal thường link /Issue?PId=... (không có /Project/Detail/)
PROJECT_PID_QUERY_RE = re.compile(r"[?&]PId=([0-9a-fA-F-]{36})", re.I)
USER_STORY_RE = re.compile(
    r"(?:UStory=|/UserStory/)([0-9a-fA-F-]{36})",
    re.I,
)


@dataclass
class GoalItem:
    name: str
    project_id: str = ""
    user_story_id: str = ""
    href: str = ""
    sub_texts: List[str] = field(default_factory=list)
    li_html: str = ""


@dataclass
class DemoRow:
    project: str
    us_name: str
    scenario: str
    result: str = "pass"
    note: str = ""
    project_url: str = ""
    us_url: str = ""


@dataclass
class PlanningMetaNumbers:
    """Số liệu lấy nguyên từ bảng Sprint Planning (không tính lại từ US)."""
    sp_planning: Optional[float] = None
    sp_goal_planning: Optional[float] = None
    manday_planning: Optional[float] = None
    team_summary: str = ""
    start_date: str = ""
    end_date: str = ""


@dataclass
class SprintInfoMetrics:
    start_date: str = ""
    end_date: str = ""
    team_summary: str = ""
    sp_planning: float = 0.0
    sp_actual: float = 0.0
    sp_goal_planning: float = 0.0
    sp_goal_actual: float = 0.0
    manday_planning: float = 0.0
    manday_actual: float = 0.0
    bugs: int = 0
    productivity: str = ""
    defect_rate: str = ""


@dataclass
class UpdateSprintReviewResult:
    ok: bool
    sprint_name: str = ""
    editor_url: str = ""
    metrics: Dict[str, Any] = field(default_factory=dict)
    demo_rows: int = 0
    error: str = ""


# ---------------------------------------------------------------------------
# Parse helpers
# ---------------------------------------------------------------------------

def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def _story_point(story: Dict[str, Any]) -> float:
    try:
        return float(story.get("storyPoint") or 0)
    except (TypeError, ValueError):
        return 0.0


def _story_project(story: Dict[str, Any]) -> Tuple[str, str]:
    proj = story.get("project") if isinstance(story.get("project"), dict) else {}
    pid = (story.get("projectId") or (proj.get("id") if proj else "") or "").strip()
    pname = ((proj.get("name") if proj else "") or "").strip()
    return pid, pname


def _parse_number_cell(raw: str) -> Optional[float]:
    """Parse '160 Points' / '74.5' / '130' → float."""
    text = (raw or "").replace(",", ".").strip()
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _label_is_sp_goal_planning(label: str) -> bool:
    if "goal" not in label:
        return False
    if "story point" not in label and "sp" not in label:
        return False
    return "planing" in label or "planning" in label


def _label_is_sp_planning(label: str) -> bool:
    if "goal" in label:
        return False
    if (
        "story point" not in label
        and "commited point" not in label
        and "committed point" not in label
    ):
        return False
    return (
        "planing" in label
        or "planning" in label
        or "commited" in label
        or "committed" in label
    )


def parse_planning_meta_numbers(html: str) -> PlanningMetaNumbers:
    """
    Đọc nguyên số từ bảng meta Sprint Planning (không Σ US):
    - Ngày bắt đầu / kết thúc
    - Tổng số story point planning
    - Tổng số story point Sprint Goal planing
    - Tổng số Manday planing
    - Tổng số thành viên
    """
    out = PlanningMetaNumbers()
    if not html:
        return out
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table"):
        for row in table.find_all("tr"):
            cells = row.find_all(["td", "th"])
            if len(cells) < 2:
                continue
            label = _norm(cells[0].get_text(" ", strip=True)).rstrip(":")
            value = cells[1].get_text(" ", strip=True)
            if label in ("ngày bắt đầu", "start date", "start") or label.startswith("ngày bắt đầu"):
                if value:
                    out.start_date = value
                continue
            if label in ("ngày kết thúc", "end date", "end") or label.startswith("ngày kết thúc"):
                if value:
                    out.end_date = value
                continue
            if _label_is_sp_goal_planning(label):
                num = _parse_number_cell(value)
                if num is not None:
                    out.sp_goal_planning = num
                continue
            if "manday planing" in label or "manday planning" in label:
                num = _parse_number_cell(value)
                if num is not None:
                    out.manday_planning = num
                continue
            if _label_is_sp_planning(label):
                num = _parse_number_cell(value)
                if num is not None:
                    out.sp_planning = num
                continue
            if "thành viên" in label or "team member" in label:
                if value and value not in ("\xa0",):
                    out.team_summary = value

    plain = _norm(soup.get_text(" ", strip=True))
    if out.sp_planning is None:
        m = re.search(r"tổng số story point planning\s+(\d+(?:[.,]\d+)?)", plain)
        if m:
            out.sp_planning = _parse_number_cell(m.group(1))
    if out.sp_goal_planning is None:
        m = re.search(
            r"tổng số story point sprint goal plan+ing\s+(\d+(?:[.,]\d+)?)",
            plain,
        )
        if m:
            out.sp_goal_planning = _parse_number_cell(m.group(1))
    return out


def extract_sprint_goal_cell(html: str) -> Optional[Tag]:
    """Tìm nội dung ô/heading Sprint Goal trong Planning HTML."""
    if not html:
        return None
    soup = BeautifulSoup(html, "html.parser")

    # 1) Bảng meta: hàng label đúng "Sprint Goal" (không phải "... Sprint Goal planing")
    for table in soup.find_all("table"):
        for row in table.find_all("tr"):
            cells = row.find_all(["td", "th"])
            if len(cells) < 2:
                continue
            label = cells[0].get_text(" ", strip=True).lower().rstrip(":")
            if label == "sprint goal":
                return cells[1]

    # 2) Heading <p><strong>Sprint Goal:</strong></p> + sibling ul
    for p in soup.find_all("p"):
        text = p.get_text(" ", strip=True).lower().rstrip(":")
        if text == "sprint goal":
            sib = p.find_next_sibling()
            while sib is not None:
                if getattr(sib, "name", None) in ("ul", "ol"):
                    return sib
                if getattr(sib, "name", None) == "p":
                    t2 = sib.get_text(" ", strip=True)
                    if t2 and t2 != "\xa0":
                        break
                sib = sib.find_next_sibling()
    return None


PRIORITY_HIGH = 2


def _normalize_priority(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def goals_from_high_priority_stories(
    stories: Sequence[Dict[str, Any]],
    *,
    base_url: str = "",
) -> List[GoalItem]:
    """Sprint Goal = US Priority=High, trừ Cancelled/Hold."""
    from src.scrapers.sprint_scraper import SprintScraper

    excluded = SprintScraper.STATUS_CANCELLED | SprintScraper.STATUS_HOLD
    goals: List[GoalItem] = []
    for story in stories:
        if _normalize_priority(story.get("priority")) != PRIORITY_HIGH:
            continue
        if story.get("status") in excluded:
            continue
        sid = (story.get("id") or "").strip()
        pid, _pname = _story_project(story)
        if not pid:
            pid = (story.get("projectId") or "").strip()
        name = (story.get("name") or "").strip() or sid
        href = _us_issue_url(base_url, pid, sid) if sid else _project_url(base_url, pid)
        goals.append(
            GoalItem(
                name=name,
                project_id=pid,
                user_story_id=sid,
                href=href,
            )
        )
    return goals


def parse_sprint_goal_items(html: str) -> List[GoalItem]:
    """Parse top-level Sprint Goal items từ Planning HTML."""
    cell = extract_sprint_goal_cell(html)
    if cell is None:
        return []

    root_ul = cell if cell.name in ("ul", "ol") else cell.find(["ul", "ol"])
    if root_ul is None:
        # Plain text fallback
        text = cell.get_text(" ", strip=True)
        return [GoalItem(name=text)] if text else []

    items: List[GoalItem] = []
    for li in root_ul.find_all("li", recursive=False):
        link = li.find("a", href=True)
        href = (link.get("href") or "").strip() if link else ""
        name = (link.get_text(" ", strip=True) if link else "") or ""
        if not name:
            # text trước nested ul
            parts = []
            for child in li.children:
                if getattr(child, "name", None) in ("ul", "ol"):
                    break
                parts.append(child.get_text(" ", strip=True) if hasattr(child, "get_text") else str(child).strip())
            name = re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()
            name = re.sub(r"\s*=>\s*(done|pass)\s*$", "", name, flags=re.I).strip()

        project_id = ""
        us_id = ""
        m = PROJECT_DETAIL_RE.search(href)
        if m:
            project_id = m.group(1)
        else:
            m_pid = PROJECT_PID_QUERY_RE.search(href)
            if m_pid:
                project_id = m_pid.group(1)
            m2 = USER_STORY_RE.search(href)
            if m2:
                us_id = m2.group(1)

        sub_texts: List[str] = []
        nested = li.find(["ul", "ol"])
        if nested:
            for sub_li in nested.find_all("li", recursive=False):
                t = sub_li.get_text(" ", strip=True)
                if t:
                    sub_texts.append(t)

        if name:
            items.append(
                GoalItem(
                    name=name,
                    project_id=project_id,
                    user_story_id=us_id,
                    href=href,
                    sub_texts=sub_texts,
                    li_html=str(li),
                )
            )
    return items


def sum_capacity_hours_from_html(html: str, *, year: Optional[int] = None) -> float:
    """
    Σ giờ capacity từ bảng Member × ngày trong Planning.

    Cap theo lịch: T2–T6 ≤ 8h, T7 ≤ 4h (ô ghi nhầm 8 vào T7 không được cộng thừa).
    Nghỉ phép (0) / nửa ngày (4) vẫn lấy theo ô.
    """
    if not html:
        return 0.0
    y = year or today_vn().year
    soup = BeautifulSoup(html, "html.parser")
    total = 0.0
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        headers = [c.get_text(strip=True).lower() for c in rows[0].find_all(["th", "td"])]
        if not any(re.search(r"member|thành viên", h) for h in headers):
            continue
        # Cột ngày (dd/mm) → date + trần giờ theo lịch
        date_cols: List[Tuple[int, Optional[date], float]] = []
        for i, h in enumerate(headers):
            m = re.match(r"^(\d{1,2})/(\d{1,2})$", h.strip())
            if not m:
                continue
            day_i, month_i = int(m.group(1)), int(m.group(2))
            try:
                d = date(y, month_i, day_i)
                day_cap = HtmlDocumentScraper.capacity_for_day(d)
            except ValueError:
                d = None
                day_cap = FULL_DAY_HOURS
            date_cols.append((i, d, day_cap))
        if not date_cols:
            continue
        for row in rows[1:]:
            cells = row.find_all(["td", "th"])
            for idx, _d, day_cap in date_cols:
                if idx >= len(cells):
                    continue
                raw = cells[idx].get_text(" ", strip=True).replace(",", ".")
                if not raw or raw in ("-", "—", "\xa0"):
                    continue
                try:
                    hours = float(raw)
                except ValueError:
                    continue
                if hours <= 0:
                    continue
                total += min(hours, day_cap)
        if total > 0:
            return total
    return 0.0


def manday_from_capacity_html(html: str, *, year: Optional[int] = None) -> float:
    """
    Manday theo ngày công từ bảng capacity Member × DD/MM.

    Ô capacity lưu giờ (8 = 1 ngày, 4 = 0.5 ngày T7) → Σ(ô đã cap lịch) / 8.
    Không dùng logwork hours.
    """
    hours = sum_capacity_hours_from_html(html, year=year)
    if hours <= 0:
        return 0.0
    return round(hours / FULL_DAY_HOURS, 2)


def format_md(value: float) -> str:
    """74.5 hoặc 74."""
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.1f}".rstrip("0").rstrip(".") if "." in f"{value:.1f}" else f"{value:.1f}"


def format_number(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:g}"


def format_ratio_clean(numer: float, denom: float) -> str:
    """Productivity / Defect Rate: '2.32( 145/74)'."""
    if denom <= 0:
        return f"0.00( {format_number(numer)}/0)"
    ratio = round(float(numer) / float(denom), 2)
    return f"{ratio:.2f}( {format_number(numer)}/{format_md(denom)})"


def build_demo_scenario(us_name: str) -> str:
    """Heuristic ngắn từ tên US — không LLM."""
    name = (us_name or "").strip()
    if not name:
        return ""
    # As a … I want … so that …
    m = re.search(r"i want\s+(.+?)(?:\s+so that\b|$)", name, re.I)
    if m:
        return m.group(1).strip()[:120]
    # … cần … để …
    m = re.search(r"cần\s+(.+?)(?:\s+để\b|$)", name, re.I)
    if m:
        return m.group(1).strip()[:120]
    # Update / Bổ sung / User muốn …
    for prefix in ("update ", "bổ sung ", "user muốn ", "người dùng muốn "):
        if name.lower().startswith(prefix):
            return name[len(prefix):].strip()[:120]
    return name[:120]


def stories_for_goal(
    goal: GoalItem,
    stories: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """US thuộc một goal item (project id / us id / tên)."""
    if goal.user_story_id:
        return [s for s in stories if (s.get("id") or "") == goal.user_story_id]

    matched: List[Dict[str, Any]] = []
    gname = _norm(goal.name)
    for s in stories:
        pid, pname = _story_project(s)
        if goal.project_id and pid == goal.project_id:
            matched.append(s)
            continue
        if gname and pname and (
            gname == _norm(pname)
            or gname in _norm(pname)
            or _norm(pname) in gname
        ):
            matched.append(s)
            continue
        # Goal là tên US (không có project link)
        if gname and _norm(s.get("name") or "") == gname:
            matched.append(s)
    return matched


def sum_goal_planning_points(
    goals: Sequence[GoalItem],
    stories: Sequence[Dict[str, Any]],
) -> float:
    """Σ story point của mọi US thuộc project/US trong Sprint Goal (kể cả chưa Done)."""
    seen: set = set()
    total = 0.0
    for goal in goals:
        for story in stories_for_goal(goal, stories):
            sid = story.get("id") or ""
            if sid and sid in seen:
                continue
            if sid:
                seen.add(sid)
            total += _story_point(story)
    return total


def pick_us_for_goal(
    goal: GoalItem,
    stories: Sequence[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    matched = stories_for_goal(goal, stories)
    if not matched:
        return None
    done = [s for s in matched if SprintScraper._is_us_done(s)]
    return (done or matched)[0]


def compute_metrics(
    *,
    start: date,
    end: date,
    team_summary: str,
    stories: Sequence[Dict[str, Any]],
    tasks: Sequence[Dict[str, Any]],
    goals: Sequence[GoalItem],
    manday_planning: float,
    manday_actual: float,
    sp_planning: Optional[float] = None,
    sp_goal_planning: Optional[float] = None,
    planning_start: str = "",
    planning_end: str = "",
) -> SprintInfoMetrics:
    # Actual tính từ US op_pm; SP planning / Goal planning CHỈ từ Sprint Planning.
    sp_actual = sum(_story_point(s) for s in stories if SprintScraper._is_us_done(s))

    goal_stories: List[Dict[str, Any]] = []
    seen: set = set()
    for g in goals:
        for s in stories_for_goal(g, stories):
            sid = s.get("id") or ""
            if sid and sid in seen:
                continue
            if sid:
                seen.add(sid)
            goal_stories.append(s)

    sp_goal_actual = sum(
        _story_point(s) for s in goal_stories if SprintScraper._is_us_done(s)
    )

    bugs = sum(1 for t in tasks if _is_bug_task(t))
    md_act = manday_actual if manday_actual > 0 else 0.0

    final_sp_planning = float(sp_planning) if sp_planning is not None else 0.0
    final_sp_goal_planning = (
        float(sp_goal_planning) if sp_goal_planning is not None else 0.0
    )

    return SprintInfoMetrics(
        start_date=planning_start or HtmlDocumentScraper.format_planning_date(start),
        end_date=planning_end or HtmlDocumentScraper.format_planning_date(end),
        team_summary=team_summary,
        sp_planning=final_sp_planning,
        sp_actual=sp_actual,
        sp_goal_planning=final_sp_goal_planning,
        sp_goal_actual=sp_goal_actual,
        manday_planning=manday_planning,
        manday_actual=manday_actual,
        bugs=bugs,
        productivity=format_ratio_clean(sp_actual, md_act),
        defect_rate=format_ratio_clean(float(bugs), md_act),
    )


def _project_url(base: str, project_id: str) -> str:
    if not base or not project_id:
        return ""
    return f"{base.rstrip('/')}/Project/Detail/{project_id}"


def _us_issue_url(base: str, project_id: str, us_id: str) -> str:
    if not base or not us_id:
        return ""
    if project_id:
        return f"{base.rstrip('/')}/UserStory/Issue?PId={project_id}&UStory={us_id}"
    return f"{base.rstrip('/')}/UserStory/QuickView/{us_id}"


def build_demo_rows(
    goals: Sequence[GoalItem],
    stories: Sequence[Dict[str, Any]],
    *,
    base_url: str = "",
) -> List[DemoRow]:
    rows: List[DemoRow] = []
    for g in goals:
        us = pick_us_for_goal(g, stories)
        project_id = g.project_id
        project_url = g.href if g.href and "/Project/Detail/" in g.href else ""
        us_url = ""
        if us:
            us_name = (us.get("name") or "").strip()
            scenario = build_demo_scenario(us_name)
            pid, _ = _story_project(us)
            if not project_id:
                project_id = pid
            if not project_url:
                project_url = _project_url(base_url, project_id)
            us_url = _us_issue_url(base_url, project_id or pid, us.get("id") or "")
        else:
            us_name = g.sub_texts[0] if g.sub_texts else ""
            scenario = build_demo_scenario(us_name or g.name)
            if not project_url:
                project_url = _project_url(base_url, project_id) if project_id else (g.href or "")
            if g.user_story_id:
                us_url = g.href if "UserStory" in (g.href or "") else _us_issue_url(
                    base_url, project_id, g.user_story_id
                )
                if not us_name:
                    us_name = g.name
        if us and SprintScraper._is_us_done(us):
            result = "pass"
        else:
            result = "fail"
        rows.append(
            DemoRow(
                project=g.name,
                us_name=us_name,
                scenario=scenario,
                result=result,
                note="",
                project_url=project_url,
                us_url=us_url,
            )
        )
    return rows


def build_goal_list_html_from_goals(
    goals: Sequence[GoalItem],
    stories: Sequence[Dict[str, Any]],
    *,
    base_url: str = "",
) -> str:
    """UL Sprint Goal cho Review: Done => done; chưa Done => fail."""
    if not goals:
        return '<ul style="list-style-type:disc;"><li>&nbsp;</li></ul>'

    items: List[str] = []
    for g in goals:
        us = pick_us_for_goal(g, stories)
        done = bool(us and SprintScraper._is_us_done(us))
        marker = "done" if done else "fail"
        label = escape(g.name or "")
        href = (g.href or "").strip()
        if href:
            inner = f'<a href="{escape(href)}">{label}</a>'
        else:
            inner = label
        items.append(f"<li>{inner} =&gt; {marker}</li>")
    return (
        '<ul style="list-style-type:disc;">'
        + "".join(items)
        + "</ul>"
    )


def mark_sprint_goal_done_html(planning_html: str) -> str:
    """Copy list Sprint Goal và gắn ' => done' vào mỗi top-level item."""
    cell = extract_sprint_goal_cell(planning_html)
    if cell is None:
        return '<ul style="list-style-type:disc;"><li>&nbsp;</li></ul>'

    fragment = BeautifulSoup(f"<div>{cell.decode_contents()}</div>", "html.parser")
    wrapper = fragment.find("div")
    root = None
    if cell.name in ("ul", "ol"):
        root = BeautifulSoup(str(cell), "html.parser").find(["ul", "ol"])
    elif wrapper is not None:
        root = wrapper.find(["ul", "ol"])

    if root is None:
        text = cell.get_text(" ", strip=True)
        return (
            f'<ul style="list-style-type:disc;">'
            f"<li>{escape(text)} =&gt; done</li></ul>"
        )

    for li in root.find_all("li", recursive=False):
        for tag in li.find_all(["s", "strike", "mark"]):
            tag.unwrap()

        flat = li.get_text(" ", strip=True)
        if re.search(r"=>\s*(done|pass)\b", flat, re.I):
            continue

        marker = NavigableString(" => done")
        nested = None
        for child in list(li.children):
            if getattr(child, "name", None) in ("ul", "ol"):
                nested = child
                break
        link = li.find("a")
        if link is not None and (nested is None or link.find_parent("li") is li):
            # chỉ lấy link thuộc li (không trong nested)
            top_link = None
            for child in li.children:
                if getattr(child, "name", None) == "a":
                    top_link = child
                    break
                if isinstance(child, Tag) and child.name not in ("ul", "ol"):
                    a = child.find("a")
                    if a:
                        top_link = a
                        break
            if top_link is not None:
                top_link.insert_after(marker)
            elif nested is not None:
                nested.insert_before(marker)
            else:
                li.append(marker)
        elif nested is not None:
            nested.insert_before(marker)
        else:
            li.append(marker)

    if not root.get("style"):
        root["style"] = "list-style-type:disc;"
    return str(root)


# ---------------------------------------------------------------------------
# HTML builders / patchers
# ---------------------------------------------------------------------------

_INFO_LABELS = [
    ("ngày bắt đầu", "start_date"),
    ("ngày kết thúc", "end_date"),
    ("thành viên", "team_summary"),
    ("tổng số thành viên", "team_summary"),
    # productivity trước velocity — label có chữ "Velocity" trong ngoặc
    ("productivity", "productivity"),
    ("defect rate", "defect_rate"),
    ("sprint goal planing", "sp_goal_planning"),
    ("sprint goal planning", "sp_goal_planning"),
    ("sprint goal actual", "sp_goal_actual"),
    ("story point planning", "sp_planning"),
    ("story point actual", "sp_actual"),
    ("manday planing", "manday_planning"),
    ("manday planning", "manday_planning"),
    ("manday actual", "manday_actual"),
    ("bugs", "bugs"),
]


def _metric_value(metrics: SprintInfoMetrics, key: str) -> str:
    raw = getattr(metrics, key, "")
    if key in (
        "sp_planning", "sp_actual", "sp_goal_planning", "sp_goal_actual",
    ):
        return format_number(float(raw or 0))
    if key in ("manday_planning", "manday_actual"):
        return format_md(float(raw or 0))
    if key == "bugs":
        return str(int(raw or 0))
    return str(raw or "")


def build_info_table_html(metrics: SprintInfoMetrics) -> str:
    rows = [
        ("Ngày bắt đầu", metrics.start_date),
        ("Ngày kết thúc", metrics.end_date),
        ("Tổng số thành viên", metrics.team_summary),
        ("Tổng số story point planning", format_number(metrics.sp_planning)),
        ("Tổng số story point actual (Velocity)", format_number(metrics.sp_actual)),
        ("Tổng số story point Sprint Goal planing", format_number(metrics.sp_goal_planning)),
        ("Tổng số story point Sprint Goal actual", format_number(metrics.sp_goal_actual)),
        ("Tổng số Manday planing", format_md(metrics.manday_planning)),
        ("Tổng số Manday actual", format_md(metrics.manday_actual)),
        ("Tổng số Bugs phát sinh trong Sprint", str(metrics.bugs)),
        ("Productivity (Velocity/Total MD actual)", metrics.productivity),
        ("Defect Rate (Number of Bug in Sprint/ Total MD actual)", metrics.defect_rate),
    ]
    parts = ['<figure class="table"><table>', "<tbody>"]
    for label, value in rows:
        parts.append(
            "<tr>"
            f"<td><strong>{escape(label)}</strong></td>"
            f"<td>{escape(value)}</td>"
            "</tr>"
        )
    parts.extend(["</tbody>", "</table>", "</figure>"])
    return "".join(parts)


def build_demo_table_html(rows: Sequence[DemoRow]) -> str:
    headers = [
        "Project (Tên Project",
        "US (Tên US)",
        "Demo Scenario",
        "Kết quả Demo",
        "Note (Ví dụ demo qua mock API, …)",
    ]
    parts = [
        '<figure class="table"><table>',
        "<tbody>",
        "<tr>" + "".join(f"<td><strong>{escape(h)}</strong></td>" for h in headers) + "</tr>",
    ]

    def _cell_link(text: str, url: str) -> str:
        if url and text:
            return f'<a href="{escape(url, quote=True)}">{escape(text)}</a>'
        return escape(text) if text else ""

    for r in rows:
        parts.append(
            "<tr>"
            f"<td>{_cell_link(r.project, r.project_url)}</td>"
            f"<td>{_cell_link(r.us_name, r.us_url)}</td>"
            f"<td>{escape(r.scenario)}</td>"
            f"<td>{escape(r.result)}</td>"
            f"<td>{escape(r.note) if r.note else ''}</td>"
            "</tr>"
        )
    if not rows:
        parts.append("<tr>" + "<td>&nbsp;</td>" * 5 + "</tr>")
    parts.extend(["</tbody>", "</table>", "</figure>"])
    return "".join(parts)


def _find_section_heading(soup: BeautifulSoup, *needles: str) -> Optional[Tag]:
    for p in soup.find_all("p"):
        t = _norm(p.get_text(" ", strip=True)).rstrip(":")
        for n in needles:
            if t == n or t.startswith(n):
                return p
    return None


def _replace_after_heading_until(
    heading: Tag,
    new_html: str,
    *,
    stop_headings: Sequence[str],
) -> None:
    """Xóa sibling sau heading cho tới heading tiếp theo, chèn new_html."""
    stop = {_norm(s).rstrip(":") for s in stop_headings}
    sib = heading.find_next_sibling()
    while sib is not None:
        nxt = sib.find_next_sibling()
        name = getattr(sib, "name", None)
        if name == "p":
            t = _norm(sib.get_text(" ", strip=True)).rstrip(":")
            if t in stop or any(t.startswith(s) for s in stop if s):
                break
        sib.decompose()
        sib = nxt

    frag = BeautifulSoup(new_html, "html.parser")
    nodes = list(frag.contents)
    insert_at = heading
    for node in nodes:
        insert_at.insert_after(node)
        insert_at = node


def fill_review_html(
    existing_html: str,
    metrics: SprintInfoMetrics,
    demo_rows: Sequence[DemoRow],
    goal_list_html: str,
) -> str:
    """Điền/ vá HTML Review hiện tại; rebuild skeleton nếu thiếu heading."""
    info_html = build_info_table_html(metrics)
    demo_html = build_demo_table_html(demo_rows)
    goal_block = f"<ul style=\"list-style-type:disc;\">{goal_list_html}</ul>" if not goal_list_html.strip().startswith("<ul") else goal_list_html

    soup = BeautifulSoup(existing_html or "", "html.parser")
    info_h = _find_section_heading(soup, "sprint infomation", "sprint information")
    demo_h = _find_section_heading(soup, "demo result")
    goal_h = _find_section_heading(soup, "sprint goal")

    if not info_h or not demo_h or not goal_h:
        # Rebuild full skeleton (giữ Remark nếu có)
        remark_html = ""
        remark_h = _find_section_heading(soup, "remark")
        if remark_h:
            bits = [str(remark_h)]
            sib = remark_h.find_next_sibling()
            while sib is not None:
                nxt = sib.find_next_sibling()
                if getattr(sib, "name", None) == "p":
                    t = _norm(sib.get_text(" ", strip=True)).rstrip(":")
                    if t.startswith("sprint goal") or t.startswith("demo") or t.startswith("sprint info"):
                        break
                bits.append(str(sib))
                sib = nxt
            remark_html = "".join(bits)
        else:
            remark_html = (
                "<p><strong>Remark:</strong> Các note cần lưu ý sau buổi sprint review</p>"
                "<p>&nbsp;</p>"
            )

        return (
            "<p><strong>Sprint Infomation</strong></p>"
            f"{info_html}"
            "<p><strong>Demo Result</strong></p>"
            f"{demo_html}"
            f"{remark_html}"
            "<p><strong>Sprint Goal:</strong></p>"
            f"{goal_block}"
        )

    # Patch bảng info: nếu sibling đầu là table/figure → fill cells; else replace
    info_sib = info_h.find_next_sibling()
    info_table = None
    if info_sib:
        if getattr(info_sib, "name", None) == "table":
            info_table = info_sib
        elif getattr(info_sib, "name", None) == "figure":
            info_table = info_sib.find("table")

    if info_table is not None:
        _fill_info_table(info_table, metrics)
    else:
        _replace_after_heading_until(
            info_h,
            info_html,
            stop_headings=("demo result", "remark", "sprint goal"),
        )

    _replace_after_heading_until(
        demo_h,
        demo_html,
        stop_headings=("remark", "sprint goal", "sprint infomation", "sprint information"),
    )
    _replace_after_heading_until(
        goal_h,
        goal_block,
        stop_headings=("demo result", "remark", "sprint infomation", "sprint information"),
    )
    return str(soup)


def _fill_info_table(table: Tag, metrics: SprintInfoMetrics) -> None:
    for row in table.find_all("tr"):
        cells = row.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        label = cells[0].get_text(" ", strip=True).lower()
        value_cell = cells[1]
        for needle, key in _INFO_LABELS:
            if needle in label:
                value_cell.clear()
                value_cell.append(_metric_value(metrics, key))
                break


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def _parse_iso(d: str) -> Optional[date]:
    if not d:
        return None
    try:
        return datetime.strptime(d[:10], "%Y-%m-%d").date()
    except Exception:
        return None


def _fallback_manday_planning(members: int, start: date, end: date) -> float:
    """Fallback manday (ngày): Σ capacity_ngày / 8 × số member."""
    workdays = get_workdays_in_range(start, end)
    hours = 0.0
    for d in workdays:
        hours += HtmlDocumentScraper.capacity_for_day(d)
    return round(members * hours / FULL_DAY_HOURS, 2) if members else round(hours / FULL_DAY_HOURS, 2)


def _resolve_sprint_meta(mgr: SprintManager, current, target_name: str) -> Dict[str, str]:
    """Tìm sprint_id / dates theo tên từ current rồi history sprints.json."""
    target = target_name.strip().lower()

    def _from_sprint(s) -> Dict[str, str]:
        return {
            "sprint_id": getattr(s, "sprint_id", "") or "",
            "sprint_name": getattr(s, "name", "") or target_name,
            "sprint_detail_url": getattr(s, "sprint_detail_url", "") or "",
            "start_date": getattr(s, "start_date", "") or "",
            "end_date": getattr(s, "end_date", "") or "",
        }

    if (current.name or "").strip().lower() == target and current.sprint_id:
        local_n = sprint_ordinal(current.name or "")
        cached_n = sprint_ordinal(getattr(current, "op_pm_name", "") or "")
        if local_n is None or cached_n is None or local_n == cached_n:
            return _from_sprint(current)

    # History (mới nhất trước)
    history = list(reversed(mgr.get_sprint_history()))
    for s in history:
        if (s.name or "").strip().lower() == target and s.sprint_id:
            return _from_sprint(s)

    # Current cùng tên nhưng thiếu id → thử resolve_sprint_ref
    if (current.name or "").strip().lower() == target:
        try:
            ref = resolve_sprint_ref(
                sprint_id=current.sprint_id or "",
                sprint_url=current.sprint_detail_url or "",
            )
            if ref.get("sprint_id"):
                return {
                    "sprint_id": ref["sprint_id"],
                    "sprint_name": target_name,
                    "sprint_detail_url": ref.get("sprint_detail_url") or "",
                    "start_date": ref.get("start_date") or current.start_date or "",
                    "end_date": ref.get("end_date") or current.end_date or "",
                }
        except ValueError:
            pass
        meta = _from_sprint(current)
        if meta["sprint_id"]:
            return meta

    # History cùng tên dù thiếu id (vẫn lấy dates)
    for s in history:
        if (s.name or "").strip().lower() == target:
            return _from_sprint(s)

    return {
        "sprint_id": "",
        "sprint_name": target_name,
        "sprint_detail_url": "",
        "start_date": "",
        "end_date": "",
    }


def run_update_sprint_review(
    *,
    sprint_name: str = "",
    reply_to: str = "none",
    force: bool = False,
) -> UpdateSprintReviewResult:
    """
    Entry: điền Sprint Review HtmlDocument cho sprint hiện tại (hoặc tên chỉ định).

    force: hiện luôn ghi đè (giữ param cho API); chạy thủ công nên luôn update.
    """
    _ = force  # luôn ghi đè khi gọi thủ công
    cfg_parent = ""
    try:
        from config import get_config
        cfg_parent = get_config().internal.daily_parent_url or ""
    except Exception:
        pass

    if not cfg_parent:
        return UpdateSprintReviewResult(ok=False, error="INTERNAL_DAILY_PARENT_URL chưa cấu hình")

    mgr = SprintManager()
    current = mgr.get_current_sprint()
    target_name = (sprint_name or current.name or "").strip()
    if not target_name:
        return UpdateSprintReviewResult(ok=False, error="Không xác định được tên sprint")

    # Chỉ auto-sync khi đang update đúng sprint hiện tại (không đụng khi sửa sprint cũ)
    if (current.name or "").strip().lower() == target_name.strip().lower():
        try:
            detected = SprintScraper().resolve_current_sprint()
            if should_sync_op_pm_sprint(current, detected):
                mgr.sync_op_pm_sprint(detected)
                current = mgr.get_current_sprint()
                logger.info(
                    f"[ReviewDoc] Synced op_pm sprint {detected.get('name')} "
                    f"id={str(detected.get('sprint_id') or '')[:8]}..."
                )
        except Exception as e:
            logger.warning(f"[ReviewDoc] Auto-detect sprint_id: {e}")

    # Resolve op_pm sprint id + dates theo tên (current hoặc history)
    meta = _resolve_sprint_meta(mgr, current, target_name)
    if not meta.get("sprint_id"):
        return UpdateSprintReviewResult(
            ok=False,
            sprint_name=target_name,
            error="Không xác định được sprint_id. Kiểm tra current_sprint.json / sprints.json.",
        )

    start = _parse_iso(meta.get("start_date") or "")
    end = _parse_iso(meta.get("end_date") or "")
    if not start or not end:
        return UpdateSprintReviewResult(
            ok=False, sprint_name=target_name, error="Thiếu start/end date của sprint"
        )

    sid = meta["sprint_id"]

    # --- HtmlDocument: planning + review ---
    doc = HtmlDocumentScraper()
    try:
        navs = doc.fetch_nav_tree()
    except Exception as e:
        return UpdateSprintReviewResult(ok=False, sprint_name=target_name, error=f"Nav tree: {e}")

    folder = HtmlDocumentScraper.find_sprint_section(navs, target_name)
    if not folder:
        return UpdateSprintReviewResult(
            ok=False,
            sprint_name=target_name,
            error=f"Không tìm thấy folder HtmlDocument '{target_name}'",
        )

    children = HtmlDocumentScraper.list_child_sections(navs, folder)
    planning = next((c for c in children if classify_child_kind(c) == "planning"), None)
    review = next((c for c in children if classify_child_kind(c) == "review"), None)
    if not review or not review.html_section_id:
        return UpdateSprintReviewResult(
            ok=False, sprint_name=target_name, error="Không tìm thấy section Sprint Review"
        )

    planning_html = ""
    if planning and planning.html_section_id:
        try:
            planning_html = doc.fetch_section_content(
                planning.html_section_id, planning.id
            ).detail_html or ""
        except Exception as e:
            logger.warning(f"[ReviewDoc] Không đọc Planning: {e}")

    try:
        review_content = doc.fetch_section_content(review.html_section_id, review.id)
        review_html = review_content.detail_html or ""
    except Exception as e:
        return UpdateSprintReviewResult(
            ok=False, sprint_name=target_name, error=f"Không đọc Review: {e}"
        )

    plan_meta = parse_planning_meta_numbers(planning_html)
    logger.info(
        f"[ReviewDoc] Planning meta SP={plan_meta.sp_planning} "
        f"Goal(html)={plan_meta.sp_goal_planning} MD={plan_meta.manday_planning} "
        f"dates={plan_meta.start_date}->{plan_meta.end_date}"
    )
    if plan_meta.sp_planning is None:
        logger.warning(
            "[ReviewDoc] Không đọc được SP planning từ Sprint Planning "
            f"(sp={plan_meta.sp_planning}). Không fallback Σ US."
        )
    team_summary = plan_meta.team_summary or HtmlDocumentScraper.summarize_team_roles()
    members = HtmlDocumentScraper.load_team_member_names()

    # Manday: theo ngày công (8h = 1 ngày), không dùng logwork hours.
    # Ô planning là số đã chốt. Bảng Member × ngày là kế hoạch đầu sprint;
    # cộng lại bảng khi bảng không được sửa sẽ ra số khác (Sprint 28: 102 vs 98).
    # Actual chỉ thấp hơn planning khi PM hạ ô capacity (0 = nghỉ phát sinh).
    cap_manday = manday_from_capacity_html(planning_html, year=start.year)
    if plan_meta.manday_planning is not None:
        manday_planning = float(plan_meta.manday_planning)
    elif cap_manday > 0:
        manday_planning = cap_manday
    else:
        manday_planning = _fallback_manday_planning(len(members), start, end)

    if cap_manday > 0 and manday_planning > 0:
        manday_actual = min(cap_manday, manday_planning)
    elif cap_manday > 0:
        manday_actual = cap_manday
    else:
        manday_actual = manday_planning
    logger.info(
        f"[ReviewDoc] Manday planning={manday_planning} actual={manday_actual} "
        f"(capacity_capped)"
    )

    # --- op_pm US/tasks ---
    scraper = SprintScraper()
    stories: List[Dict[str, Any]] = []
    tasks: List[Dict[str, Any]] = []
    try:
        if not scraper.ensure_logged_in():
            return UpdateSprintReviewResult(
                ok=False, sprint_name=target_name, error="Đăng nhập op_pm thất bại"
            )
        detail_url = meta.get("sprint_detail_url") or ""
        if detail_url:
            scraper.get(detail_url)
        stories = scraper.fetch_user_stories(sid)
        tasks = scraper.fetch_sprint_tasks(sid, stories=stories)
    except Exception as e:
        return UpdateSprintReviewResult(
            ok=False, sprint_name=target_name, error=f"Scrape US/task: {e}"
        )

    base_url = ""
    try:
        from config import get_config
        base_url = get_config().internal.base_url or ""
    except Exception:
        pass

    goals = goals_from_high_priority_stories(stories, base_url=base_url)
    sp_goal_planning = sum_goal_planning_points(goals, stories)
    logger.info(
        f"[ReviewDoc] Goal SP planning (High US)={sp_goal_planning} "
        f"goals={len(goals)}"
    )

    metrics = compute_metrics(
        start=start,
        end=end,
        team_summary=team_summary,
        stories=stories,
        tasks=tasks,
        goals=goals,
        manday_planning=manday_planning,
        manday_actual=manday_actual,
        sp_planning=plan_meta.sp_planning,
        sp_goal_planning=sp_goal_planning,
        planning_start=plan_meta.start_date,
        planning_end=plan_meta.end_date,
    )
    demo_rows = build_demo_rows(goals, stories, base_url=base_url)
    goal_html = build_goal_list_html_from_goals(goals, stories, base_url=base_url)
    new_html = fill_review_html(review_html, metrics, demo_rows, goal_html)

    upd = doc.update_section(
        review.html_section_id,
        review.id,
        new_html,
        title=review_content.title or "Sprint Review",
    )
    if not upd.ok:
        return UpdateSprintReviewResult(
            ok=False,
            sprint_name=target_name,
            error=f"Update section thất bại: {upd.message}",
        )

    editor_url = doc.editor_url(review.id)
    result = UpdateSprintReviewResult(
        ok=True,
        sprint_name=target_name,
        editor_url=editor_url,
        metrics={
            "sp_planning": metrics.sp_planning,
            "sp_actual": metrics.sp_actual,
            "sp_goal_planning": metrics.sp_goal_planning,
            "sp_goal_actual": metrics.sp_goal_actual,
            "manday_planning": metrics.manday_planning,
            "manday_actual": metrics.manday_actual,
            "bugs": metrics.bugs,
            "productivity": metrics.productivity,
            "defect_rate": metrics.defect_rate,
            "goals": len(goals),
        },
        demo_rows=len(demo_rows),
    )
    _notify(result, reply_to)
    return result


def _notify(result: UpdateSprintReviewResult, reply_to: str) -> None:
    if reply_to not in ("pm", "group"):
        return
    try:
        from src.bot.google_chat import GoogleChatBot

        msg = (
            f"✅ *Đã cập nhật Sprint Review*\n\n"
            f"Sprint: *{result.sprint_name}*\n"
            f"Demo rows: {result.demo_rows}\n"
            f"SP: {result.metrics.get('sp_actual')}/{result.metrics.get('sp_planning')} "
            f"(Goal {result.metrics.get('sp_goal_actual')}/{result.metrics.get('sp_goal_planning')})\n"
            f"Bugs: {result.metrics.get('bugs')} | "
            f"MD: {result.metrics.get('manday_actual')}/{result.metrics.get('manday_planning')}\n"
            f"Link: {result.editor_url}"
        )
        bot = GoogleChatBot()
        if reply_to == "pm":
            bot.send_pm(msg)
        else:
            bot.send_group(msg)
    except Exception as e:
        logger.warning(f"[ReviewDoc] Notify failed: {e}")
