"""Domain models and enums for Driftweb Optimizer."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class TaskCategory(str, Enum):
    LIMPEZA = "Limpeza"
    REDE = "Rede"
    SISTEMA = "Sistema e Disco"
    DESENVOLVEDOR = "Desenvolvedor"


class TaskStatus(str, Enum):
    IDLE = "Aguardando"
    SCANNING = "Analisando..."
    READY = "Pronto"
    RUNNING = "Executando..."
    DONE = "Concluído"
    SKIPPED = "Ignorado"
    REQUIRES_ADMIN = "Requer Admin"
    CANCELLED = "Cancelado"
    ERROR = "Erro"


@dataclass(slots=True)
class ScanMetrics:
    exists: bool = False
    total_bytes: int = 0
    file_count: int = 0
    inaccessible_count: int = 0


@dataclass(slots=True)
class OptimizationTask:
    id: str
    title: str
    description: str
    command_hint: str
    category: TaskCategory
    default_enabled: bool
    requires_admin: bool
    badge_text: str
    badge_tone: str
    benefit: str = ""
    is_analyzable: bool = False
    requires_reboot: bool = False
    is_disruptive: bool = False
    # Opt-in modules stay out of the health score, the recoverable total and the full preset.
    opt_in: bool = False
    revertible: bool = False


@dataclass(slots=True)
class TaskResult:
    task_id: str
    status: TaskStatus
    message: str
    freed_bytes: int = 0
    deleted_files: int = 0
    skipped_files: int = 0
    skipped_bytes: int = 0
    return_code: int = 0
    requires_reboot: bool = False


@dataclass(slots=True)
class SystemSnapshot:
    is_admin: bool = False
    disk_used: int = 0
    disk_total: int = 0
    disk_percent: float = 0.0
    ram_used: int = 0
    ram_total: int = 0
    ram_percent: float = 0.0
    pending_reboot: bool = False
    health_score: int = 100
    health_label: str = "Analisando..."
    health_color: str = "#38BDF8"
    total_reclaimable_bytes: int = 0
    total_reclaimable_files: int = 0
    in_use_bytes: int = 0
    in_use_files: int = 0
    health_factors: list[str] = field(default_factory=list)
    scanned_at: str = ""
    extra: dict[str, str] = field(default_factory=dict)
