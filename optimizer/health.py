"""Read-only PC health reports: disk status and startup duration."""

from __future__ import annotations

import json
import subprocess
from typing import Any
import winreg
from xml.etree import ElementTree

from .system_info import _decode_console_bytes, format_bytes

_EVENT_NS = "{http://schemas.microsoft.com/win/2004/08/events/event}"
_BOOT_LOG = "Microsoft-Windows-Diagnostics-Performance/Operational"
_DELAY_KINDS = {101: "Programa", 102: "Driver", 103: "Serviço"}
_ACCESS_DENIED = 5
_DISK_STATUS = {
    "healthy": ("Saudável", "ok"),
    "warning": ("Atenção: faça backup", "warn"),
    "unhealthy": ("Com problema: faça backup agora", "error"),
}
_DISK_QUERY = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "ConvertTo-Json -Compress @(Get-PhysicalDisk | Select-Object FriendlyName,"
    "@{n='Media';e={\"$($_.MediaType)\"}},@{n='Health';e={\"$($_.HealthStatus)\"}},Size)"
)


def _run(cmd: list[str], timeout: float = 30.0) -> tuple[int, bytes]:
    result = subprocess.run(
        cmd,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=timeout,
        check=False,
    )
    return result.returncode, result.stdout


def parse_disks(text: str) -> list[dict[str, str]]:
    disks: list[dict[str, str]] = []
    for item in json.loads(text):
        raw = str(item.get("Health") or "")
        label, tone = _DISK_STATUS.get(raw.lower(), (raw or "Não informado", "muted"))
        media = str(item.get("Media") or "")
        disks.append(
            {
                "name": str(item.get("FriendlyName") or "Disco"),
                "media": media if media in ("SSD", "HDD") else "Disco",
                "status": label,
                "tone": tone,
                "size": format_bytes(int(item.get("Size") or 0)),
            }
        )
    return disks


def get_disk_health() -> dict[str, Any]:
    try:
        _, output = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _DISK_QUERY])
        disks = parse_disks(output.decode("utf-8-sig", errors="replace"))
    except (OSError, ValueError, TypeError, AttributeError, subprocess.TimeoutExpired):
        return {"ok": False, "message": "Não foi possível consultar os discos.", "disks": []}
    return {"ok": True, "message": "", "disks": disks}


def parse_boot_events(xml_text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split Diagnostics-Performance events into boot durations and slow components."""
    boots: list[dict[str, Any]] = []
    delays: dict[tuple[str, str], float] = {}
    root = ElementTree.fromstring(f"<root>{xml_text}</root>")
    for event in root.findall(f"{_EVENT_NS}Event"):
        event_id = int(event.findtext(f"{_EVENT_NS}System/{_EVENT_NS}EventID") or 0)
        data = {
            node.get("Name"): (node.text or "")
            for node in event.findall(f"{_EVENT_NS}EventData/{_EVENT_NS}Data")
        }
        created = event.find(f"{_EVENT_NS}System/{_EVENT_NS}TimeCreated")
        if event_id == 100 and data.get("BootTime", "").isdigit():
            stamp = created.get("SystemTime", "") if created is not None else ""
            boots.append(
                {
                    "date": f"{stamp[8:10]}/{stamp[5:7]}/{stamp[:4]}",
                    "seconds": round(int(data["BootTime"]) / 1000),
                }
            )
        elif event_id in _DELAY_KINDS and data.get("DegradationTime", "").isdigit():
            name = data.get("FriendlyName") or data.get("Name") or "Desconhecido"
            key = (_DELAY_KINDS[event_id], name)
            delays[key] = max(delays.get(key, 0.0), int(data["DegradationTime"]) / 1000)
    ranked = sorted(delays.items(), key=lambda kv: kv[1], reverse=True)[:8]
    return boots, [{"kind": k, "name": n, "seconds": round(s, 1)} for (k, n), s in ranked]


def _event_log_disabled() -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\EventLog"
        ) as key:
            return winreg.QueryValueEx(key, "Start")[0] == 4
    except OSError:
        return False


def _query_boot_events(event_filter: str, count: int) -> tuple[int, str]:
    code, output = _run(
        ["wevtutil", "qe", _BOOT_LOG, f"/q:*[System[{event_filter}]]", f"/c:{count}", "/rd:true", "/f:xml"]
    )
    return code, _decode_console_bytes(output)


def get_boot_report() -> dict[str, Any]:
    failure = {"ok": False, "boots": [], "delays": []}
    if _event_log_disabled():
        return {
            **failure,
            "message": "O serviço “Log de Eventos do Windows” está desativado neste PC, "
            "então o Windows não registra o tempo de inicialização.",
        }
    try:
        code, boot_xml = _query_boot_events("(EventID=100)", 5)
        if code == _ACCESS_DENIED:
            return {**failure, "message": "Execute como Administrador para ler o tempo de inicialização."}
        if code != 0:
            return {**failure, "message": f"O Windows não permitiu ler o registro (código {code})."}
        _, delay_xml = _query_boot_events("(EventID=101 or EventID=102 or EventID=103)", 60)
        boots, delays = parse_boot_events(boot_xml + delay_xml)
    except (OSError, ValueError, ElementTree.ParseError, subprocess.TimeoutExpired):
        return {**failure, "message": "Não foi possível consultar o tempo de inicialização."}
    if not boots:
        return {**failure, "message": "O Windows ainda não registrou nenhuma inicialização."}
    return {"ok": True, "message": "", "boots": boots, "delays": delays}
