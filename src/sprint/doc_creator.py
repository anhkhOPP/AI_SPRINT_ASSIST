"""
Tạo bộ tài liệu sprint mới trong parent HtmlDocument.

Luồng:
1. Lấy sprint hiện tại từ SprintManager
2. Idempotent nếu đã tạo
3. Template = sprint gần nhất trong nav (hoặc override)
4. Copy member từ daily table của template
5. Mirror đủ mục: planning / kế hoạch / daily (từ T3) / review / retro
6. Daily (Sprint 31+): blockers + adhoc, default "không"; Planning/Review/Retro copy bảng từ mẫu;
   capacity (nếu có) mặc định 8 theo workdays mới
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from loguru import logger

from config import get_config
from src.scrapers.html_document_scraper import (
    DAILY_NAME_RE,
    SPRINT_NAME_RE,
    DocNavItem,
    HtmlDocumentScraper,
    classify_child_kind,
)
from src.sprint.manager import SprintManager
from src.utils.schedule_utils import get_workdays_in_range, today_vn


# Ngày làm việc đầu sprint (thường T2 planning) không điền daily → daily từ ngày thứ 2 trở đi (T3).
SKIP_FIRST_WORKDAY_FOR_DAILY = True


@dataclass
class SprintDocResult:
    ok: bool
    sprint_name: str = ""
    template_sprint: str = ""
    parent_url: str = ""
    sections_created: List[str] = field(default_factory=list)
    editor_url: str = ""
    nav_id: str = ""
    skipped: bool = False
    error: str = ""


def run_create_sprint_doc(
    *,
    template_sprint: str = "",
    force: bool = False,
    reply_to: str = "none",
    sprint_name: str = "",
) -> SprintDocResult:
    """
    Entry point cho scheduler / webhook / API.

    reply_to: pm|group|none — gửi thông báo sau khi xong.
    """
    cfg = get_config()
    mgr = SprintManager()
    sprint = mgr.get_current_sprint()
    target_name = (sprint_name or sprint.name or "").strip()
    if not target_name:
        return SprintDocResult(ok=False, error="Không xác định được tên sprint hiện tại")

    parent_url = cfg.internal.daily_parent_url
    if not parent_url:
        return SprintDocResult(
            ok=False,
            sprint_name=target_name,
            error="INTERNAL_DAILY_PARENT_URL chưa cấu hình",
        )

    # Idempotent
    if (
        not force
        and getattr(sprint, "sprint_doc_created_for", "") == target_name
        and getattr(sprint, "sprint_doc_editor_url", "")
    ):
        result = SprintDocResult(
            ok=True,
            sprint_name=target_name,
            template_sprint=getattr(sprint, "sprint_doc_template_used", ""),
            parent_url=parent_url,
            editor_url=sprint.sprint_doc_editor_url,
            skipped=True,
            sections_created=[],
        )
        _notify(result, reply_to)
        return result

    try:
        start = datetime.strptime(sprint.start_date, "%Y-%m-%d").date()
        end = datetime.strptime(sprint.end_date, "%Y-%m-%d").date()
    except Exception:
        return SprintDocResult(
            ok=False,
            sprint_name=target_name,
            error=f"Ngày sprint không hợp lệ: {sprint.start_date} - {sprint.end_date}",
        )

    workdays = get_workdays_in_range(start, end)
    daily_workdays = _daily_workdays(workdays, sprint_end=end)
    scraper = HtmlDocumentScraper(parent_url=parent_url)

    try:
        navs = scraper.fetch_nav_tree()
    except Exception as e:
        return SprintDocResult(ok=False, sprint_name=target_name, error=str(e))

    existing = scraper.find_sprint_section(navs, target_name)
    if existing and not force:
        editor = scraper.editor_url(existing.id)
        mgr.mark_sprint_doc_created(target_name, editor, template_used="")
        result = SprintDocResult(
            ok=True,
            sprint_name=target_name,
            parent_url=parent_url,
            editor_url=editor,
            nav_id=existing.id,
            skipped=True,
            error="",
        )
        result.sections_created = [c.name for c in scraper.list_child_sections(navs, existing)]
        _notify(result, reply_to)
        return result

    template = None
    if template_sprint.strip():
        template = scraper.find_sprint_section(navs, template_sprint.strip())
        if not template:
            return SprintDocResult(
                ok=False,
                sprint_name=target_name,
                error=f"Không tìm thấy sprint mẫu '{template_sprint}' trong document",
            )
    else:
        template = scraper.find_latest_sprint_section(navs, before_name=target_name)
        if not template:
            # fallback: latest overall
            template = scraper.find_latest_sprint_section(navs)

    if not template:
        return SprintDocResult(
            ok=False,
            sprint_name=target_name,
            error="Không tìm thấy sprint mẫu trong document",
        )

    children = scraper.list_child_sections(navs, template)
    logger.info(
        f"[SprintDoc] Template={template.name} children={len(children)} "
        f"→ create {target_name} workdays={len(workdays)} "
        f"daily_days={len(daily_workdays)} "
        f"(skip_first={SKIP_FIRST_WORKDAY_FOR_DAILY})"
    )

    members = HtmlDocumentScraper.load_team_member_names()
    if not members:
        return SprintDocResult(
            ok=False,
            sprint_name=target_name,
            template_sprint=template.name,
            error="team.json trống — không có member để tạo daily/planning",
        )
    team_summary = HtmlDocumentScraper.summarize_team_roles()
    logger.info(f"[SprintDoc] Members từ team.json: {len(members)} ({team_summary})")

    # Tạo folder sprint mới
    create_nav = scraper.create_nav_folder(name=target_name, parent_id="", ordinal=0)
    if not create_nav.ok or not create_nav.nav_id:
        return SprintDocResult(
            ok=False,
            sprint_name=target_name,
            template_sprint=template.name,
            error=f"Tạo folder thất bại: {create_nav.message}",
        )
    new_nav_id = create_nav.nav_id
    sections_created: List[str] = []

    try:
        ordinal = 1
        sprint_num = _sprint_num(target_name) or 0

        # Thứ tự cố định: kế hoạch → planning → daily → review → retro
        # (các mục "other"/"capacity" còn lại xếp sau planning, trước daily)
        by_kind: dict = {}
        for child in children:
            kind = classify_child_kind(child)
            by_kind.setdefault(kind, []).append(child)

        ordered_specs: List[tuple] = []  # (kind, child|None)

        for kind in ("plan_table", "planning", "capacity", "other"):
            for child in by_kind.get(kind, []):
                ordered_specs.append((kind, child))

        ordered_specs.append(("daily", None))

        for kind in ("review", "retro"):
            for child in by_kind.get(kind, []):
                ordered_specs.append((kind, child))

        dailies_emitted = False

        def _emit_dailies() -> None:
            nonlocal ordinal, dailies_emitted
            if dailies_emitted:
                return
            for i, day in enumerate(daily_workdays, start=1):
                title = scraper.format_daily_title(i, day)
                detail = scraper.build_daily_table_html(members)
                res = scraper.create_section(
                    title=title,
                    detail_html=detail,
                    doc_nav_id=new_nav_id,
                    ordinal=ordinal,
                )
                if not res.ok:
                    raise RuntimeError(f"Tạo daily '{title}' thất bại: {res.message}")
                sections_created.append(title)
                ordinal += 1
            dailies_emitted = True

        for kind, child in ordered_specs:
            if kind == "daily":
                _emit_dailies()
                continue

            assert child is not None
            title = _rename_for_new_sprint(child.name, template.name, target_name, sprint_num)
            if kind == "capacity":
                detail = scraper.build_capacity_table_html(members, workdays)
            elif kind == "planning":
                raw = _copy_section_detail(scraper, child, template.id)
                sid = (getattr(sprint, "sprint_id", "") or "").strip()
                detail = scraper.transform_planning_html(
                    raw,
                    start=start,
                    end=end,
                    members=members,
                    capacity_days=daily_workdays or workdays,
                    team_summary=team_summary,
                    keep_images=True,
                    sp_goal_planning=_goal_planning_points(
                        raw, target_name, sprint_id=sid
                    ),
                )
            elif kind == "review":
                raw = _copy_section_detail(scraper, child, template.id)
                detail = scraper.transform_review_html(
                    raw,
                    start=start,
                    end=end,
                    team_summary=team_summary,
                )
            elif kind == "retro":
                detail = scraper.build_retro_skeleton_html()
            elif kind in ("plan_table", "other"):
                detail = _copy_section_detail(scraper, child, template.id)
            else:
                detail = scraper.build_empty_placeholder_html()

            res = scraper.create_section(
                title=title,
                detail_html=detail,
                doc_nav_id=new_nav_id,
                ordinal=ordinal,
            )
            if not res.ok:
                raise RuntimeError(f"Tạo section '{title}' thất bại: {res.message}")
            sections_created.append(title)
            ordinal += 1

        # Template không có daily nào → vẫn tạo daily
        _emit_dailies()

    except Exception as e:
        logger.error(f"[SprintDoc] Lỗi giữa chừng, giữ folder {new_nav_id}: {e}")
        return SprintDocResult(
            ok=False,
            sprint_name=target_name,
            template_sprint=template.name,
            parent_url=parent_url,
            editor_url=scraper.editor_url(new_nav_id),
            nav_id=new_nav_id,
            sections_created=sections_created,
            error=str(e),
        )

    editor = scraper.editor_url(new_nav_id)
    mgr.mark_sprint_doc_created(target_name, editor, template_used=template.name)

    result = SprintDocResult(
        ok=True,
        sprint_name=target_name,
        template_sprint=template.name,
        parent_url=parent_url,
        sections_created=sections_created,
        editor_url=editor,
        nav_id=new_nav_id,
    )
    _notify(result, reply_to)
    return result


def run_update_sprint_planning(
    *,
    sprint_name: str = "",
    reply_to: str = "none",
    keep_goal: bool = False,
    keep_images: bool = True,
    keep_story_points: bool = False,
) -> SprintDocResult:
    """
    Refresh Sprint Planning trên HtmlDocument: ngày, team, capacity, manday.

    Mặc định xóa danh sách Sprint Goal (giữ ảnh Selected US).
    SP planning tính lại từ capacity.
    Sprint Goal planning = Σ story point US Priority High (không parse Goal HTML).
    """
    mgr = SprintManager()
    sprint = mgr.get_current_sprint()
    target_name = (sprint_name or sprint.name or "").strip()
    if not target_name:
        return SprintDocResult(ok=False, error="Không xác định được tên sprint")

    if (sprint.name or "").strip() != target_name:
        return SprintDocResult(
            ok=False,
            sprint_name=target_name,
            error=f"Sprint hiện tại là '{sprint.name}', không phải '{target_name}'",
        )

    try:
        start = datetime.strptime(sprint.start_date, "%Y-%m-%d").date()
        end = datetime.strptime(sprint.end_date, "%Y-%m-%d").date()
    except Exception:
        return SprintDocResult(
            ok=False, sprint_name=target_name, error="Thiếu start/end date của sprint"
        )

    members = HtmlDocumentScraper.load_team_member_names()
    team_summary = HtmlDocumentScraper.summarize_team_roles()
    if not members:
        return SprintDocResult(
            ok=False, sprint_name=target_name, error="team.json không có member"
        )

    workdays = get_workdays_in_range(start, end)
    capacity_days = _daily_workdays(workdays, sprint_end=end)
    if not capacity_days:
        capacity_days = workdays

    scraper = HtmlDocumentScraper()
    try:
        navs = scraper.fetch_nav_tree()
    except Exception as e:
        return SprintDocResult(ok=False, sprint_name=target_name, error=f"Nav tree: {e}")

    folder = HtmlDocumentScraper.find_sprint_section(navs, target_name)
    if not folder:
        return SprintDocResult(
            ok=False,
            sprint_name=target_name,
            error=f"Không tìm thấy folder HtmlDocument '{target_name}'",
        )

    children = HtmlDocumentScraper.list_child_sections(navs, folder)
    planning = next((c for c in children if classify_child_kind(c) == "planning"), None)
    if not planning or not planning.html_section_id:
        return SprintDocResult(
            ok=False, sprint_name=target_name, error="Không tìm thấy section Sprint Planning"
        )

    try:
        raw = (
            scraper.fetch_section_content(
                planning.html_section_id, planning.id
            ).detail_html
            or ""
        )
    except Exception as e:
        return SprintDocResult(
            ok=False, sprint_name=target_name, error=f"Không đọc Planning: {e}"
        )

    detail = scraper.transform_planning_html(
        raw,
        start=start,
        end=end,
        members=members,
        capacity_days=capacity_days,
        team_summary=team_summary,
        keep_goal=keep_goal,
        keep_images=keep_images,
        keep_story_points=keep_story_points,
        sp_goal_planning=_goal_planning_points(
            raw,
            target_name,
            sprint_id=(getattr(sprint, "sprint_id", "") or "").strip(),
        ),
    )
    upd = scraper.update_section(
        planning.html_section_id,
        planning.id,
        detail,
        title=planning.name,
    )
    if not upd.ok:
        return SprintDocResult(
            ok=False,
            sprint_name=target_name,
            editor_url=sprint.sprint_doc_editor_url or "",
            nav_id=folder.id,
            error=upd.message or "Update Planning thất bại",
        )

    committed = HtmlDocumentScraper.compute_committed_points(members, capacity_days)
    result = SprintDocResult(
        ok=True,
        sprint_name=target_name,
        editor_url=sprint.sprint_doc_editor_url or "",
        nav_id=folder.id,
        sections_created=[planning.name],
        template_sprint=f"SP={committed} MD_days={len(capacity_days)} members={len(members)}",
    )
    logger.info(
        f"[SprintDoc] Updated planning '{planning.name}' "
        f"dates={start}->{end} team={team_summary} "
        f"capacity_days={len(capacity_days)} committed={committed}"
    )
    _notify(result, reply_to)
    return result


def _goal_planning_points(
    planning_html: str,
    sprint_name: str,
    *,
    stories: Optional[List[Dict[str, Any]]] = None,
    sprint_id: str = "",
) -> float:
    """Σ story point US Priority=High (trừ Cancelled/Hold). Bỏ Goal HtmlDoc."""
    del planning_html  # không parse danh sách Goal từ HTML
    from src.scrapers.sprint_scraper import SprintScraper
    from src.sprint.manager import sprint_ordinal
    from src.sprint.review_doc_updater import (
        _resolve_sprint_meta,
        goals_from_high_priority_stories,
        sum_goal_planning_points,
    )

    us_list: Optional[List[Dict[str, Any]]] = list(stories) if stories is not None else None
    if us_list is None:
        mgr = SprintManager()
        current = mgr.get_current_sprint()
        meta = _resolve_sprint_meta(mgr, current, sprint_name)
        sid = (sprint_id or meta.get("sprint_id") or "").strip()
        target_n = sprint_ordinal(sprint_name)
        if sid:
            cached_n = sprint_ordinal(meta.get("sprint_name") or "") or sprint_ordinal(
                getattr(current, "op_pm_name", "") or ""
            )
            if target_n is not None and cached_n is not None and target_n != cached_n:
                sid = ""
        if not sid and target_n is not None:
            try:
                detected = SprintScraper().resolve_current_sprint()
            except Exception as e:
                logger.warning(f"[SprintDoc] Không resolve sprint cho Goal planning: {e}")
                detected = {}
            if sprint_ordinal(detected.get("name") or "") == target_n:
                sid = (detected.get("sprint_id") or "").strip()

        if not sid:
            logger.warning(
                f"[SprintDoc] Không có sprint_id cho {sprint_name}; Sprint Goal planning = 0"
            )
            return 0.0

        scraper = SprintScraper()
        us_list = []
        if scraper.ensure_logged_in():
            us_list = scraper.fetch_user_stories(sid) or []

    goals = goals_from_high_priority_stories(us_list)
    total = sum_goal_planning_points(goals, us_list)
    logger.info(
        f"[SprintDoc] Sprint Goal planning {sprint_name}: "
        f"{total:g} từ {len(goals)} US High / {len(us_list)} US"
    )
    return float(total)


def _daily_workdays(
    workdays: List[date],
    sprint_end: Optional[date] = None,
) -> List[date]:
    """
    Daily + List selected User Story:
    - Bỏ ngày làm việc đầu sprint (thường T2 planning)
    - Nếu ngày cuối sprint là T7 → cũng bỏ (không daily / không capacity cột T7 cuối)
    """
    if not workdays:
        return []
    days = list(workdays)
    if SKIP_FIRST_WORKDAY_FOR_DAILY and len(days) > 1:
        days = days[1:]
    elif SKIP_FIRST_WORKDAY_FOR_DAILY:
        days = []

    end = sprint_end
    if end is not None and end.weekday() == 5:  # Saturday
        days = [d for d in days if d != end]
    return days


def _copy_section_detail(
    scraper: HtmlDocumentScraper,
    child: DocNavItem,
    template_nav_id: str,
) -> str:
    """Copy HTML Detail từ section mẫu; fallback placeholder nếu đọc lỗi."""
    if not child.html_section_id:
        return scraper.build_empty_placeholder_html()
    try:
        content = scraper.fetch_section_content(child.html_section_id, template_nav_id)
        html = (content.detail_html or "").strip()
        if html:
            logger.info(
                f"[SprintDoc] Copy detail '{child.name}' "
                f"({len(html)} chars)"
            )
            return html
    except Exception as e:
        logger.warning(f"[SprintDoc] Copy '{child.name}' thất bại: {e}")
    return scraper.build_empty_placeholder_html()


def _extract_members(
    scraper: HtmlDocumentScraper,
    template: DocNavItem,
    children: List[DocNavItem],
) -> List[str]:
    # Ưu tiên daily cuối → daily đầu → capacity-like
    dailies = [c for c in children if classify_child_kind(c) == "daily" and c.html_section_id]
    candidates = list(reversed(dailies))
    candidates += [
        c for c in children
        if classify_child_kind(c) in ("capacity", "plan_table") and c.html_section_id
    ]

    for child in candidates:
        try:
            content = scraper.fetch_section_content(child.html_section_id, template.id)
            members = scraper.extract_members_from_html(content.detail_html)
            if members:
                logger.info(f"[SprintDoc] Members từ '{child.name}': {len(members)}")
                return members
        except Exception as e:
            logger.warning(f"[SprintDoc] Không đọc được '{child.name}': {e}")
    return []


def _sprint_num(name: str) -> Optional[int]:
    m = SPRINT_NAME_RE.match(name.strip())
    return int(m.group(1)) if m else None


def _rename_for_new_sprint(
    child_name: str,
    template_name: str,
    new_sprint_name: str,
    new_num: int,
) -> str:
    """Đổi 'Sprint Planing 23' → 'Sprint Planing 24' nếu có số sprint cũ."""
    name = child_name.strip()
    old_num = _sprint_num(template_name)
    if old_num is not None and new_num:
        # thay số cuối nếu trùng sprint cũ
        replaced = re.sub(
            rf"\b{old_num}\b",
            str(new_num),
            name,
            count=1,
        )
        if replaced != name:
            return replaced
        # Planning/Planing không có số → thêm số
        if re.search(r"plan+ing|planing", name, re.I) and not re.search(r"\d+", name):
            return f"{name} {new_num}"
    return name


def _notify(result: SprintDocResult, reply_to: str) -> None:
    if reply_to not in ("pm", "group"):
        return
    try:
        from src.bot.google_chat import GoogleChatBot
        from src.reminders.messages import MessageTemplates

        msg = MessageTemplates.sprint_doc_created(result)
        bot = GoogleChatBot()
        if reply_to == "pm":
            bot.send_pm(msg)
        else:
            bot.send_group(msg)
    except Exception as e:
        logger.warning(f"[SprintDoc] Notify failed: {e}")
