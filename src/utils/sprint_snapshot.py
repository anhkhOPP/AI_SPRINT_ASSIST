"""Snapshot tiến độ task sprint cho WIP aging."""
import json
from datetime import date
from pathlib import Path
from typing import Any, Dict, List

SNAPSHOT_FILE = Path("data/sprint_task_snapshot.json")


def load_snapshot() -> Dict[str, Any]:
    if not SNAPSHOT_FILE.exists():
        return {"tasks": {}, "last_date": None}
    try:
        with open(SNAPSHOT_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"tasks": {}, "last_date": None}


def save_snapshot(tasks: List[Dict[str, Any]], snapshot_date: date) -> None:
    SNAPSHOT_FILE.parent.mkdir(parents=True, exist_ok=True)
    task_map = {}
    for t in tasks:
        tid = t.get("id") or t.get("title", "")
        if not tid:
            continue
        task_map[tid] = {
            "percent_done": t.get("percent_done", 0),
            "status": t.get("status"),
            "date": snapshot_date.isoformat(),
        }
    data = {"tasks": task_map, "last_date": snapshot_date.isoformat()}
    with open(SNAPSHOT_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def find_aging_tasks(
    current_tasks: List[Dict[str, Any]],
    aging_days: int = 2,
) -> List[Dict[str, Any]]:
    """Task in-progress mà percent_done không đổi qua >= aging_days."""
    prev = load_snapshot().get("tasks", {})
    if not prev:
        return []

    aging = []
    for t in current_tasks:
        pct = float(t.get("percent_done") or 0)
        if pct >= 100 or t.get("complete_date"):
            continue
        tid = t.get("id") or t.get("title", "")
        old = prev.get(tid)
        if not old:
            continue
        old_pct = float(old.get("percent_done") or 0)
        if old_pct == pct and pct < 100:
            aging.append({
                "title": t.get("title", ""),
                "assignee": t.get("assignee_name", ""),
                "percent_done": pct,
                "days_stuck": aging_days,
            })
    return aging
