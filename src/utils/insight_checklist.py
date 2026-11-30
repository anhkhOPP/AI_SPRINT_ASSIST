"""Đọc checklist insight logwork."""
from pathlib import Path

CHECKLIST_PATH = Path("config/logwork_insight_checklist.md")

DEFAULT_CHECKLIST = """Phân tích estimate, deadline, trạng thái, DoD, daily vs logwork, WIP, burndown sprint."""


def load_insight_checklist() -> str:
    if CHECKLIST_PATH.exists():
        return CHECKLIST_PATH.read_text(encoding="utf-8")
    return DEFAULT_CHECKLIST
