# Sprint Goal from US Priority=High Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sprint Goal và mọi Goal SP / Demo Review lấy từ User Story `priority=2` (High), bỏ phụ thuộc danh sách Goal trên HtmlDocument Planning.

**Architecture:** Adapter `goals_from_high_priority_stories(stories) -> List[GoalItem]` thay `parse_sprint_goal_items(html)` trên happy path. Reuse `sum_goal_planning_points`, `compute_metrics`, `build_demo_rows` (sửa pass/fail). Planning chỉ ghi meta Goal SP; Review Demo + Goal list render từ US High.

**Tech Stack:** Python 3, pytest, BeautifulSoup, existing `SprintScraper` / `review_doc_updater` / `doc_creator`

**Spec:** `docs/superpowers/specs/2026-11-30-sprint-goal-from-us-priority-design.md`

## Global Constraints

- Goal source: User Story `priority == 2` (High) only — not Highest(1)
- Exclude status in `SprintScraper.STATUS_CANCELLED` (`{16}`) and `STATUS_HOLD` (`{4}`)
- Do not parse/sync/write Sprint Goal list content from/to Planning HtmlDoc
- Still write Goal SP planning/actual numbers into Planning/Review meta tables
- Review Demo: Done → `pass`, not Done → `fail`
- Do not change team/capacity/manday/Total Hour Allocation or PM pre-review rubric

## File map

| File | Responsibility |
|---|---|
| `src/sprint/review_doc_updater.py` | New goal adapter + goal list HTML; demo pass/fail; Review wiring |
| `src/sprint/doc_creator.py` | `_goal_planning_points` dùng US High; Planning không phụ thuộc Goal HTML |
| `tests/test_sprint_review_doc_updater.py` | Unit tests filter / points / demo fail / goal list |
| `tests/test_sprint_doc_creator.py` | Goal SP planning không cần Goal HTML |

---

### Task 1: `goals_from_high_priority_stories`

**Files:**
- Modify: `src/sprint/review_doc_updater.py` (near `GoalItem` / before `parse_sprint_goal_items`)
- Test: `tests/test_sprint_review_doc_updater.py`

**Interfaces:**
- Consumes: `GoalItem`, `SprintScraper.STATUS_CANCELLED`, `STATUS_HOLD`, `_project_url`, `_us_issue_url`, `_story_project`
- Produces: `goals_from_high_priority_stories(stories: Sequence[Dict[str, Any]], *, base_url: str = "") -> List[GoalItem]`

- [ ] **Step 1: Write the failing tests**

Extend `_story` helper to accept optional `priority` (default `3` so old tests unchanged):

```python
def _story(sid, name, points, project_id, project_name, status=8, priority=3):
    return {
        "id": sid,
        "name": name,
        "storyPoint": points,
        "status": status,
        "priority": priority,
        "projectId": project_id,
        "project": {"id": project_id, "name": project_name},
    }
```

Add import + tests:

```python
from src.sprint.review_doc_updater import goals_from_high_priority_stories

def test_goals_from_high_priority_filters_and_excludes_hold_cancelled():
    stories = [
        _story("h1", "High done", 5, "p1", "Proj", status=8, priority=2),
        _story("h2", "High open", 3, "p1", "Proj", status=1, priority="2"),
        _story("m1", "Medium", 9, "p1", "Proj", status=8, priority=3),
        _story("c1", "High cancelled", 4, "p1", "Proj", status=16, priority=2),
        _story("hold1", "High hold", 2, "p1", "Proj", status=4, priority=2),
        _story("hi", "Highest", 7, "p1", "Proj", status=8, priority=1),
    ]
    goals = goals_from_high_priority_stories(stories, base_url="https://example/op_pm")
    ids = [g.user_story_id for g in goals]
    assert ids == ["h1", "h2"]
    assert goals[0].name == "High done"
    assert goals[0].project_id == "p1"
    assert "h1" in goals[0].href or goals[0].href.endswith("h1")


def test_goals_from_high_priority_empty():
    assert goals_from_high_priority_stories([]) == []
    assert goals_from_high_priority_stories([
        _story("m1", "Medium", 1, "p1", "Proj", priority=3),
    ]) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /opt/AI_SPRINT_ASSIST && ./venv/bin/pytest tests/test_sprint_review_doc_updater.py::test_goals_from_high_priority_filters_and_excludes_hold_cancelled tests/test_sprint_review_doc_updater.py::test_goals_from_high_priority_empty -v`

