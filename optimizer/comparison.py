"""Builds the before/after summary of an optimization run."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .models import OptimizationTask, ScanMetrics, TaskResult, TaskStatus
from .system_info import format_bytes

# Registry entries and settings are counted, not sized, so they stay out of the byte totals.
_COUNT_ONLY_TASKS = frozenset({"registry_cleanup", "windows_suggestions"})


def _size_pair(before: int, after: int) -> dict[str, Any]:
    return {
        "before_bytes": before,
        "before_fmt": format_bytes(before),
        "after_bytes": after,
        "after_fmt": format_bytes(after),
        "delta_bytes": after - before,
        "delta_fmt": format_bytes(abs(after - before)),
    }


def build_comparison(
    tasks: list[OptimizationTask],
    results: list[TaskResult],
    before: dict[str, ScanMetrics],
    after: dict[str, ScanMetrics],
    *,
    disk_free_before: int,
    disk_free_after: int,
    health_before: int,
    health_after: int,
) -> dict[str, Any]:
    """Describe what each executed module occupied before the run and what is left."""
    result_map = {r.task_id: r for r in results}
    items: list[dict[str, Any]] = []
    total_before = 0
    total_after = 0

    for task in tasks:
        result = result_map.get(task.id)
        status = result.status if result else TaskStatus.CANCELLED
        measurable = task.is_analyzable and task.id in before and task.id in after
        item: dict[str, Any] = {
            "id": task.id,
            "title": task.title,
            "category": task.category.value,
            "status": status.value,
            "status_key": status.name.lower(),
            "detail": result.message if result else "",
            "measurable": measurable,
            "count_only": task.id in _COUNT_ONLY_TASKS,
        }
        if measurable:
            old, new = before[task.id], after[task.id]
            item.update(_size_pair(old.total_bytes, new.total_bytes))
            item["before_files"] = old.file_count
            item["after_files"] = new.file_count
            if task.id not in _COUNT_ONLY_TASKS:
                total_before += old.total_bytes
                total_after += new.total_bytes
        items.append(item)

    return {
        "finished_at": datetime.now().strftime("%d/%m %H:%M"),
        "reclaimable": _size_pair(total_before, total_after),
        "disk_free": _size_pair(disk_free_before, disk_free_after),
        "health": {"before": health_before, "after": health_after},
        "items": items,
    }
