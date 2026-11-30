# Design: Sprint Goal từ User Story Priority=High

**Date:** 2026-11-30  
**Status:** Approved for planning  
**Approach:** Adapter Goal từ US (reuse `GoalItem` + metrics/demo hiện tại)

## Problem

Sprint Goal hiện lấy từ danh sách trong HtmlDocument (Planning). Nguồn này lệch thực tế op_pm và làm Goal SP planning/actual / Demo Review phụ thuộc HTML thủ công.

## Decision summary

| Chủ đề | Quyết định |
|---|---|
| Nguồn Goal | User Story `priority == 2` (High) |
| Loại trừ | Status Cancelled + Hold |
| HtmlDoc Goal list | Không parse / không đồng bộ / không ghi nội dung Goal list |
| Goal SP meta | Vẫn tính và ghi số trên Planning + Review |
| Review Demo + Goal list | Từ US High; chưa Done → **fail**, Done → **pass** |
| Highest (1) | Không tính (chỉ High=2) |

## Current state (as-is)

1. `parse_sprint_goal_items(planning_html)` → `List[GoalItem]`
2. `_goal_planning_points` / `sum_goal_planning_points` cộng SP US thuộc project/US trong Goal HTML
3. `compute_metrics` → `sp_goal_actual` từ Done US thuộc goals
4. `build_demo_rows` luôn `result="pass"`
5. `mark_sprint_goal_done_html` / Review Goal list phụ thuộc HTML Planning

op_pm US field: `Priority` — `1=Highest`, `2=High`, `3=Medium`, `4=Low`.

## Target state (to-be)

### 1. Nguồn Goal

Thêm helper (đặt tại `src/sprint/review_doc_updater.py` hoặc module gần kề):

```text
goals_from_high_priority_stories(stories) -> List[GoalItem]
```

Rules:

- Include khi `priority` normalize về `2` (nhận cả int/string)
- Exclude khi status ∈ Cancelled ∪ Hold (dùng constant sẵn có trên `SprintScraper`)
- Mỗi US → một `GoalItem` với `name`, `user_story_id`, `project_id`, `href` (issue/US URL)

Luồng chính (Planning update, Review update, Goal SP) **không** còn gọi `parse_sprint_goal_items(html)`. Có thể giữ hàm parse cũ cho test legacy / deprecate nhẹ, nhưng không nằm trên happy path.

### 2. Point calculations

Giữ công thức hiện tại, chỉ đổi nguồn `goals`:

- **Goal planning** = Σ `storyPoint` mọi goal US (kể cả chưa Done)
- **Goal actual** = Σ `storyPoint` goal US Done (`SprintScraper._is_us_done`)

Không đổi: SP planning tổng sprint, manday, capacity, team summary.

### 3. HtmlDocument Planning

Khi `run_create_sprint_doc` / `run_update_sprint_planning`:

- Meta `Tổng số story point Sprint Goal planing` ← Goal planning từ US High
- Danh sách Sprint Goal (ô/list): để trống; không copy từ template Goal list
- Không gọi `mark_sprint_goal_done_html` trên Planning

### 4. HtmlDocument Review

Khi `run_update_sprint_review`:

- `goals = goals_from_high_priority_stories(stories)`
- Metrics Goal SP từ nguồn đó
- **Demo Result**: 1 row / US High
  - `result = "pass"` nếu US Done
  - `result = "fail"` nếu chưa Done
- Danh sách Sprint Goal trên Review render từ cùng US High (Done → done/pass; chưa Done → fail)
- Không đọc Goal từ Planning HTML

### 5. Side surfaces

- Chat/reminder hiển thị `Goal actual/planning` tự đúng vì lấy metrics mới
- Pre-review sheet: không đổi rubric trong scope này

## Error / edge cases

| Case | Behavior |
|---|---|
| Không có US High (sau filter) | Goal SP = 0; Demo/list Goal trống; không lỗi |
| Thiếu `sprint_id` | Giữ hành vi hiện tại (không bịa Goal) |
| Priority `"2"` vs `2` | Normalize về int/str so sánh an toàn |
| US High + Cancelled/Hold | Loại khỏi Goal |

## Testing

Unit tests tối thiểu:

1. Filter High + loại Cancelled/Hold
2. Goal planning = tổng SP High; actual = chỉ Done
3. `build_demo_rows`: Done→pass, chưa Done→fail
4. Planning: Goal SP cập nhật không phụ thuộc HTML Goal list
5. Happy path không gọi parse Goal HTML (hoặc equivalent assertion)

## Out of scope

- Đổi team / capacity / manday / Total Hour Allocation
- Tự backfill Sprint cũ (chỉ áp khi chạy lại update Planning/Review)
- Gộp Goal theo Project (mỗi US High = 1 goal item)
- Đổi tiêu chí pre-review PM rubric

## Architecture sketch

```text
fetch_user_stories(sprint_id)
        │
        ▼
goals_from_high_priority_stories()
        │
        ├─► sum_goal_planning_points / compute_metrics
        │         │
        │         ├─► Planning meta Goal SP
        │         └─► Review Sprint Information
        │
        └─► build_demo_rows (pass/fail) + Review Goal list
```

## Success criteria

- Goal SP planning/actual phản ánh đúng US Priority=High (trừ Cancelled/Hold)
- Review Demo đánh **fail** mọi goal US chưa Done
- Không còn phụ thuộc nội dung Sprint Goal trên HtmlDoc Planning để tính point hay sinh Review