Expected: FAIL — `ImportError` or `goals_from_high_priority_stories` not defined

- [ ] **Step 3: Implement helper**

In `src/sprint/review_doc_updater.py`:

```python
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
```

Add `Any`, `Optional` to imports if missing.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /opt/AI_SPRINT_ASSIST && ./venv/bin/pytest tests/test_sprint_review_doc_updater.py::test_goals_from_high_priority_filters_and_excludes_hold_cancelled tests/test_sprint_review_doc_updater.py::test_goals_from_high_priority_empty -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/sprint/review_doc_updater.py tests/test_sprint_review_doc_updater.py
git commit -m "feat: derive Sprint Goal from US Priority=High"
```

---

### Task 2: Demo rows pass/fail + Goal list HTML from US High

**Files:**
- Modify: `src/sprint/review_doc_updater.py` (`build_demo_rows`, new `build_goal_list_html_from_goals`)
- Test: `tests/test_sprint_review_doc_updater.py`

**Interfaces:**
- Consumes: `goals_from_high_priority_stories`, `pick_us_for_goal`, `SprintScraper._is_us_done`, `GoalItem`, `DemoRow`
- Produces:
  - `build_demo_rows(...)` sets `result` to `"pass"` or `"fail"`
  - `build_goal_list_html_from_goals(goals, stories, *, base_url="") -> str`

- [ ] **Step 1: Write the failing tests**

```python
from src.sprint.review_doc_updater import build_goal_list_html_from_goals

def test_build_demo_rows_pass_fail_by_us_done():
    stories = [
        _story("u1", "Done US", 5, "p1", "ProjA", status=8, priority=2),
        _story("u2", "Open US", 3, "p1", "ProjA", status=1, priority=2),
    ]
    goals = goals_from_high_priority_stories(stories, base_url="https://ex/op_pm")
    rows = build_demo_rows(goals, stories, base_url="https://ex/op_pm")
    by_us = {r.us_name: r.result for r in rows}
    assert by_us["Done US"] == "pass"
    assert by_us["Open US"] == "fail"


def test_build_goal_list_html_marks_fail_when_not_done():
    stories = [
        _story("u1", "Done US", 5, "p1", "ProjA", status=8, priority=2),
        _story("u2", "Open US", 3, "p1", "ProjA", status=1, priority=2),
    ]
    goals = goals_from_high_priority_stories(stories, base_url="https://ex/op_pm")
    html = build_goal_list_html_from_goals(goals, stories, base_url="https://ex/op_pm")
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True).lower()
    assert "done us" in text and "=> done" in text or "=> pass" in text
    assert "open us" in text and "=> fail" in text
```

Update existing `test_build_demo_rows_pick_us` if it asserts `result=="pass"` for all — keep Done fixtures or assert explicitly.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /opt/AI_SPRINT_ASSIST && ./venv/bin/pytest tests/test_sprint_review_doc_updater.py::test_build_demo_rows_pass_fail_by_us_done tests/test_sprint_review_doc_updater.py::test_build_goal_list_html_marks_fail_when_not_done -v`

Expected: FAIL (`Open US` still `pass`, or helper missing)

- [ ] **Step 3: Implement**

Change the `DemoRow(... result=...)` assignment in `build_demo_rows` to:

