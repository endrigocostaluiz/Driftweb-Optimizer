"""Thread-safe application controller bridging system tasks and the web UI via SSE."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from pathlib import Path
import queue
import re
import tempfile
import threading
import time
from typing import Any, Callable

from . import APP_NAME, APP_VERSION
from .comparison import build_comparison
from .config import AppConfig, ConfigStore
from .health import get_boot_report, get_disk_health
from .models import OptimizationTask, ScanMetrics, SystemSnapshot, TaskCategory, TaskResult, TaskStatus
from .registry_cleaner import RegistryCleaner
from .runtime import packaged_root
from .startup_manager import list_startup_apps, set_startup_app_enabled
from .system_info import (
    SystemInspector,
    format_bytes,
    get_power_plan_info,
    get_top_ram_processes,
    is_admin,
    query_recycle_bin,
    relaunch_as_admin,
    scan_directories,
    set_power_plan,
)
from .tasks import TaskRegistry, TaskRunner, measure_special
from .tweaks import can_revert
from .updater import (
    ReleaseInfo,
    check_for_update,
    download_installer_update,
    is_installed_app,
    launch_installer_update,
)

_CLI_PERCENT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_INTERNAL_LOG_PREFIXES = (
    "---",
    "Executando:",
    "Aviso:",
    "Limpando:",
    "Liberados",
    "Pulando",
    "Pausando",
    "Reiniciando",
    "Backup .reg",
    "Removido",
    "Pasta não",
    "Nenhum",
    "Tempo limite",
    "Tempo sem",
)


def parse_cli_percent(line: str) -> float | None:
    """Extract a percentage value (0..100) from Windows CLI progress output."""
    if not isinstance(line, str) or "%" not in line:
        return None
    match = _CLI_PERCENT_RE.search(line)
    if not match:
        return None
    try:
        val = float(match.group(1).replace(",", "."))
    except ValueError:
        return None
    return max(0.0, min(100.0, val))


def classify_log_level(line: str) -> str:
    """Classify console log line tone without false positives on module headers."""
    if line.startswith("---"):
        return "accent"
    lower = line.lower()
    if "nenhum erro" in lower or "0 erro" in lower:
        return "success"
    if "erro" in lower or "falh" in lower or "negado" in lower:
        return "error"
    if "conclu" in lower or "liberados" in lower or "sucesso" in lower:
        return "success"
    return "info"


class OptimizerController:
    """Coordinates scans, toggles, presets, execution, and SSE event broadcasting."""

    def __init__(
        self,
        config_store: ConfigStore | None = None,
        entry_script: Path | None = None,
        on_restart_requested: Callable[[], None] | None = None,
    ) -> None:
        self.tasks: list[OptimizationTask] = TaskRegistry.get_tasks()
        self.task_map: dict[str, OptimizationTask] = {t.id: t for t in self.tasks}
        self.defaults: dict[str, bool] = {t.id: t.default_enabled for t in self.tasks}
        self._untotaled: frozenset[str] = frozenset(
            {"registry_cleanup"} | {t.id for t in self.tasks if t.opt_in}
        )
        self.config_store = config_store or ConfigStore()
        self.app_config: AppConfig = self.config_store.load(self.defaults)
        self.entry_script = entry_script or (
            Path(__file__).resolve().parent.parent / "Driftweb Optimizer.pyw"
        )

        self.runner = TaskRunner()
        self.is_admin: bool = is_admin()

        self._lock = threading.RLock()
        self._cancel_event = threading.Event()
        self._skip_event = threading.Event()
        self._on_restart_requested = on_restart_requested
        self._update_check_started = False
        self._update_in_progress = False
        self._pending_release: ReleaseInfo | None = None
        self._update_state: dict[str, Any] = {
            "stage": "idle",
            "version": "",
            "progress": 0,
            "message": "",
            "url": "",
            "manual": False,
            "can_install": False,
        }
        self._busy_mode: str = "idle"  # "idle" | "scanning" | "running"
        self._has_session_scan: bool = False
        self._progress: float = 0.0
        self._status_message: str = "Pronto. Clique em Analisar Sistema ou Otimizar Agora."
        self._scan_results: dict[str, ScanMetrics] = {}
        self._task_statuses: dict[str, TaskStatus] = {t.id: TaskStatus.IDLE for t in self.tasks}
        self._task_details: dict[str, str] = {}
        self._task_progress: dict[str, float | None] = {t.id: None for t in self.tasks}
        self._active_task_id: str | None = None
        self._active_task_title: str = ""
        self._active_task_idx: int = 0
        self._active_task_total: int = 0
        self._active_task_started_at: float | None = None
        self._last_output_at: float | None = None
        self._snapshot: SystemSnapshot = SystemInspector.build_snapshot()
        self._logs: list[dict[str, str]] = []
        self._last_summary: dict[str, Any] | None = None
        self._last_comparison: dict[str, Any] | None = None

        self._subscribers_lock = threading.Lock()
        self._subscribers: set[queue.Queue[tuple[str, dict[str, Any]]]] = set()

    # ------------------------------------------------------------------ Pub/Sub
    def subscribe(self) -> queue.Queue[tuple[str, dict[str, Any]]]:
        q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=256)
        with self._subscribers_lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        with self._subscribers_lock:
            self._subscribers.discard(q)

    def _publish(self, event_type: str, payload: dict[str, Any]) -> None:
        with self._subscribers_lock:
            targets = list(self._subscribers)
        for q in targets:
            try:
                q.put_nowait((event_type, payload))
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait((event_type, payload))
                except (queue.Empty, queue.Full):
                    pass

    # ------------------------------------------------------------------ Serialization
    def _serialize_snapshot(self, snap: SystemSnapshot) -> dict[str, Any]:
        data = asdict(snap)
        data["disk_used_fmt"] = format_bytes(snap.disk_used)
        data["disk_total_fmt"] = format_bytes(snap.disk_total)
        data["ram_used_fmt"] = format_bytes(snap.ram_used)
        data["ram_total_fmt"] = format_bytes(snap.ram_total)
        data["reclaimable_fmt"] = format_bytes(snap.total_reclaimable_bytes)
        data["in_use_fmt"] = format_bytes(snap.in_use_bytes)
        return data

    def _serialize_scan(self, task_id: str, metrics: ScanMetrics | None) -> dict[str, Any] | None:
        if metrics is None:
            return None
        task = self.task_map.get(task_id)
        return {
            "task_id": task_id,
            "can_revert": bool(task and task.revertible and can_revert(task_id)),
            "exists": metrics.exists,
            "total_bytes": metrics.total_bytes,
            "total_fmt": format_bytes(metrics.total_bytes),
            "file_count": metrics.file_count,
            "inaccessible_count": metrics.inaccessible_count,
        }

    def _serialize_active_task(self) -> dict[str, Any] | None:
        if not self._active_task_id:
            return None
        return {
            "id": self._active_task_id,
            "title": self._active_task_title,
            "idx": self._active_task_idx,
            "total": self._active_task_total,
            "progress": self._task_progress.get(self._active_task_id),
            "started_at": self._active_task_started_at,
            "last_output_at": self._last_output_at,
        }

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            tasks_payload = []
            for t in self.tasks:
                tasks_payload.append(
                    {
                        "id": t.id,
                        "title": t.title,
                        "description": t.description,
                        "benefit": t.benefit,
                        "command_hint": t.command_hint,
                        "category": t.category.value,
                        "default_enabled": t.default_enabled,
                        "requires_admin": t.requires_admin,
                        "badge_text": t.badge_text,
                        "badge_tone": t.badge_tone,
                        "is_analyzable": t.is_analyzable,
                        "requires_reboot": t.requires_reboot,
                        "is_disruptive": t.is_disruptive,
                        "opt_in": t.opt_in,
                        "revertible": t.revertible,
                        "enabled": bool(self.app_config.toggles.get(t.id, t.default_enabled)),
                        "status": self._task_statuses.get(t.id, TaskStatus.IDLE).value,
                        "status_key": self._task_statuses.get(t.id, TaskStatus.IDLE).name.lower(),
                        "detail": self._task_details.get(t.id, ""),
                        "progress": self._task_progress.get(t.id),
                        "scan": self._serialize_scan(t.id, self._scan_results.get(t.id)),
                    }
                )

            return {
                "app_name": APP_NAME,
                "app_version": APP_VERSION,
                "is_admin": self.is_admin,
                "install_mode": self._get_install_mode(),
                "busy_mode": self._busy_mode,
                "has_session_scan": self._has_session_scan,
                "progress": round(self._progress, 1),
                "status_message": self._status_message,
                "active_task": self._serialize_active_task(),
                "toggles": dict(self.app_config.toggles),
                "last_scan_at": self.app_config.last_scan_at,
                "last_clean_at": self.app_config.last_clean_at,
                "last_freed_bytes": self.app_config.last_freed_bytes,
                "last_freed_fmt": format_bytes(self.app_config.last_freed_bytes)
                if self.app_config.last_clean_at
                else "",
                "snapshot": self._serialize_snapshot(self._snapshot),
                "tasks": tasks_payload,
                "logs": list(self._logs),
                "last_summary": self._last_summary,
                "last_comparison": self._last_comparison,
                "update": dict(self._update_state),
                "power_plan": get_power_plan_info(),
            }

    # ------------------------------------------------------------------ Logging
    def _append_log(self, text: str, level: str = "info") -> None:
        entry = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "text": text,
            "level": level,
        }
        with self._lock:
            self._logs.append(entry)
            if len(self._logs) > 600:
                self._logs = self._logs[-600:]
        self._publish("log", entry)

    def clear_logs(self) -> None:
        with self._lock:
            self._logs.clear()
        self._publish("logs_cleared", {})

    # ------------------------------------------------------------------ Toggles & Presets
    def set_toggle(self, task_id: str, enabled: bool) -> dict[str, Any]:
        with self._lock:
            if task_id not in self.task_map:
                raise KeyError(f"Unknown task_id: {task_id}")
            if self._busy_mode != "idle":
                return {"ok": False, "reason": "busy", "toggles": dict(self.app_config.toggles)}
            self.app_config.toggles[task_id] = bool(enabled)
            self.config_store.save(self.app_config)
            toggles = dict(self.app_config.toggles)
        self._publish("toggles", {"toggles": toggles})
        return {"ok": True, "toggles": toggles}

    def apply_preset(self, preset: str) -> dict[str, Any]:
        with self._lock:
            if self._busy_mode != "idle":
                return {"ok": False, "reason": "busy", "toggles": dict(self.app_config.toggles)}
            for task in self.tasks:
                if preset == "quick":
                    val = task.id in (
                        "app_cache",
                        "nvidia_cache",
                        "directx_cache",
                        "user_temp",
                        "windows_temp",
                        "crash_reports",
                        "browser_cache",
                        "delivery_thumb_cache",
                        "flush_dns",
                    )
                elif preset == "network":
                    val = task.category == TaskCategory.REDE
                elif preset == "full":
                    val = not task.opt_in
                elif preset == "none":
                    val = False
                else:
                    raise ValueError(f"Unknown preset: {preset}")
                self.app_config.toggles[task.id] = val
            self.config_store.save(self.app_config)
            toggles = dict(self.app_config.toggles)
            count = sum(1 for v in toggles.values() if v)
            self._status_message = f"Perfil aplicado: {count} de {len(self.tasks)} módulos ativados."
            status_msg = self._status_message

        self._publish("toggles", {"toggles": toggles, "status_message": status_msg})
        return {"ok": True, "toggles": toggles}

    # ------------------------------------------------------------------ Scan
    def start_scan(self) -> bool:
        with self._lock:
            if self._busy_mode != "idle":
                return False
            self._busy_mode = "scanning"
            self._cancel_event.clear()
            self._progress = 15.0
            self._status_message = "Analisando pastas temporárias, caches e telemetria..."
            for task in self.tasks:
                if task.is_analyzable:
                    self._task_statuses[task.id] = TaskStatus.SCANNING
                    self._task_details[task.id] = ""

        self._publish(
            "state",
            {
                "busy_mode": "scanning",
                "progress": 15.0,
                "status_message": self._status_message,
                "task_statuses": {
                    t.id: {
                        "status": self._task_statuses[t.id].value,
                        "status_key": self._task_statuses[t.id].name.lower(),
                        "detail": self._task_details.get(t.id, ""),
                    }
                    for t in self.tasks
                },
            },
        )
        self._append_log("=== Iniciando análise do sistema ===", level="accent")

        threading.Thread(target=self._scan_worker, daemon=True).start()
        return True

    def _scan_worker(self) -> None:
        analyzable_total = max(1, sum(1 for t in self.tasks if t.is_analyzable))
        scanned_analyzable = 0
        current_scan_ctx: dict[str, Any] = {"idx": 0, "total": analyzable_total, "title": ""}
        completed_bytes_map: dict[str, int] = {}
        completed_files_map: dict[str, int] = {}

        def on_task_scan_start(task: OptimizationTask, idx: int, total: int) -> None:
            current_scan_ctx["idx"] = idx
            current_scan_ctx["total"] = total
            current_scan_ctx["title"] = task.title
            msg = f"Analisando [{idx}/{total}]: {task.title}..."
            with self._lock:
                self._status_message = msg
                prog = 10.0 + ((idx - 1) / max(1, total)) * 82.0
                self._progress = prog
            self._publish(
                "task_scan_start",
                {
                    "task_id": task.id,
                    "title": task.title,
                    "idx": idx,
                    "total": total,
                    "status": TaskStatus.SCANNING.value,
                    "status_key": TaskStatus.SCANNING.name.lower(),
                    "status_message": msg,
                    "progress": round(prog, 1),
                },
            )

        def on_task_scan_progress(task_id: str, file_count: int, total_bytes: int) -> None:
            idx = current_scan_ctx["idx"]
            total = current_scan_ctx["total"]
            title = current_scan_ctx["title"]
            fmt = format_bytes(total_bytes)
            msg = f"Analisando [{idx}/{total}]: {title} ({file_count} arqs • {fmt})..."
            counted = task_id not in self._untotaled
            running_bytes = (total_bytes if counted else 0) + sum(
                b for tid, b in completed_bytes_map.items() if tid != task_id and tid not in self._untotaled
            )
            running_files = (file_count if counted else 0) + sum(
                c for tid, c in completed_files_map.items() if tid != task_id and tid not in self._untotaled
            )
            base = 10.0 + ((idx - 1) / max(1, total)) * 85.0
            slice_w = 85.0 / max(1, total)
            sub = min(0.92, file_count / (file_count + 2000.0))
            candidate_prog = base + slice_w * sub
            with self._lock:
                self._status_message = msg
                self._progress = max(self._progress, candidate_prog)
                prog = self._progress
            self._publish(
                "task_scan_progress",
                {
                    "task_id": task_id,
                    "file_count": file_count,
                    "total_bytes": total_bytes,
                    "total_fmt": fmt,
                    "running_reclaimable_bytes": running_bytes,
                    "running_reclaimable_fmt": format_bytes(running_bytes),
                    "running_reclaimable_files": running_files,
                    "status_message": msg,
                    "progress": round(prog, 1),
                },
            )

        def on_task_scanned(task_id: str, metrics: ScanMetrics) -> None:
            nonlocal scanned_analyzable
            task = self.task_map[task_id]
            if task.is_analyzable:
                scanned_analyzable += 1
                completed_bytes_map[task_id] = metrics.total_bytes
                completed_files_map[task_id] = metrics.file_count
            with self._lock:
                self._scan_results[task_id] = metrics
                self._task_statuses[task_id] = (
                    TaskStatus.CANCELLED if self._cancel_event.is_set() else TaskStatus.READY
                )
                if task.is_analyzable:
                    self._progress = max(
                        self._progress,
                        10.0 + (scanned_analyzable / analyzable_total) * 85.0,
                    )
                prog = self._progress
                serialized = self._serialize_scan(task_id, metrics)
                status_enum = self._task_statuses[task_id]

            self._publish(
                "task_scan",
                {
                    "task_id": task_id,
                    "status": status_enum.value,
                    "status_key": status_enum.name.lower(),
                    "scan": serialized,
                    "progress": round(prog, 1),
                },
            )

        def on_done(results: dict[str, ScanMetrics]) -> None:
            if self._cancel_event.is_set():
                msg = "Análise cancelada pelo usuário."
                with self._lock:
                    for t in self.tasks:
                        if self._task_statuses.get(t.id) == TaskStatus.SCANNING:
                            self._task_statuses[t.id] = TaskStatus.CANCELLED
                    self._busy_mode = "idle"
                    self._progress = 0.0
                    self._status_message = msg
                    statuses_payload = {
                        t.id: {
                            "status": self._task_statuses[t.id].value,
                            "status_key": self._task_statuses[t.id].name.lower(),
                        }
                        for t in self.tasks
                    }
                self._append_log(msg, level="warning")
                self._publish(
                    "scan_cancelled",
                    {
                        "busy_mode": "idle",
                        "progress": 0.0,
                        "status_message": msg,
                        "task_statuses": statuses_payload,
                    },
                )
                return

            total_bytes = sum(
                m.total_bytes for tid, m in results.items() if tid not in self._untotaled
            )
            total_files = sum(
                m.file_count for tid, m in results.items() if tid not in self._untotaled
            )
            snap = SystemInspector.build_snapshot(
                reclaimable_bytes=total_bytes,
                reclaimable_files=total_files,
            )
            msg = (
                f"Análise concluída: {format_bytes(total_bytes)} em {total_files} arquivos recuperáveis "
                f"• Saúde {snap.health_score}/100 ({snap.health_label})."
            )
            with self._lock:
                self.app_config.last_scan_at = datetime.now().strftime("%d/%m %H:%M")
                self.config_store.save(self.app_config)
                self._snapshot = snap
                self._has_session_scan = True
                self._busy_mode = "idle"
                self._progress = 100.0
                self._status_message = msg
                snap_payload = self._serialize_snapshot(snap)
                last_scan = self.app_config.last_scan_at

            self._append_log(msg, level="success")
            self._publish(
                "scan_done",
                {
                    "busy_mode": "idle",
                    "has_session_scan": True,
                    "progress": 100.0,
                    "status_message": msg,
                    "snapshot": snap_payload,
                    "last_scan_at": last_scan,
                },
            )

        self.runner.scan_all(
            tasks=self.tasks,
            cancel_event=self._cancel_event,
            on_task_scanned=on_task_scanned,
            on_done=on_done,
            on_task_scan_start=on_task_scan_start,
            on_task_scan_progress=on_task_scan_progress,
        )

    # ------------------------------------------------------------------ Run
    def start_run(self, skip_admin: bool = False) -> dict[str, Any]:
        with self._lock:
            if self._busy_mode != "idle":
                return {"started": False, "reason": "busy"}
            selected = [
                t
                for t in self.tasks
                if self.app_config.toggles.get(t.id, False)
                and (not skip_admin or not t.requires_admin or self.is_admin)
            ]
            if not selected:
                return {"started": False, "reason": "empty"}

            self._busy_mode = "running"
            self._cancel_event.clear()
            self._skip_event.clear()
            self._progress = 2.0
            self._last_summary = None
            self._status_message = f"Preparando {len(selected)} módulos..."
            self._task_progress = {t.id: None for t in self.tasks}
            self._active_task_id = None
            self._active_task_title = ""
            self._active_task_idx = 0
            self._active_task_total = len(selected)
            self._active_task_started_at = None
            self._last_output_at = None
            for t in selected:
                self._task_statuses[t.id] = TaskStatus.IDLE
                self._task_details[t.id] = ""

        self._publish(
            "state",
            {
                "busy_mode": "running",
                "progress": 2.0,
                "status_message": self._status_message,
                "active_task": None,
                "task_statuses": {
                    t.id: {
                        "status": self._task_statuses[t.id].value,
                        "status_key": self._task_statuses[t.id].name.lower(),
                        "detail": self._task_details.get(t.id, ""),
                        "progress": self._task_progress.get(t.id),
                    }
                    for t in self.tasks
                },
            },
        )
        self._append_log("=== Iniciando otimização ===", level="accent")

        threading.Thread(
            target=self._run_worker,
            args=(selected,),
            daemon=True,
        ).start()
        return {"started": True, "count": len(selected)}

    def _run_worker(self, selected: list[OptimizationTask]) -> None:
        run_ctx: dict[str, Any] = {
            "task_id": "",
            "idx": 1,
            "total": max(1, len(selected)),
            "last_line": "",
        }

        def on_task_start(task: OptimizationTask, idx: int, total: int) -> None:
            run_ctx["task_id"] = task.id
            run_ctx["idx"] = idx
            run_ctx["total"] = max(1, total)
            run_ctx["last_line"] = ""
            msg = f"Executando [{idx}/{total}]: {task.title}..."
            base_prog = ((idx - 1) / max(1, total)) * 100.0
            now = time.time()
            init_prog = 0.0
            with self._lock:
                self._task_statuses[task.id] = TaskStatus.RUNNING
                self._task_progress[task.id] = init_prog
                self._active_task_id = task.id
                self._active_task_title = task.title
                self._active_task_idx = idx
                self._active_task_total = max(1, total)
                self._active_task_started_at = now
                self._last_output_at = now
                self._status_message = msg
                self._progress = max(self._progress, base_prog)
                overall_pct = round(self._progress, 1)
            self._publish(
                "task_start",
                {
                    "task_id": task.id,
                    "title": task.title,
                    "idx": idx,
                    "total": total,
                    "status": TaskStatus.RUNNING.value,
                    "status_key": TaskStatus.RUNNING.name.lower(),
                    "status_message": msg,
                    "progress": overall_pct,
                    "task_progress": init_prog,
                    "started_at": now,
                    "last_output_at": now,
                },
            )

        def on_task_done(result: TaskResult, idx: int, total: int) -> None:
            pct = round((idx / max(total, 1)) * 100.0, 1)
            with self._lock:
                final_task_prog = (
                    100.0
                    if result.status == TaskStatus.DONE
                    else self._task_progress.get(result.task_id)
                )
                self._task_statuses[result.task_id] = result.status
                self._task_details[result.task_id] = result.message
                self._task_progress[result.task_id] = final_task_prog
                if self._active_task_id == result.task_id:
                    self._active_task_id = None
                self._progress = pct
            self._publish(
                "task_done",
                {
                    "task_id": result.task_id,
                    "status": result.status.value,
                    "status_key": result.status.name.lower(),
                    "detail": result.message,
                    "freed_bytes": result.freed_bytes,
                    "progress": pct,
                    "task_progress": final_task_prog,
                },
            )

        def _apply_task_percent(pct: float, record_output: bool = False) -> None:
            now = time.time()
            clamped_cli = round(max(0.0, min(100.0, pct)), 1)
            prog_val: float | None = None
            task_prog_val: float | None = None
            tid = str(run_ctx.get("task_id") or "")

            with self._lock:
                if record_output:
                    self._last_output_at = now
                if tid:
                    prev_task = self._task_progress.get(tid)
                    if prev_task is None or clamped_cli > prev_task:
                        self._task_progress[tid] = clamped_cli
                        task_prog_val = clamped_cli
                    else:
                        task_prog_val = prev_task
                idx = int(run_ctx["idx"])
                total = int(run_ctx["total"])
                base = ((idx - 1) / total) * 100.0
                slice_w = 100.0 / total
                mapped = base + slice_w * (clamped_cli / 100.0)
                if mapped > self._progress:
                    self._progress = mapped
                    prog_val = round(self._progress, 1)

            if prog_val is not None or task_prog_val is not None:
                payload: dict[str, Any] = {
                    "task_id": tid,
                    "task_progress": task_prog_val,
                    "last_output_at": now,
                }
                if prog_val is not None:
                    payload["progress"] = prog_val
                self._publish("progress", payload)

        def on_log(line: str) -> None:
            if line != run_ctx.get("last_line"):
                run_ctx["last_line"] = line
                self._append_log(line, level=classify_log_level(line))

            cli_pct = (
                None if line.startswith(_INTERNAL_LOG_PREFIXES) else parse_cli_percent(line)
            )
            if cli_pct is not None:
                _apply_task_percent(cli_pct, record_output=True)
            else:
                with self._lock:
                    self._last_output_at = time.time()

        def on_all_done(results: list[TaskResult]) -> None:
            freed_total = sum(r.freed_bytes for r in results)
            done_count = sum(1 for r in results if r.status == TaskStatus.DONE)
            skipped_count = sum(1 for r in results if r.status == TaskStatus.SKIPPED)
            err_count = sum(1 for r in results if r.status == TaskStatus.ERROR)
            admin_skipped = sum(1 for r in results if r.status == TaskStatus.REQUIRES_ADMIN)
            cancelled_count = sum(1 for r in results if r.status == TaskStatus.CANCELLED)
            needs_reboot = any(r.requires_reboot for r in results)

            summary_text = (
                f"Otimização finalizada: {done_count} concluídas, "
                f"{format_bytes(freed_total)} liberados"
            )
            if skipped_count:
                summary_text += f", {skipped_count} adiadas"
            if admin_skipped:
                summary_text += f", {admin_skipped} requerem Admin"
            if err_count:
                summary_text += f", {err_count} com erro"
            if cancelled_count:
                summary_text += f", {cancelled_count} canceladas"
            summary_text += "."

            summary_payload = {
                "text": summary_text,
                "freed_bytes": freed_total,
                "freed_fmt": format_bytes(freed_total),
                "done_count": done_count,
                "skipped_count": skipped_count,
                "err_count": err_count,
                "admin_skipped": admin_skipped,
                "cancelled_count": cancelled_count,
                "needs_reboot": needs_reboot,
            }

            with self._lock:
                self._status_message = "Medindo o resultado..."
                self._active_task_id = None
            self._publish("status", {"status_message": "Medindo o resultado..."})

            comparison: dict[str, Any] | None = None
            try:
                after_metrics, after_snap = self._refresh_scan_after_run(results)
                if baseline:
                    comparison = build_comparison(
                        selected,
                        results,
                        baseline["metrics"],
                        after_metrics,
                        disk_free_before=baseline["disk_free"],
                        disk_free_after=max(0, after_snap.disk_total - after_snap.disk_used),
                        health_before=baseline["health"],
                        health_after=after_snap.health_score,
                    )
            except Exception as exc:  # the app must always return to idle
                self._append_log(f"Aviso: não foi possível medir o resultado: {exc}", level="warning")

            with self._lock:
                self._last_comparison = comparison
                self.app_config.last_clean_at = datetime.now().strftime("%d/%m %H:%M")
                self.app_config.last_freed_bytes = freed_total
                self.config_store.save(self.app_config)
                self._busy_mode = "idle"
                self._progress = 100.0
                self._active_task_id = None
                self._active_task_title = ""
                self._active_task_started_at = None
                self._last_output_at = None
                self._status_message = summary_text
                self._last_summary = summary_payload
                last_clean = self.app_config.last_clean_at

            self._append_log(f"=== {summary_text} ===", level="success")
            self._publish(
                "run_done",
                {
                    "busy_mode": "idle",
                    "progress": 100.0,
                    "active_task": None,
                    "status_message": summary_text,
                    "last_clean_at": last_clean,
                    "last_freed_bytes": freed_total,
                    "last_freed_fmt": format_bytes(freed_total),
                    "summary": summary_payload,
                    "comparison": comparison,
                },
            )

        try:
            baseline = self._capture_baseline(selected)
        except Exception as exc:  # a failed measurement must never block the run
            baseline = None
            self._append_log(f"Aviso: não foi possível medir o estado inicial: {exc}", level="warning")

        with self._lock:
            expected_counts = {
                t.id: self._scan_results[t.id].file_count
                for t in selected
                if t.id in self._scan_results
            }

        self.runner.run_selected(
            tasks=selected,
            admin_mode=self.is_admin,
            cancel_event=self._cancel_event,
            on_task_start=on_task_start,
            on_task_done=on_task_done,
            on_log=on_log,
            on_all_done=on_all_done,
            skip_event=self._skip_event,
            on_task_progress=_apply_task_percent,
            expected_counts=expected_counts,
        )

    def _measure_task(
        self, task: OptimizationTask, cancel_event: threading.Event | None = None
    ) -> ScanMetrics:
        special = measure_special(task.id)
        if special is not None:
            return special
        if task.id == "recycle_bin":
            return query_recycle_bin()
        if task.id == "registry_cleanup":
            issues = RegistryCleaner().scan()
            return ScanMetrics(exists=True, total_bytes=0, file_count=len(issues))
        if task.id == "delivery_thumb_cache":
            return TaskRunner.scan_delivery_thumb_cache()
        paths = TaskRegistry.get_target_paths(task.id)
        if cancel_event is None:
            return scan_directories(paths)
        return scan_directories(paths, cancel_event=cancel_event)

    def _capture_baseline(self, selected: list[OptimizationTask]) -> dict[str, Any]:
        """Measure the selected modules right before running them."""
        msg = "Medindo o estado atual antes de otimizar..."
        with self._lock:
            self._status_message = msg
            has_scan = self._has_session_scan
            score = self._snapshot.health_score
        self._publish("status", {"status_message": msg})

        metrics: dict[str, ScanMetrics] = {}
        for task in selected:
            if self._cancel_event.is_set():
                break
            if task.is_analyzable:
                metrics[task.id] = self._measure_task(task, self._cancel_event)

        sized = [m for tid, m in metrics.items() if tid not in self._untotaled]
        snap = SystemInspector.build_snapshot(
            reclaimable_bytes=sum(m.total_bytes for m in sized),
            reclaimable_files=sum(m.file_count for m in sized),
        )
        with self._lock:
            self._scan_results.update(metrics)
        return {
            "metrics": metrics,
            "disk_free": max(0, snap.disk_total - snap.disk_used),
            "health": score if has_scan else snap.health_score,
        }

    def _refresh_scan_after_run(
        self, results: list[TaskResult] | None = None
    ) -> tuple[dict[str, ScanMetrics], SystemSnapshot]:
        cleaned_ok_ids = {
            r.task_id for r in (results or []) if r.status == TaskStatus.DONE
        }
        fresh_results: dict[str, ScanMetrics] = {}
        for task in self.tasks:
            if task.is_analyzable:
                metrics = self._measure_task(task)
                fresh_results[task.id] = metrics
                with self._lock:
                    self._scan_results[task.id] = metrics
                self._publish(
                    "task_scan",
                    {
                        "task_id": task.id,
                        "status": self._task_statuses[task.id].value,
                        "status_key": self._task_statuses[task.id].name.lower(),
                        "scan": self._serialize_scan(task.id, metrics),
                        "progress": 100.0,
                    },
                )
        reclaimable_bytes = sum(
            m.total_bytes
            for tid, m in fresh_results.items()
            if tid not in self._untotaled and tid not in cleaned_ok_ids
        )
        reclaimable_files = sum(
            m.file_count
            for tid, m in fresh_results.items()
            if tid not in self._untotaled and tid not in cleaned_ok_ids
        )
        in_use_bytes = sum(
            m.total_bytes
            for tid, m in fresh_results.items()
            if tid not in self._untotaled and tid in cleaned_ok_ids
        )
        in_use_files = sum(
            m.file_count
            for tid, m in fresh_results.items()
            if tid not in self._untotaled and tid in cleaned_ok_ids
        )
        snap = SystemInspector.build_snapshot(
            reclaimable_bytes=reclaimable_bytes,
            reclaimable_files=reclaimable_files,
            in_use_bytes=in_use_bytes,
            in_use_files=in_use_files,
        )
        with self._lock:
            self._snapshot = snap
            self._has_session_scan = True
            snap_payload = self._serialize_snapshot(snap)
        self._publish("snapshot", {"snapshot": snap_payload})
        return fresh_results, snap

    # ------------------------------------------------------------------ Control
    @property
    def is_update_busy(self) -> bool:
        with self._lock:
            return self._update_in_progress

    def skip_current_task(self) -> bool:
        with self._lock:
            if self._busy_mode != "running":
                return False
            self._status_message = "Pulando etapa atual..."
        self._skip_event.set()
        self.runner.terminate_active()
        self._append_log("Pulando etapa atual...", level="warning")
        self._publish("status", {"status_message": self._status_message})
        return True

    def cancel(self) -> bool:
        with self._lock:
            if self._busy_mode == "idle":
                return False
            self._status_message = "Cancelando operação atual com segurança..."
        self._cancel_event.set()
        self.runner.terminate_active()
        self._append_log("Solicitação de cancelamento enviada...", level="warning")
        self._publish("status", {"status_message": self._status_message})
        return True

    def elevate(self) -> bool:
        with self._lock:
            self.config_store.save(self.app_config)
        return relaunch_as_admin(self.entry_script)

    def revert_task(self, task_id: str) -> dict[str, Any]:
        """Undo a reversible adjustment and untick it so the next run keeps it undone."""
        task = self.task_map.get(task_id)
        if task is None or not task.revertible:
            raise KeyError(f"Unknown revertible task_id: {task_id}")
        if task.requires_admin and not self.is_admin:
            return {"ok": False, "reason": "requires_admin"}
        with self._lock:
            if self._busy_mode != "idle":
                return {"ok": False, "reason": "busy"}
            self._busy_mode = "reverting"
        try:
            ok = self.runner.revert_task(task_id, lambda line: self._append_log(line))
            metrics = self._measure_task(task)
        except OSError as exc:
            self._append_log(f"Falha ao desfazer {task.title}: {exc}", level="error")
            return {"ok": False, "reason": "failed"}
        finally:
            with self._lock:
                self._busy_mode = "idle"
        if not ok:
            self._append_log(f"Falha ao desfazer: {task.title}", level="error")
            return {"ok": False, "reason": "failed"}

        with self._lock:
            self._scan_results[task_id] = metrics
            self._task_statuses[task_id] = TaskStatus.READY
            self._task_details[task_id] = ""
            self.app_config.toggles[task_id] = False
            self.config_store.save(self.app_config)
            toggles = dict(self.app_config.toggles)
        self._append_log(f"Desfeito: {task.title}", level="success")
        self._publish("toggles", {"toggles": toggles})
        self._publish(
            "task_scan",
            {
                "task_id": task_id,
                "status": TaskStatus.READY.value,
                "status_key": TaskStatus.READY.name.lower(),
                "scan": self._serialize_scan(task_id, metrics),
                "detail": "",
            },
        )
        return {"ok": True}

    # ------------------------------------------------------------------ Health reports
    def get_disk_health(self) -> dict[str, Any]:
        return get_disk_health()

    def get_boot_report(self) -> dict[str, Any]:
        return get_boot_report()

    # ------------------------------------------------------------------ Power, RAM & Startup
    def get_power_plan(self) -> dict[str, Any]:
        return get_power_plan_info()

    def set_power_plan(self, mode: str) -> dict[str, Any]:
        info = set_power_plan(mode)
        if info.get("switched"):
            self._append_log(
                f"Plano de energia alterado para: {info.get('active_label', mode)}.",
                level="success",
            )
            self._publish("power_plan", info)
        return info

    def get_startup_apps(self) -> dict[str, Any]:
        return {"apps": list_startup_apps()}

    def set_startup_enabled(self, name: str, enabled: bool) -> dict[str, Any]:
        state_val = set_startup_app_enabled(name, enabled)
        status_txt = "ativado" if state_val else "pausado"
        self._append_log(
            f"Inicialização '{name}' {status_txt} no logon do Windows.",
            level="info",
        )
        return {"ok": True, "name": name, "enabled": state_val, "apps": list_startup_apps()}

    def get_top_ram_processes(self, limit: int = 5) -> dict[str, Any]:
        return {"processes": get_top_ram_processes(limit=limit)}

    # ------------------------------------------------------------------ Auto Update
    def _get_install_mode(self) -> str:
        if is_installed_app():
            return "installed"
        return "portable" if packaged_root() else "source"

    def _set_update_state(
        self,
        stage: str,
        version: str = "",
        progress: int = 0,
        message: str = "",
        url: str = "",
        manual: bool = False,
        can_install: bool = False,
        broadcast: bool = True,
    ) -> None:
        payload = {
            "stage": stage,
            "version": version,
            "progress": max(0, min(100, int(progress))),
            "message": message,
            "url": url,
            "manual": manual,
            "can_install": bool(can_install),
        }
        with self._lock:
            self._update_state = dict(payload)
        if broadcast:
            self._publish("update_status", payload)

    def start_update_check(self) -> None:
        with self._lock:
            if self._update_check_started:
                return
            self._update_check_started = True
        self.check_updates_now(manual=False)

    def check_updates_now(self, manual: bool = True) -> bool:
        with self._lock:
            if self._update_in_progress:
                return False
            self._update_in_progress = True
        threading.Thread(
            target=self._update_worker,
            args=(manual,),
            daemon=True,
        ).start()
        return True

    def _update_worker(self, manual: bool) -> None:
        try:
            self._set_update_state(
                stage="checking",
                message="Verificando atualizações no GitHub..." if manual else "",
                manual=manual,
                broadcast=manual,
            )
            try:
                release = check_for_update(raise_on_error=manual)
            except Exception:
                self._set_update_state(
                    stage="error",
                    message="Não foi possível verificar atualizações (verifique sua conexão).",
                    manual=True,
                )
                return

            if not release:
                self._set_update_state(
                    stage="up_to_date",
                    version=APP_VERSION,
                    message=f"Você já está na versão mais recente (v{APP_VERSION})." if manual else "",
                    manual=manual,
                    broadcast=manual,
                )
                return

            with self._lock:
                self._pending_release = release

            self._append_log(
                f"Nova versão v{release.version} detectada no GitHub Releases.",
                level="accent",
            )

            can_install_now = is_installed_app() and bool(release.installer_download_url)

            self._set_update_state(
                stage="available",
                version=release.version,
                progress=0,
                message=f"Nova versão v{release.version} disponível no GitHub!",
                url=release.html_url,
                manual=manual,
                can_install=can_install_now,
            )
        finally:
            with self._lock:
                self._update_in_progress = False

    def install_pending_update(self) -> dict[str, Any]:
        if not is_installed_app():
            return {"started": False, "reason": "not_installed"}
        with self._lock:
            if self._busy_mode == "running":
                return {"started": False, "reason": "busy_running"}
            if self._update_in_progress:
                return {"started": False, "reason": "already_updating"}
            release = self._pending_release
            self._update_in_progress = True
        threading.Thread(
            target=self._install_update_worker,
            args=(release,),
            daemon=True,
        ).start()
        return {"started": True}

    def _install_update_worker(self, release: ReleaseInfo | None) -> None:
        try:
            if release is None or not release.installer_download_url:
                try:
                    release = check_for_update(raise_on_error=True)
                except Exception:
                    self._set_update_state(
                        stage="error",
                        message="Não foi possível obter o instalador da atualização.",
                        manual=True,
                    )
                    return
                if release is None or not release.installer_download_url:
                    self._set_update_state(
                        stage="up_to_date" if release is None else "available",
                        version=APP_VERSION if release is None else release.version,
                        message=(
                            f"Você já está na versão mais recente (v{APP_VERSION})."
                            if release is None
                            else f"Nova versão v{release.version} disponível para download manual."
                        ),
                        url="" if release is None else release.html_url,
                        manual=True,
                        can_install=False,
                    )
                    return
                with self._lock:
                    self._pending_release = release

            with self._lock:
                mode = self._busy_mode
            if mode == "scanning":
                self.cancel()
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    with self._lock:
                        if self._busy_mode == "idle":
                            break
                    time.sleep(0.1)

            dest = Path(tempfile.gettempdir()) / f"Driftweb-Optimizer-Setup-{release.version}.exe"
            last_pct = -1

            self._set_update_state(
                stage="downloading",
                version=release.version,
                progress=0,
                message=f"Baixando instalador v{release.version}...",
                url=release.html_url,
                manual=True,
                can_install=True,
            )

            def _on_dl_progress(downloaded: int, total: int) -> None:
                nonlocal last_pct
                if total <= 0:
                    return
                pct = max(0, min(100, int((downloaded * 100) / total)))
                if pct == last_pct or (pct - last_pct < 3 and pct < 100):
                    return
                last_pct = pct
                self._set_update_state(
                    stage="downloading",
                    version=release.version,
                    progress=pct,
                    message=f"Baixando instalador v{release.version}... {pct}%",
                    url=release.html_url,
                    manual=True,
                    can_install=True,
                )

            try:
                download_installer_update(
                    release,
                    dest,
                    on_progress=_on_dl_progress,
                    timeout=90.0,
                )
                self._set_update_state(
                    stage="downloading",
                    version=release.version,
                    progress=100,
                    message="Instalador validado (100%). Iniciando instalação...",
                    url=release.html_url,
                    manual=True,
                    can_install=True,
                )
                launch_installer_update(dest, silent=True)
            except Exception as exc:
                self._append_log(f"Falha ao baixar/iniciar instalador: {exc}", level="warning")
                self._set_update_state(
                    stage="available",
                    version=release.version,
                    progress=0,
                    message=f"Falha na atualização automática; baixe a v{release.version} manualmente.",
                    url=release.html_url,
                    manual=True,
                    can_install=True,
                )
                return

            self._set_update_state(
                stage="restarting",
                version=release.version,
                progress=100,
                message=f"Instalador v{release.version} iniciado! Reiniciando aplicativo...",
                url=release.html_url,
                manual=True,
                can_install=False,
            )
            time.sleep(0.8)
            if self._on_restart_requested:
                self._on_restart_requested()
        finally:
            with self._lock:
                self._update_in_progress = False