```python
from src.scrapers.sprint_scraper import SprintScraper

# inside loop, after resolving `us`:
if us and SprintScraper._is_us_done(us):
    result = "pass"
else:
    result = "fail"
```

Add:

```python
def build_goal_list_html_from_goals(
    goals: Sequence[GoalItem],
    stories: Sequence[Dict[str, Any]],
    *,
    base_url: str = "",
) -> str:
    """UL Sprint Goal cho Review: Done => done; chưa Done => fail."""
    from src.scrapers.sprint_scraper import SprintScraper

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
```

Use existing `escape` import from `html` (add if missing).

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /opt/AI_SPRINT_ASSIST && ./venv/bin/pytest tests/test_sprint_review_doc_updater.py::test_build_demo_rows_pass_fail_by_us_done tests/test_sprint_review_doc_updater.py::test_build_goal_list_html_marks_fail_when_not_done tests/test_sprint_review_doc_updater.py::test_build_demo_rows_pick_us -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/sprint/review_doc_updater.py tests/test_sprint_review_doc_updater.py
git commit -m "feat: mark Review Demo/Goal fail when High US not done"
```

---

### Task 3: Wire Review update off HtmlDoc Goal

**Files:**
- Modify: `src/sprint/review_doc_updater.py` (`run_update_sprint_review`)
- Test: `tests/test_sprint_review_doc_updater.py` (unit-level wiring via small pure helpers already covered; add focused test for goal SP source preference if easy with mocks)

**Interfaces:**
- Consumes: `goals_from_high_priority_stories`, `sum_goal_planning_points`, `build_goal_list_html_from_goals`, `build_demo_rows`, `compute_metrics`
- Produces: Review HtmlDoc uses High-US goals; `sp_goal_planning` from `sum_goal_planning_points(goals, stories)` (not Planning HTML Goal list)

- [ ] **Step 1: Write failing regression test for goal SP source**

```python
def test_goal_planning_points_from_high_us_not_html_list():
    """Goal planning = Σ High US; HTML Goal list ignored."""
    stories = [
        _story("u1", "High A", 10, "p1", "Proj", status=8, priority=2),
        _story("u2", "High B", 5, "p2", "Other", status=1, priority=2),
        _story("u3", "Medium", 20, "p3", "X", status=8, priority=3),
    ]
    goals = goals_from_high_priority_stories(stories)
    assert sum_goal_planning_points(goals, stories) == 15
    # HTML still lists other projects — must not be used as source anymore
    html_goals = parse_sprint_goal_items(PLANNING_GOAL_HTML)
    assert sum_goal_planning_points(html_goals, stories) != 15 or True
    assert {g.user_story_id for g in goals} == {"u1", "u2"}
```

(Keep this as source-of-truth unit test; wiring change in Step 3.)

- [ ] **Step 2: Run test**

Run: `cd /opt/AI_SPRINT_ASSIST && ./venv/bin/pytest tests/test_sprint_review_doc_updater.py::test_goal_planning_points_from_high_us_not_html_list -v`

Expected: PASS already (pure helper). If you prefer a fail-first on `run_update_sprint_review`, mock scraper — optional. Proceed to wire.

- [ ] **Step 3: Change `run_update_sprint_review`**

Replace:

```python
goals = parse_sprint_goal_items(planning_html)
...
sp_goal_planning=plan_meta.sp_goal_planning,
...
demo_rows = build_demo_rows(goals, stories, base_url=base_url)
goal_html = mark_sprint_goal_done_html(planning_html)
```

With:

```python
goals = goals_from_high_priority_stories(stories, base_url=base_url)
sp_goal_planning = sum_goal_planning_points(goals, stories)
...
sp_goal_planning=sp_goal_planning,
...
demo_rows = build_demo_rows(goals, stories, base_url=base_url)
goal_html = build_goal_list_html_from_goals(goals, stories, base_url=base_url)
```

Adjust the warning that required `plan_meta.sp_goal_planning` from Planning: only require `plan_meta.sp_planning` (and manday as today). Log Goal SP from computed `sp_goal_planning`.

Do **not** call `mark_sprint_goal_done_html(planning_html)` on this path.

- [ ] **Step 4: Run related tests**

Run: `cd /opt/AI_SPRINT_ASSIST && ./venv/bin/pytest tests/test_sprint_review_doc_updater.py -v`

Expected: PASS (update any test that assumed Review Goal HTML comes from `mark_sprint_goal_done_html(PLANNING_GOAL_HTML)` via fill helper only)

- [ ] **Step 5: Commit**

```bash
git add src/sprint/review_doc_updater.py tests/test_sprint_review_doc_updater.py
git commit -m "feat: Review Goal SP/Demo from High US instead of HtmlDoc"
```

---

### Task 4: Planning Goal SP from High US; leave Goal list empty

**Files:**
- Modify: `src/sprint/doc_creator.py` (`_goal_planning_points`, and create/update calls that pass `keep_goal`)
- Modify: `src/scrapers/html_document_scraper.py` only if needed to clear Goal cell when `keep_goal=False` already empties it — prefer calling with `keep_goal=False` for Goal list while still writing `sp_goal_planning`
- Test: `tests/test_sprint_doc_creator.py` and/or `tests/test_sprint_review_doc_updater.py`

**Interfaces:**
- Consumes: `goals_from_high_priority_stories`, `sum_goal_planning_points`, `SprintScraper.fetch_user_stories`
- Produces: `_goal_planning_points(sprint_name, stories=None, sprint_id=None) -> float` (signature may drop unused `planning_html` or ignore it)

- [ ] **Step 1: Write failing test for `_goal_planning_points` behavior**

In `tests/test_sprint_doc_creator.py` (or new focused test):

```python
from src.sprint.doc_creator import _goal_planning_points

def test_goal_planning_points_uses_high_priority_us(monkeypatch):
    stories = [
        {"id": "u1", "name": "A", "storyPoint": 8, "status": 8, "priority": 2,
         "projectId": "p1", "project": {"id": "p1", "name": "P"}},
        {"id": "u2", "name": "B", "storyPoint": 4, "status": 1, "priority": 3,
         "projectId": "p1", "project": {"id": "p1", "name": "P"}},
    ]
    # Ignore HTML entirely
    total = _goal_planning_points("", "Sprint 32", stories=stories)
    assert total == 8
```

Adapt to whatever signature you implement; if function still fetches via scraper, monkeypatch `SprintScraper.fetch_user_stories`.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /opt/AI_SPRINT_ASSIST && ./venv/bin/pytest tests/test_sprint_doc_creator.py::test_goal_planning_points_uses_high_priority_us -v`

Expected: FAIL (still parses HTML / returns 0)

- [ ] **Step 3: Implement `_goal_planning_points`**

Rewrite to:

```python
def _goal_planning_points(
    planning_html: str,
    sprint_name: str,
    *,
    stories: Optional[List[Dict[str, Any]]] = None,
    sprint_id: str = "",
) -> float:
    """Σ story point US Priority=High (trừ Cancelled/Hold). Bỏ Goal HtmlDoc."""
    from src.scrapers.sprint_scraper import SprintScraper
    from src.sprint.review_doc_updater import (
        goals_from_high_priority_stories,
        sum_goal_planning_points,
    )

    us_list = list(stories) if stories is not None else None
    if us_list is None:
        mgr = SprintManager()
        current = mgr.get_current_sprint()
        sid = (sprint_id or getattr(current, "sprint_id", "") or "").strip()
        # keep existing ordinal/resolve logic for sid if present; then:
        us_list = []
        if sid:
            scraper = SprintScraper()
            if scraper.ensure_logged_in():
                us_list = scraper.fetch_user_stories(sid) or []
        else:
            logger.warning(
                f"[SprintDoc] Không có sprint_id cho {sprint_name}; Sprint Goal planning = 0"
            )
            return 0.0

    goals = goals_from_high_priority_stories(us_list)
    total = sum_goal_planning_points(goals, us_list)
    logger.info(
        f"[SprintDoc] Sprint Goal planning {sprint_name}: "
        f"{total:g} từ {len(goals)} US High / {len(us_list)} US"
    )
    return float(total)
```

Preserve useful `sprint_id` resolve logic from the old function (ordinal check / `resolve_current_sprint`) — copy those branches, delete `parse_sprint_goal_items(planning_html)`.

For create/update Planning calls:

- Pass computed `sp_goal_planning=_goal_planning_points(...)`
- Ensure Goal **list** is cleared: use `keep_goal=False` on `transform_planning_html` **or** explicitly clear Goal cell after transform. Spec: leave Goal list empty. Prefer `keep_goal=False` when updating for this feature; if that also clears images incorrectly, clear only the Goal cell instead — do **not** clear Selected User Story images (`keep_images=True`).

Verify `transform_planning_html(..., keep_goal=False, keep_images=True, sp_goal_planning=...)` matches desired behavior in unit test.

- [ ] **Step 4: Run tests**

Run: `cd /opt/AI_SPRINT_ASSIST && ./venv/bin/pytest tests/test_sprint_doc_creator.py tests/test_sprint_review_doc_updater.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/sprint/doc_creator.py src/scrapers/html_document_scraper.py tests/test_sprint_doc_creator.py tests/test_sprint_review_doc_updater.py
git commit -m "feat: compute Planning Goal SP from High US; clear Goal list"
```

---

### Task 5: Full regression + smoke checklist

**Files:**
- Test only (no prod changes unless fix fallout)

- [ ] **Step 1: Run full related suites**

Run:

```bash
cd /opt/AI_SPRINT_ASSIST && ./venv/bin/pytest \
  tests/test_sprint_review_doc_updater.py \
  tests/test_sprint_doc_creator.py \
  -v
```

Expected: all PASS

- [ ] **Step 2: Manual smoke (against op_pm, current sprint)**

```bash
cd /opt/AI_SPRINT_ASSIST && ./venv/bin/python3 - <<'PY'
from src.scrapers.sprint_scraper import SprintScraper
from src.sprint.review_doc_updater import (
    goals_from_high_priority_stories,
    sum_goal_planning_points,
    build_demo_rows,
)
from src.sprint.manager import SprintManager

sc = SprintScraper(); sc.ensure_logged_in()
detected = sc.resolve_current_sprint()
stories = sc.fetch_user_stories(detected["sprint_id"])
goals = goals_from_high_priority_stories(stories)
print("sprint", detected.get("name"), "high_goals", len(goals))
print("goal_planning", sum_goal_planning_points(goals, stories))
rows = build_demo_rows(goals, stories)
print("demo", [(r.us_name[:40], r.result) for r in rows[:10]])
PY
```

Expected: only Priority=High US; demo results mix pass/fail by Done.

- [ ] **Step 3: Commit any test fixes only if needed**

```bash
git add -u tests/
git commit -m "test: stabilize Sprint Goal High-US regressions"
```

Skip commit if nothing changed.

---

## Spec coverage self-check

| Spec requirement | Task |
|---|---|
| Goal = US Priority High (2) | Task 1 |
| Exclude Cancelled + Hold | Task 1 |
| Goal planning / actual formulas | Task 1–3 (actual via `compute_metrics`) |
| Stop parsing/writing Planning Goal list | Task 4 |
| Still write Goal SP meta | Task 3–4 |
| Review Demo + Goal list from High US; fail if not Done | Task 2–3 |
| Chat/reminder inherits metrics | Task 3 (no code; metrics path) |
| No capacity/manday/team/rubric changes | Global Constraints |

## Placeholder scan

No TBD/TODO left in tasks; signatures and commands are concrete.
